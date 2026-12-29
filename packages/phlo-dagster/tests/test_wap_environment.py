"""Environment-bound WAP must never borrow another run's backend or target."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

import dagster as dg
import pytest
from phlo.capabilities.resolver import ResolutionResult
from phlo.capabilities.specs import AssetCheckSpec, AssetSpec, CheckResult, RunSpec
from phlo.capabilities.support import CapabilitySupport
from phlo.config.project import load_project_model, load_wap_config
from phlo.exceptions import PhloConfigError
from phlo.orchestrators.wap import context as wap_context
from phlo.orchestrators.wap import launch as wap_launch
from phlo.orchestrators.wap import promotion as wap_sensors
from phlo.wap_evidence import WapEvidence

from phlo_dagster import adapter
from phlo_dagster import wap_sensors as dagster_wap_sensors


class Catalog:
    base_url = "http://nessie:19120"

    def wap_backend_identity(self):
        return {"endpoint": self.base_url}

    def __init__(self):
        self.refs = {"main": "production-0", "qa": "qa-0"}
        self.merges = []
        self.published_meta = []
        self.deletes = []
        self.unavailable = False

    def get_branch_hash(self, name):
        if self.unavailable:
            raise ConnectionError("disposable backend unavailable")
        return self.refs.get(name)

    def create_branch(self, name, from_ref="main", *, from_hash=None):
        self.refs[name] = from_hash or self.refs[from_ref]
        return self.refs[name]

    def list_branches(self):
        return [
            SimpleNamespace(name=name, hash=value, created_at=datetime.now(UTC) - timedelta(days=2))
            for name, value in self.refs.items()
        ]

    def delete_branch(self, name, *, expected_hash=None):
        if expected_hash is not None and self.refs.get(name) != expected_hash:
            return False
        self.deletes.append(name)
        return self.refs.pop(name, None) is not None

    def merge_branch(
        self,
        source,
        target="main",
        *,
        message=None,
        expected_target_hash=None,
        expected_source_hash=None,
        commit_meta=None,
    ):
        if self.refs[target] != expected_target_hash:
            return False
        self.merges.append((source, target))
        self.published_meta.append(commit_meta)
        self.refs[target] = expected_source_hash
        return True


@pytest.fixture
def environment(monkeypatch, tmp_path):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv("PHLO_PROJECT", "warehouse")
    monkeypatch.delenv("PHLO_V1_ENVIRONMENTS", raising=False)
    config = tmp_path / "phlo.yaml"
    config.write_text(
        """name: warehouse
default_environment: stage
environments:
  prod:
    dagster_location: production-code
    nessie_ref: main
  stage:
    dagster_location: warehouse-code
    nessie_ref: qa
wap:
  enabled: true
  repository_location_name: warehouse-code
""",
        encoding="utf-8",
    )
    catalog = Catalog()
    resolution = ResolutionResult(
        "catalog",
        "nessie",
        catalog,
        {},
        CapabilitySupport(supports_refs=True, supports_promote=True),
    )

    def resolve(kind, *args, **kwargs):
        return resolution if kind == "catalog" else None

    for module in (wap_launch, wap_context, wap_sensors):
        monkeypatch.setattr(module, "resolve_capability", resolve)
    monkeypatch.setattr(wap_sensors, "_quality_evidence", lambda *a, **k: ("quality-id", {}))
    monkeypatch.setattr(wap_sensors, "_reconcile_promoted_wap_run", lambda *a, **_k: True)
    observations = []
    monkeypatch.setattr(wap_sensors, "_emit_wap_observation", lambda **kw: observations.append(kw))
    return SimpleNamespace(
        catalog=catalog, config=config, observations=observations, evidence=WapEvidence(tmp_path)
    )


def run_for(launch, physical="physical-1", location="warehouse-code"):
    return SimpleNamespace(
        run_id=physical,
        tags=dict(launch.tags),
        status=dg.DagsterRunStatus.SUCCESS,
        remote_job_origin=SimpleNamespace(
            repository_origin=SimpleNamespace(
                code_location_origin=SimpleNamespace(location_name=location)
            )
        ),
    )


def sensor_context(runs):
    instance = MagicMock()
    instance.get_runs.return_value = runs
    instance.get_records_for_run.return_value = SimpleNamespace(records=[])
    return MagicMock(instance=instance, cursor=None)


def test_non_main_publication_and_acknowledged_recovery(environment, monkeypatch):
    launch = wap_launch.prepare_wap_launch(logical_run_id="non-main")
    assert environment.catalog.refs[launch.branch] == "qa-0"
    run = run_for(launch)
    launch.record_launch_result(status="launched", dagster_run_id=run.run_id)
    wap_launch.verify_wap_execution(run)
    environment.catalog.refs[launch.branch] = "audited-rows"
    reconciled = iter([False, True])
    monkeypatch.setattr(
        wap_sensors, "_reconcile_promoted_wap_run", lambda *a, **_k: next(reconciled)
    )
    context = sensor_context([run])
    dagster_wap_sensors.wap_auto_promotion_sensor._raw_fn(context)
    assert environment.catalog.refs == {"main": "production-0", "qa": "audited-rows"}
    assert environment.evidence.read_report("non-main")["merge_state"] == "merged"
    environment.catalog.refs["qa"] = "later-publication"
    dagster_wap_sensors.wap_auto_promotion_sensor._raw_fn(context)
    assert environment.catalog.merges == [(launch.branch, "qa")]
    assert environment.catalog.deletes == [launch.branch]
    report = environment.evidence.read_report("non-main")
    assert report["status"] == "promoted"
    assert report["context"]["environment"] == "stage"
    assert report["target_branch"] == "qa"
    assert report["target_hash_after"] == "audited-rows"
    assert [
        row["catalog_ref"] for row in environment.observations if row["operation"] == "promotion"
    ] == ["qa"]


@pytest.mark.parametrize("foreign_first", [True, False])
def test_execution_waits_for_launcher_not_first_copied_tag_run(environment, foreign_first):
    launch = wap_launch.prepare_wap_launch(logical_run_id="copy-race")
    intended = run_for(launch)
    foreign = run_for(launch, physical="copied-physical")
    # Both workers may start before the trusted response is registered.
    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = (foreign, intended) if foreign_first else (intended, foreign)
        futures = {
            run.run_id: pool.submit(wap_launch.verify_wap_execution, run) for run in (first, second)
        }
        launch.record_launch_result(status="launched", dagster_run_id=intended.run_id)
        assert futures[intended.run_id].result(timeout=5)["branch"] == launch.branch
        with pytest.raises(Exception, match="physical run"):
            futures[foreign.run_id].result(timeout=5)
    # A restarted worker of the registered run needs no ephemeral claim state.
    wap_launch.verify_wap_execution(intended)
    assert environment.catalog.merges == []
    assert environment.catalog.deletes == []


def test_lost_launch_response_blocks_execution_then_explicit_registration_recovers(
    environment, monkeypatch
):
    launch = wap_launch.prepare_wap_launch(logical_run_id="lost-response")
    run = run_for(launch)
    with monkeypatch.context() as clock:
        ticks = iter([0, 31])
        clock.setattr(wap_launch, "time", SimpleNamespace(monotonic=lambda: next(ticks)))
        with pytest.raises(Exception, match="registration unavailable"):
            wap_launch.verify_wap_execution(run)
    assert launch.branch in environment.catalog.refs
    launch.record_launch_result(status="launched", dagster_run_id=run.run_id)
    wap_launch.verify_wap_execution(run)


@pytest.mark.parametrize(
    "mutation",
    ["environment", "ref", "backend", "location", "tag", "override", "manifest", "audit_policy"],
)
def test_drift_and_tampering_block_execution_promotion_and_retention(environment, mutation):
    if mutation == "audit_policy":
        environment.config.write_text(
            environment.config.read_text() + "  require_candidate_bound_checks: true\n"
        )
        load_project_model.cache_clear()
    launch = wap_launch.prepare_wap_launch(logical_run_id="bound-run")
    run = run_for(launch)
    launch.record_launch_result(status="launched", dagster_run_id=run.run_id)
    if mutation == "environment":
        text = (
            environment.config.read_text()
            .replace("default_environment: stage", "default_environment: prod")
            .replace("  stage:", "  renamed:")
        )
        environment.config.write_text(text)
        load_project_model.cache_clear()
    elif mutation == "ref":
        environment.config.write_text(
            environment.config.read_text().replace("nessie_ref: qa", "nessie_ref: redirected")
        )
        load_project_model.cache_clear()
    elif mutation == "backend":
        environment.catalog.base_url = "http://other-backend:19120"
    elif mutation == "location":
        run = run_for(launch, location="foreign-code")
    elif mutation == "tag":
        run.tags["phlo/ref"] = "main"
    elif mutation == "override":
        run.tags["phlo/capability/catalog"] = "other-provider"
    elif mutation == "audit_policy":
        environment.config.write_text(
            environment.config.read_text().replace(
                "require_candidate_bound_checks: true", "require_candidate_bound_checks: false"
            )
        )
        load_project_model.cache_clear()
        load_wap_config.cache_clear()
    else:
        assert not wap_launch.write_wap_report(
            "bound-run", context={**launch.context.to_dict(), "target_ref": "main"}
        )
        path = wap_launch._evidence().report_path("bound-run")
        payload = json.loads(path.read_text())
        payload["context"]["target_ref"] = "main"
        path.write_text(json.dumps(payload))
    with pytest.raises((PhloConfigError, ValueError)):
        wap_launch.verify_wap_execution(run)
    context = sensor_context([run])
    dagster_wap_sensors.wap_auto_promotion_sensor._raw_fn(context)
    dagster_wap_sensors.wap_branch_cleanup_sensor._raw_fn(context)
    assert environment.catalog.refs == {"main": "production-0", "qa": "qa-0", launch.branch: "qa-0"}
    assert environment.catalog.merges == environment.catalog.deletes == []


def test_drift_report_names_the_setting_that_changed(environment):
    """An operator sees which launch fact drifted, not just that one did."""
    launch = wap_launch.prepare_wap_launch(logical_run_id="named-drift")
    run = run_for(launch)
    launch.record_launch_result(status="launched", dagster_run_id=run.run_id)
    environment.catalog.base_url = "http://other-backend:19120"

    dagster_wap_sensors.wap_auto_promotion_sensor._raw_fn(sensor_context([run]))

    report = environment.evidence.read_report("named-drift")
    assert report["failure_reason"] == "wap_launch_context_invalid"
    assert report["context_error"] == (
        "WAP launch context configuration drift in backend_id; retain branch and review"
    )


def test_target_hash_drift_is_not_backend_outage(environment):
    launch = wap_launch.prepare_wap_launch(logical_run_id="target-drift")
    run = run_for(launch)
    launch.record_launch_result(status="launched", dagster_run_id=run.run_id)
    context = sensor_context([run])
    environment.catalog.unavailable = True
    dagster_wap_sensors.wap_auto_promotion_sensor._raw_fn(context)
    assert (
        environment.evidence.read_report("target-drift")["failure_reason"]
        == "catalog_hash_unavailable"
    )
    environment.catalog.unavailable = False
    environment.catalog.refs["qa"] = "other-publisher"
    dagster_wap_sensors.wap_auto_promotion_sensor._raw_fn(context)
    assert environment.evidence.read_report("target-drift")["failure_reason"] == "target_hash_drift"
    assert environment.catalog.merges == environment.catalog.deletes == []


def test_default_change_does_not_redirect_existing_launch(environment):
    launch = wap_launch.prepare_wap_launch(logical_run_id="default-pinned")
    run = run_for(launch)
    launch.record_launch_result(status="launched", dagster_run_id=run.run_id)
    environment.config.write_text(
        environment.config.read_text().replace(
            "default_environment: stage", "default_environment: prod"
        )
    )
    load_project_model.cache_clear()
    wap_launch.verify_wap_execution(run)
    dagster_wap_sensors.wap_auto_promotion_sensor._raw_fn(sensor_context([run]))
    assert environment.catalog.merges == [(launch.branch, "qa")]


@pytest.mark.parametrize(
    "selected,message", [("unknown", "Unknown WAP environment"), ("prod", "cross-location")]
)
def test_unknown_or_cross_location_selection_never_creates_branch(environment, selected, message):
    with pytest.raises(ValueError, match=message):
        wap_launch.prepare_wap_launch(logical_run_id="not-created", environment=selected)
    assert environment.catalog.refs == {"main": "production-0", "qa": "qa-0"}


def test_credential_rotation_is_not_backend_drift(environment):
    environment.catalog.base_url = "http://user:old-password@NESSIE:19120/"
    launch = wap_launch.prepare_wap_launch(logical_run_id="rotation")
    run = run_for(launch)
    launch.record_launch_result(status="launched", dagster_run_id=run.run_id)
    environment.catalog.base_url = "http://user:new-password@nessie:19120"
    wap_launch.verify_wap_execution(run)
    report = str(environment.evidence.read_report("rotation"))
    assert "password" not in report
    assert "http://" not in report


def test_legacy_main_manifest_is_not_auto_stamped_or_published(environment):
    launch = wap_launch.WapLaunch(
        "legacy",
        "pipeline-run-legacy",
        environment.catalog,
        True,
        "production-0",
        "production-0",
        "warehouse",
        1,
    )
    environment.catalog.refs[launch.branch] = "production-0"
    launch.record_launch_result(status="launched", dagster_run_id="legacy-physical")
    run = run_for(launch, physical="legacy-physical")
    with pytest.raises(Exception, match="legacy_launch_context_missing"):
        wap_launch.verify_wap_execution(run)
    context = sensor_context([run])
    dagster_wap_sensors.wap_auto_promotion_sensor._raw_fn(context)
    dagster_wap_sensors.wap_branch_cleanup_sensor._raw_fn(context)
    report = environment.evidence.read_report("legacy")
    assert report["status"] == "promotion_blocked"
    assert "legacy_launch_context_missing" in report["context_error"]
    assert "context" not in report
    assert launch.branch in environment.catalog.refs
    assert environment.catalog.merges == environment.catalog.deletes == []


def test_asset_function_cannot_write_before_physical_registration(environment):
    launch = wap_launch.prepare_wap_launch(logical_run_id="execution-gate")
    launch.record_launch_result(status="launched", dagster_run_id="trusted-physical")
    writes = []
    spec = AssetSpec(
        key="raw.orders",
        group=None,
        description=None,
        run=RunSpec(fn=lambda runtime: writes.append("wrote")),
    )
    context = SimpleNamespace(run=run_for(launch, physical="copied-physical"))
    with pytest.raises(Exception, match="physical run"):
        list(adapter._execute_asset(context, spec))
    assert writes == []


@pytest.mark.parametrize("tag", ["phlo/ref", "phlo/wap_branch"])
def test_canonical_tag_conflict_blocks_public_execution_and_sensors(environment, monkeypatch, tag):
    launch = wap_launch.prepare_wap_launch(logical_run_id="canonical-conflict")
    run = run_for(launch)
    launch.record_launch_result(status="launched", dagster_run_id=run.run_id)
    run.tags[tag] = "main"
    writes = []
    definitions = adapter.DagsterOrchestratorAdapter().build_definitions(
        assets=[
            AssetSpec(
                key="raw.orders",
                group=None,
                description=None,
                run=RunSpec(fn=lambda runtime: writes.append("wrote")),
            )
        ],
        checks=[],
        resources=[],
    )
    with dg.DagsterInstance.ephemeral() as instance:
        result = dg.materialize(
            list(definitions.assets), instance=instance, tags=run.tags, raise_on_error=False
        )
        assert not result.success
        assert "WAP execution binding invalid" in (
            result.failure_data_for_node("raw__orders").error.to_string()
        )
        assert writes == []
        # Present the registered successful physical run to both sensor APIs;
        # rejection must not depend on the failed execution's status or ID.
        monkeypatch.setattr(instance, "get_runs", lambda **kwargs: [run])
        for sensor in (
            dagster_wap_sensors.wap_auto_promotion_sensor,
            dagster_wap_sensors.wap_branch_cleanup_sensor,
        ):
            with dg.build_sensor_context(
                instance=instance, repository_def=definitions.get_repository_def()
            ) as context:
                sensor.evaluate_tick(context)
    assert environment.catalog.refs == {"main": "production-0", "qa": "qa-0", launch.branch: "qa-0"}
    assert environment.catalog.merges == environment.catalog.deletes == []


def test_foreign_run_failure_does_not_stop_supported_publication(environment):
    foreign_launch = wap_launch.prepare_wap_launch(logical_run_id="foreign")
    foreign = run_for(foreign_launch, physical="foreign-physical", location="foreign-code")
    foreign_launch.record_launch_result(status="launched", dagster_run_id=foreign.run_id)
    local_launch = wap_launch.prepare_wap_launch(logical_run_id="local")
    local = run_for(local_launch)
    local_launch.record_launch_result(status="launched", dagster_run_id=local.run_id)
    environment.catalog.refs[local_launch.branch] = "local-rows"
    context = sensor_context([foreign, local])
    dagster_wap_sensors.wap_auto_promotion_sensor._raw_fn(context)
    dagster_wap_sensors.wap_branch_cleanup_sensor._raw_fn(context)
    assert environment.catalog.refs == {
        "main": "production-0",
        "qa": "local-rows",
        foreign_launch.branch: "qa-0",
    }
    assert environment.catalog.merges == [(local_launch.branch, "qa")]
    assert environment.catalog.deletes == [local_launch.branch]


def test_lost_publication_response_is_settled_from_the_pinned_target_hash(environment, monkeypatch):
    """A target at the pinned source hash proves the conditional assignment landed."""
    launch = wap_launch.prepare_wap_launch(logical_run_id="unknown-publication")
    run = run_for(launch)
    launch.record_launch_result(status="launched", dagster_run_id=run.run_id)
    environment.catalog.refs[launch.branch] = "audited-rows"
    publish = environment.catalog.merge_branch

    def lose_response(*args, **kwargs):
        assert publish(*args, **kwargs)
        raise ConnectionError("response lost after conditional assignment")

    monkeypatch.setattr(environment.catalog, "merge_branch", lose_response)
    context = sensor_context([run])
    dagster_wap_sensors.wap_auto_promotion_sensor._raw_fn(context)
    assert environment.catalog.refs["qa"] == "audited-rows"
    monkeypatch.setattr(environment.catalog, "merge_branch", publish)
    dagster_wap_sensors.wap_auto_promotion_sensor._raw_fn(context)
    report = environment.evidence.read_report(launch.logical_run_id)
    assert report["status"] == "promoted"
    # Published once: the recovery read the target instead of assigning again.
    assert environment.catalog.merges == [(launch.branch, "qa")]
    assert environment.catalog.deletes == [launch.branch]


def test_publication_lost_before_assignment_is_retried_once(environment, monkeypatch):
    """A crash after recording intent and before the assignment publishes on the next tick."""
    launch = wap_launch.prepare_wap_launch(logical_run_id="lost-before-publication")
    run = run_for(launch)
    launch.record_launch_result(status="launched", dagster_run_id=run.run_id)
    environment.catalog.refs[launch.branch] = "audited-rows"
    publish = environment.catalog.merge_branch

    def crash_before_assignment(*args, **kwargs):
        raise ConnectionError("process died before the assignment reached the catalogue")

    monkeypatch.setattr(environment.catalog, "merge_branch", crash_before_assignment)
    context = sensor_context([run])
    dagster_wap_sensors.wap_auto_promotion_sensor._raw_fn(context)
    assert environment.catalog.refs["qa"] == "qa-0"
    report = environment.evidence.read_report(launch.logical_run_id)
    assert report["merge_state"] == "merge_started"
    monkeypatch.setattr(environment.catalog, "merge_branch", publish)
    dagster_wap_sensors.wap_auto_promotion_sensor._raw_fn(context)
    assert environment.catalog.refs["qa"] == "audited-rows"
    assert environment.evidence.read_report(launch.logical_run_id)["status"] == "promoted"
    assert environment.catalog.merges == [(launch.branch, "qa")]


def test_publication_intent_stays_unknown_when_the_target_moved_elsewhere(environment, monkeypatch):
    """Another writer's target movement cannot be told apart from ours: keep the branch."""
    launch = wap_launch.prepare_wap_launch(logical_run_id="moved-target")
    run = run_for(launch)
    launch.record_launch_result(status="launched", dagster_run_id=run.run_id)
    environment.catalog.refs[launch.branch] = "audited-rows"
    publish = environment.catalog.merge_branch

    def crash_before_assignment(*args, **kwargs):
        raise ConnectionError("process died before the assignment reached the catalogue")

    monkeypatch.setattr(environment.catalog, "merge_branch", crash_before_assignment)
    context = sensor_context([run])
    dagster_wap_sensors.wap_auto_promotion_sensor._raw_fn(context)
    environment.catalog.refs["qa"] = "someone-else"
    monkeypatch.setattr(environment.catalog, "merge_branch", publish)
    dagster_wap_sensors.wap_auto_promotion_sensor._raw_fn(context)
    report = environment.evidence.read_report(launch.logical_run_id)
    assert report["failure_reason"] == "merge_outcome_unknown"
    assert environment.catalog.merges == []
    assert environment.catalog.deletes == []


def test_configured_main_still_works_with_new_binding(environment):
    environment.config.write_text(
        environment.config.read_text().replace(
            "repository_location_name: warehouse-code", "repository_location_name: production-code"
        )
    )
    load_project_model.cache_clear()
    launch = wap_launch.prepare_wap_launch(logical_run_id="bound-main", environment="prod")
    run = run_for(launch, location="production-code")
    launch.record_launch_result(status="launched", dagster_run_id=run.run_id)
    wap_launch.verify_wap_execution(run)
    environment.catalog.refs[launch.branch] = "production-rows"
    dagster_wap_sensors.wap_auto_promotion_sensor._raw_fn(sensor_context([run]))
    assert environment.catalog.refs == {"main": "production-rows", "qa": "qa-0"}


def test_process_writer_backend_mismatch_cannot_create_a_branch(environment, monkeypatch):
    from phlo_nessie.resource import NessieResource

    monkeypatch.setattr(
        Catalog, "wap_writer_identity", NessieResource.wap_writer_identity, raising=False
    )
    catalog_resolution = wap_context.resolve_capability("catalog")
    writer = SimpleNamespace(wap_backend_identity=lambda: {"uri": "http://foreign/iceberg/main"})
    monkeypatch.setattr(
        wap_context,
        "resolve_capability",
        lambda kind: (
            catalog_resolution
            if kind == "catalog"
            else SimpleNamespace(name="iceberg", provider=writer)
            if kind == "table_store"
            else None
        ),
    )
    with pytest.raises(ValueError, match="different backend endpoints"):
        wap_launch.prepare_wap_launch(logical_run_id="wrong-writer")
    assert environment.catalog.refs == {"main": "production-0", "qa": "qa-0"}


def test_changed_source_is_not_deleted_after_pinned_publication(environment, monkeypatch):
    launch = wap_launch.prepare_wap_launch(logical_run_id="changed-source")
    run = run_for(launch)
    launch.record_launch_result(status="launched", dagster_run_id=run.run_id)
    environment.catalog.refs[launch.branch] = "audited-rows"
    publish = environment.catalog.merge_branch

    def move_source(*args, **kwargs):
        assert publish(*args, **kwargs)
        environment.catalog.refs[launch.branch] = "unreviewed-new-head"
        return True

    monkeypatch.setattr(environment.catalog, "merge_branch", move_source)
    context = sensor_context([run])
    dagster_wap_sensors.wap_auto_promotion_sensor._raw_fn(context)
    dagster_wap_sensors.wap_branch_cleanup_sensor._raw_fn(context)
    assert environment.catalog.refs == {
        "main": "production-0",
        "qa": "audited-rows",
        launch.branch: "unreviewed-new-head",
    }
    assert environment.catalog.deletes == []


@pytest.mark.parametrize(
    "scenario,reason",
    [
        ("unchanged", None),
        ("changed_before_promotion", "audit_candidate_changed"),
        ("changed_during_check", "dagster_run_failed"),
        ("policy_disabled_after_launch", "wap_launch_context_invalid"),
        ("missing_binding", "audit_candidate_binding_missing"),
        ("wrong_ref", "audit_candidate_changed"),
        ("mixed_checks", "audit_candidate_changed"),
        ("no_checks", "audit_candidate_binding_missing"),
        ("warning", None),
        ("empty_result", None),
        ("legacy", None),
    ],
)
def test_candidate_bound_checks_gate_publication(environment, monkeypatch, scenario, reason):
    """Real check events cannot approve a different candidate in strict mode."""
    if scenario != "legacy":
        environment.config.write_text(
            environment.config.read_text() + "  require_candidate_bound_checks: true\n"
        )
        load_project_model.cache_clear()
    launch = wap_launch.prepare_wap_launch(logical_run_id="bound-check")
    monkeypatch.setattr(wap_context, "run_location", lambda run: "warehouse-code")

    @dg.asset
    def revenue(context):
        launch.record_launch_result(status="launched", dagster_run_id=context.run.run_id)
        environment.catalog.refs[launch.branch] = "audited-41"
        if scenario == "policy_disabled_after_launch":
            environment.config.write_text(
                environment.config.read_text().replace(
                    "require_candidate_bound_checks: true", "require_candidate_bound_checks: false"
                )
            )
            load_project_model.cache_clear()
            load_wap_config.cache_clear()

    checked = []

    def check(runtime):
        checked.append(True)
        if scenario == "changed_during_check":
            environment.catalog.refs[launch.branch] = "unreviewed-52"
        if scenario == "empty_result":
            return None
        return CheckResult(
            passed=scenario != "warning",
            severity="warn" if scenario == "warning" else "error",
            check_name="conserved",
            asset_key="revenue",
        )

    definitions = adapter.DagsterOrchestratorAdapter().build_definitions(
        assets=[],
        checks=[AssetCheckSpec(name="conserved", asset_key="revenue", fn=check)],
        resources=[],
    )
    if scenario in {"missing_binding", "wrong_ref", "mixed_checks"}:

        @dg.asset_check(asset=revenue)
        def custom():
            metadata = (
                {"phlo/wap_candidate": {"ref": "another-branch", "hash": "audited-41"}}
                if scenario in {"wrong_ref", "mixed_checks"}
                else {}
            )
            return dg.AssetCheckResult(passed=True, metadata=metadata)

        definitions = (
            dg.Definitions.merge(definitions, dg.Definitions(asset_checks=[custom]))
            if scenario == "mixed_checks"
            else dg.Definitions(asset_checks=[custom])
        )
    elif scenario == "no_checks":
        definitions = dg.Definitions()
    merged = dg.Definitions.merge(dg.Definitions(assets=[revenue]), definitions)
    job = merged.resolve_implicit_global_asset_job_def()
    with dg.DagsterInstance.ephemeral() as instance:
        result = job.execute_in_process(instance=instance, tags=launch.tags, raise_on_error=False)
        assert result.success is (
            scenario not in {"changed_during_check", "policy_disabled_after_launch"}
        )
        if scenario == "policy_disabled_after_launch":
            assert checked == []
        if scenario in {"changed_before_promotion", "legacy"}:
            environment.catalog.refs[launch.branch] = "unreviewed-52"
        with dg.build_sensor_context(
            instance=instance, repository_def=merged.get_repository_def()
        ) as context:
            dagster_wap_sensors.wap_auto_promotion_sensor.evaluate_tick(context)
    report = environment.evidence.read_report(launch.logical_run_id)
    if reason:
        assert report["failure_reason"] == reason
        assert environment.catalog.refs["qa"] == "qa-0"
        assert launch.branch in environment.catalog.refs
        assert environment.catalog.merges == environment.catalog.deletes == []
        assert report.get("merge_state") is None
    else:
        assert report["status"] == "promoted"
        assert environment.catalog.refs["qa"] == (
            "unreviewed-52" if scenario == "legacy" else "audited-41"
        )
        assert launch.branch not in environment.catalog.refs


def test_candidate_bound_policy_rejects_snapshot_launch_before_creating_branch(environment):
    environment.config.write_text(
        environment.config.read_text()
        + "  require_candidate_bound_checks: true\n  strategy: snapshot\n"
    )
    load_project_model.cache_clear()
    with pytest.raises(ValueError, match="Invalid phlo.yaml fields: wap"):
        wap_launch.prepare_wap_launch(logical_run_id="snapshot-bound-check")
    assert environment.catalog.refs == {"main": "production-0", "qa": "qa-0"}


def _approval_run(environment, monkeypatch, logical_run_id, *, approve=True):
    """Stage one asset on a real WAP launch; return the launch and its definitions."""
    launch = wap_launch.prepare_wap_launch(logical_run_id=logical_run_id)
    monkeypatch.setattr(wap_context, "run_location", lambda run: "warehouse-code")

    @dg.asset(name="orders", tags={"phlo/approve": "required"} if approve else None)
    def orders(context):
        launch.record_launch_result(status="launched", dagster_run_id=context.run.run_id)
        environment.catalog.refs[launch.branch] = "audited-7"

    return launch, dg.Definitions(assets=[orders])


def _tick(instance, definitions):
    with dg.build_sensor_context(
        instance=instance, repository_def=definitions.get_repository_def()
    ) as context:
        dagster_wap_sensors.wap_auto_promotion_sensor.evaluate_tick(context)


@pytest.mark.parametrize("decision", ["approved", "rejected", "changed_after_approval"])
def test_approve_policy_holds_publication_until_a_person_decides(
    environment, monkeypatch, tmp_path, decision
):
    """approve=True audits and stages the run, then publishes only what a person approved."""
    from phlo.wap_approval import WapApprovals, decide, pending_approvals

    launch, definitions = _approval_run(environment, monkeypatch, "approve-me")
    job = definitions.resolve_implicit_global_asset_job_def()
    with dg.DagsterInstance.ephemeral() as instance:
        assert job.execute_in_process(instance=instance, tags=launch.tags).success
        _tick(instance, definitions)
        report = environment.evidence.read_report(launch.logical_run_id)
        assert report["status"] == "promotion_blocked"
        assert report["failure_reason"] == "approval_required"
        assert report["review_required"] is True
        assert report["approval"]["state"] == "awaiting"
        assert report["approval"]["candidate"] == "audited-7"
        assert report["approval"]["required_by"] == ["asset:orders"]
        assert environment.catalog.refs["qa"] == "qa-0"
        assert [item["run_id"] for item in pending_approvals(tmp_path)] == ["approve-me"]
        # A second tick with nothing decided changes nothing.
        version = report["version"]
        _tick(instance, definitions)
        assert environment.evidence.read_report(launch.logical_run_id)["version"] == version

        if decision == "rejected":
            decide(tmp_path, "approve-me", decision="rejected", actor="bob", reason="bad totals")
        else:
            decide(
                tmp_path,
                "approve-me",
                decision="approved",
                actor="alice",
                expected_candidate="audited-7",
            )
        if decision == "changed_after_approval":
            environment.catalog.refs[launch.branch] = "unreviewed-8"
        _tick(instance, definitions)

    report = environment.evidence.read_report(launch.logical_run_id)
    if decision == "approved":
        assert report["status"] == "promoted"
        assert environment.catalog.refs["qa"] == "audited-7"
        assert report["approval"]["state"] == "approved"
        assert report["approval"]["decided_by"] == "alice"
        assert "review_required" not in report
        promotion = [o for o in environment.observations if o["operation"] == "promotion"]
        assert promotion[-1]["metadata"]["approval"]["decided_by"] == "alice"
        # The commit that publishes the run names the person who approved it.
        assert environment.catalog.published_meta[-1].properties["phlo.approved_by"] == "alice"
    elif decision == "rejected":
        assert report["status"] == "promotion_blocked"
        assert report["failure_reason"] == "approval_rejected"
        assert report["approval"]["state"] == "rejected"
        assert report["approval"]["decision_reason"] == "bad totals"
        assert report["review_required"] is False
        assert environment.catalog.refs["qa"] == "qa-0"
        assert environment.catalog.merges == []
        assert pending_approvals(tmp_path) == []
    else:
        # The approval named audited-7; unreviewed-8 is held for a new decision.
        assert report["failure_reason"] == "approval_stale"
        assert report["approval"]["state"] == "awaiting"
        assert report["approval"]["candidate"] == "unreviewed-8"
        assert environment.catalog.refs["qa"] == "qa-0"
        assert environment.catalog.merges == []
        assert WapApprovals(tmp_path).read("approve-me", "unreviewed-8") is None


def test_unapproved_assets_publish_without_waiting(environment, monkeypatch):
    launch, definitions = _approval_run(environment, monkeypatch, "no-approval", approve=False)
    job = definitions.resolve_implicit_global_asset_job_def()
    with dg.DagsterInstance.ephemeral() as instance:
        assert job.execute_in_process(instance=instance, tags=launch.tags).success
        _tick(instance, definitions)
    report = environment.evidence.read_report(launch.logical_run_id)
    assert report["status"] == "promoted"
    assert "approval" not in report


def test_project_policy_holds_every_publication(environment, monkeypatch):
    environment.config.write_text(environment.config.read_text() + "  require_approval: true\n")
    load_project_model.cache_clear()
    launch, definitions = _approval_run(environment, monkeypatch, "project-wide", approve=False)
    job = definitions.resolve_implicit_global_asset_job_def()
    with dg.DagsterInstance.ephemeral() as instance:
        assert job.execute_in_process(instance=instance, tags=launch.tags).success
        _tick(instance, definitions)
    report = environment.evidence.read_report(launch.logical_run_id)
    assert report["failure_reason"] == "approval_required"
    assert report["approval"]["required_by"] == ["wap.require_approval"]


def test_unknown_asset_policy_fails_closed(environment, monkeypatch):
    """Without the definitions the sensor cannot prove no approval is needed."""
    launch, definitions = _approval_run(environment, monkeypatch, "no-repo", approve=False)
    job = definitions.resolve_implicit_global_asset_job_def()
    with dg.DagsterInstance.ephemeral() as instance:
        assert job.execute_in_process(instance=instance, tags=launch.tags).success
        with dg.build_sensor_context(instance=instance) as context:
            dagster_wap_sensors.wap_auto_promotion_sensor.evaluate_tick(context)
    report = environment.evidence.read_report(launch.logical_run_id)
    assert report["failure_reason"] == "approval_required"
    assert report["approval"]["required_by"] == ["approval_policy_unavailable"]
    assert environment.catalog.refs["qa"] == "qa-0"


def test_approve_policy_refuses_a_run_that_would_publish_directly(monkeypatch, tmp_path):
    """Without WAP there is no candidate to hold, so the asset never writes."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    (tmp_path / "phlo.yaml").write_text("name: warehouse\n", encoding="utf-8")
    load_project_model.cache_clear()
    load_wap_config.cache_clear()
    writes = []
    definitions = adapter.DagsterOrchestratorAdapter().build_definitions(
        assets=[
            AssetSpec(
                key="orders",
                group=None,
                description=None,
                tags={"phlo/approve": "required"},
                run=RunSpec(fn=lambda runtime: writes.append("wrote")),
            )
        ],
        checks=[],
        resources=[],
    )
    with dg.DagsterInstance.ephemeral() as instance:
        result = dg.materialize(list(definitions.assets), instance=instance, raise_on_error=False)
    assert not result.success
    assert "declared with approve=True" in result.failure_data_for_node("orders").error.to_string()
    assert writes == []


class RecordingCatalog(Catalog):
    """A catalogue that publishes onto a commit naming who published and the run."""

    def __init__(self):
        super().__init__()
        self.commit_meta = []

    def merge_branch(self, source, target="main", *, commit_meta=None, **kwargs):
        if not super().merge_branch(source, target, **kwargs):
            return False
        self.commit_meta.append(commit_meta)
        self.refs[target] = f"publication-of-{kwargs['expected_source_hash']}"
        return True

    def published_source_hash(self, ref, commit_hash):
        return (
            commit_hash.removeprefix("publication-of-")
            if commit_hash.startswith("publication-of-")
            else None
        )


@pytest.fixture
def recording(environment, monkeypatch):
    catalog = RecordingCatalog()
    resolution = ResolutionResult(
        "catalog",
        "nessie",
        catalog,
        {},
        CapabilitySupport(supports_refs=True, supports_promote=True),
    )

    def resolve(kind, *args, **kwargs):
        return resolution if kind == "catalog" else None

    for module in (wap_launch, wap_context, wap_sensors):
        monkeypatch.setattr(module, "resolve_capability", resolve)
    environment.catalog = catalog
    return environment


def test_publication_records_who_triggered_the_run_and_what_it_ran(recording):
    launch = wap_launch.prepare_wap_launch(logical_run_id="attributed")
    run = run_for(launch)
    run.tags.update(
        {
            "phlo/launched_by": "local:ana",
            "dagster/schedule_name": "nightly",
            "phlo/code_version": "abc123",
        }
    )
    run.job_name = "__ASSET_JOB"
    run.asset_selection = {dg.AssetKey(["orders"]), dg.AssetKey(["raw", "events"])}
    launch.record_launch_result(status="launched", dagster_run_id=run.run_id)
    recording.catalog.refs[launch.branch] = "audited-rows"

    dagster_wap_sensors.wap_auto_promotion_sensor._raw_fn(sensor_context([run]))

    [meta] = recording.catalog.commit_meta
    assert meta.authors == ("local:ana", "schedule:nightly")
    assert meta.properties["phlo.run_id"] == "attributed"
    assert meta.properties["phlo.dagster_run_id"] == run.run_id
    assert meta.properties["phlo.job"] == "__ASSET_JOB"
    assert meta.properties["phlo.asset_selection"] == "orders,raw/events"
    assert meta.properties["phlo.code_version"] == "abc123"
    assert meta.properties["phlo.version"]
    report = recording.evidence.read_report("attributed")
    assert report["status"] == "promoted"
    assert report["source_hash"] == "audited-rows"
    # The target sits on the commit that records the publication.
    assert report["target_hash_after"] == "publication-of-audited-rows"


def test_unattributed_run_still_names_its_author_honestly(recording):
    launch = wap_launch.prepare_wap_launch(logical_run_id="anonymous")
    run = run_for(launch)
    launch.record_launch_result(status="launched", dagster_run_id=run.run_id)
    recording.catalog.refs[launch.branch] = "audited-rows"

    dagster_wap_sensors.wap_auto_promotion_sensor._raw_fn(sensor_context([run]))

    assert recording.catalog.commit_meta[0].authors == ("unattributed",)


def test_crash_before_publication_onto_an_earlier_publication_commit_retries(
    recording, monkeypatch
):
    """The pinned target may itself publish an earlier run: it is still unmoved."""
    recording.catalog.refs["qa"] = "publication-of-earlier-run"
    launch = wap_launch.prepare_wap_launch(logical_run_id="after-earlier-run")
    run = run_for(launch)
    launch.record_launch_result(status="launched", dagster_run_id=run.run_id)
    recording.catalog.refs[launch.branch] = "audited-rows"
    publish = recording.catalog.merge_branch

    def crash_before_assignment(*args, **kwargs):
        raise ConnectionError("process died before the assignment reached the catalogue")

    monkeypatch.setattr(recording.catalog, "merge_branch", crash_before_assignment)
    context = sensor_context([run])
    dagster_wap_sensors.wap_auto_promotion_sensor._raw_fn(context)
    assert recording.evidence.read_report(launch.logical_run_id)["merge_state"] == "merge_started"
    monkeypatch.setattr(recording.catalog, "merge_branch", publish)
    dagster_wap_sensors.wap_auto_promotion_sensor._raw_fn(context)

    report = recording.evidence.read_report(launch.logical_run_id)
    assert report["status"] == "promoted"
    assert recording.catalog.refs["qa"] == "publication-of-audited-rows"


def test_lost_publication_on_a_recording_catalog_is_settled_not_repeated(recording, monkeypatch):
    """A target on the publication commit of the pinned source proves it landed."""
    launch = wap_launch.prepare_wap_launch(logical_run_id="lost-attributed")
    run = run_for(launch)
    launch.record_launch_result(status="launched", dagster_run_id=run.run_id)
    recording.catalog.refs[launch.branch] = "audited-rows"
    publish = recording.catalog.merge_branch

    def lose_response(*args, **kwargs):
        assert publish(*args, **kwargs)
        raise ConnectionError("response lost after conditional assignment")

    monkeypatch.setattr(recording.catalog, "merge_branch", lose_response)
    context = sensor_context([run])
    dagster_wap_sensors.wap_auto_promotion_sensor._raw_fn(context)
    monkeypatch.setattr(recording.catalog, "merge_branch", publish)
    dagster_wap_sensors.wap_auto_promotion_sensor._raw_fn(context)

    report = recording.evidence.read_report(launch.logical_run_id)
    assert report["status"] == "promoted"
    assert recording.catalog.merges == [(launch.branch, "qa")]
    assert recording.catalog.deletes == [launch.branch]


def test_a_sealed_asset_selection_binds_the_run_and_publishes_as_one_commit(environment):
    """A selection launch runs only its sealed assets and lands as one publication."""
    keys = ["dbt/orders", "dlt_orders", "stg_orders"]
    launch = wap_launch.prepare_wap_launch(
        logical_run_id="selection", asset_selection=reversed(keys)
    )
    assert launch.asset_selection == tuple(keys)
    run = run_for(launch)
    run.asset_selection = frozenset(dg.AssetKey.from_user_string(key) for key in keys)
    launch.record_launch_result(status="launched", dagster_run_id=run.run_id)
    wap_launch.verify_wap_execution(run)
    assert environment.evidence.read_report("selection")["asset_selection"] == keys
    assert wap_launch.WapLaunch.recover("selection").asset_selection == tuple(keys)

    environment.catalog.refs[launch.branch] = "audited-rows"
    dagster_wap_sensors.wap_auto_promotion_sensor._raw_fn(sensor_context([run]))
    assert environment.catalog.merges == [(launch.branch, "qa")]
    [meta] = environment.catalog.published_meta
    assert meta.properties["phlo.asset_selection"] == ",".join(keys)


@pytest.mark.parametrize(
    "selection",
    [None, frozenset({dg.AssetKey("dlt_orders")}), frozenset({dg.AssetKey(["other"])})],
)
def test_a_run_with_other_assets_than_its_sealed_selection_never_writes(environment, selection):
    launch = wap_launch.prepare_wap_launch(
        logical_run_id="selection-drift", asset_selection=["dlt_orders", "stg_orders"]
    )
    run = run_for(launch)
    run.asset_selection = selection
    launch.record_launch_result(status="launched", dagster_run_id=run.run_id)
    with pytest.raises(Exception, match="asset selection"):
        wap_launch.verify_wap_execution(run)


def test_an_empty_asset_selection_never_creates_a_branch(environment):
    with pytest.raises(Exception, match="at least one named asset"):
        wap_launch.prepare_wap_launch(logical_run_id="empty", asset_selection=[])
    assert "pipeline-run-empty" not in environment.catalog.refs


MIXED = ["dbt/seed_regions", "dlt_orders", "fct_orders", "orders_export"]
DAILY = ("dlt_orders", "fct_orders")


def _mixed_launch(logical_run_id: str, partition: str = "2026-12-15"):
    return wap_launch.prepare_wap_launch(
        logical_run_id=logical_run_id,
        asset_selection=MIXED,
        partitioning=wap_context.WapPartitioning(partition, DAILY),
    )


def test_a_mixed_selection_seals_its_partition_and_publishes_as_one_commit(environment):
    """Unpartitioned seeds and exports run with daily marts and publish once."""
    launch = _mixed_launch("mixed")
    run = run_for(launch)
    run.tags["dagster/partition"] = "2026-12-15"
    run.asset_selection = frozenset(dg.AssetKey.from_user_string(key) for key in MIXED)
    launch.record_launch_result(status="launched", dagster_run_id=run.run_id)
    binding = wap_launch.verify_wap_execution(run)
    assert binding["partitioning"] == {
        "partition_key": "2026-12-15",
        "partitioned_assets": list(DAILY),
    }
    assert environment.evidence.read_report("mixed")["partitioning"] == binding["partitioning"]
    assert wap_launch.WapLaunch.recover("mixed").partitioning == launch.partitioning
    # Each step builds what the launch sealed for it.
    wap_context.validate_asset_partition(binding, "fct_orders", "2026-12-15")
    wap_context.validate_asset_partition(binding, "orders_export", None)
    with pytest.raises(ValueError, match="sealed '2026-12-15'"):
        wap_context.validate_asset_partition(binding, "fct_orders", "2026-12-14")
    with pytest.raises(ValueError, match="sealed None"):
        # An asset that became partitioned after launch is not what was launched.
        wap_context.validate_asset_partition(binding, "orders_export", "2026-12-15")

    environment.catalog.refs[launch.branch] = "audited-rows"
    dagster_wap_sensors.wap_auto_promotion_sensor._raw_fn(sensor_context([run]))
    assert environment.catalog.merges == [(launch.branch, "qa")]
    [meta] = environment.catalog.published_meta
    assert meta.properties["phlo.asset_selection"] == ",".join(MIXED)
    assert meta.properties["phlo.partition"] == "2026-12-15"


@pytest.mark.parametrize("partition", [None, "2026-12-14"])
def test_a_run_of_another_partition_than_its_launch_never_writes(environment, partition):
    launch = _mixed_launch(f"partition-drift-{partition or 'none'}")
    run = run_for(launch)
    if partition:
        run.tags["dagster/partition"] = partition
    run.asset_selection = frozenset(dg.AssetKey.from_user_string(key) for key in MIXED)
    launch.record_launch_result(status="launched", dagster_run_id=run.run_id)
    with pytest.raises(Exception, match="partition does not match"):
        wap_launch.verify_wap_execution(run)


def test_partitioning_must_name_selected_assets_and_a_key(environment):
    with pytest.raises(Exception, match="outside the sealed asset selection"):
        wap_launch.prepare_wap_launch(
            logical_run_id="outside",
            asset_selection=["dlt_orders"],
            partitioning=wap_context.WapPartitioning("2026-12-15", ("other",)),
        )
    assert "pipeline-run-outside" not in environment.catalog.refs
    with pytest.raises(ValueError, match="needs a partition key"):
        wap_context.WapPartitioning(None, ("dlt_orders",))
    with pytest.raises(ValueError, match="takes no partition key"):
        wap_context.WapPartitioning("2026-12-15", ())


class RebasingCatalog(Catalog):
    """A catalogue that can replay a branch onto a moved target, unless it conflicts."""

    def __init__(self):
        super().__init__()
        self.conflict = False
        self.rebases = []

    def rebase_branch(self, name, *, onto, expected_hash, onto_hash, message=None):
        if self.conflict or self.refs.get(name) != expected_hash:
            return None
        rebased = f"{expected_hash}+{onto_hash}"
        self.rebases.append((name, onto, expected_hash, onto_hash))
        self.refs[name] = rebased
        return rebased


@pytest.mark.parametrize("conflict", [False, True])
def test_a_run_whose_target_moved_is_rebased_unless_they_changed_the_same_table(
    environment, conflict
):
    catalog = RebasingCatalog()
    catalog.refs = dict(environment.catalog.refs)
    catalog.conflict = conflict
    environment.catalog.__class__ = RebasingCatalog
    environment.catalog.__dict__.update(catalog.__dict__)

    launch = wap_launch.prepare_wap_launch(logical_run_id="moved-target")
    run = run_for(launch)
    launch.record_launch_result(status="launched", dagster_run_id=run.run_id)
    environment.catalog.refs[launch.branch] = "staged-1"
    # Another run published to the target after this one launched.
    environment.catalog.refs["qa"] = "other-publisher"

    dagster_wap_sensors.wap_auto_promotion_sensor._raw_fn(sensor_context([run]))

    report = environment.evidence.read_report("moved-target")
    if conflict:
        assert report["failure_reason"] == "target_hash_drift"
        assert report["rebase_refused_on"] == "other-publisher"
        assert environment.catalog.refs["qa"] == "other-publisher"
    else:
        assert report["status"] == "promoted"
        assert environment.catalog.refs["qa"] == "staged-1+other-publisher"
        assert report["rebases"] == [
            {
                "from": "staged-1",
                "to": "staged-1+other-publisher",
                "launched_on": "qa-0",
                "onto": "other-publisher",
            }
        ]


def _staged(environment, name, *, assets=("orders",), data="audited"):
    """A run that phlo launched, that succeeded and that wrote ``data`` to its branch."""
    launch = wap_launch.prepare_wap_launch(logical_run_id=name, asset_selection=list(assets))
    run = run_for(launch, physical=f"physical-{name}")
    run.asset_selection = list(assets)
    launch.record_launch_result(status="launched", dagster_run_id=run.run_id)
    environment.catalog.refs[launch.branch] = data
    return launch, run


def _promote(*runs):
    dagster_wap_sensors.wap_auto_promotion_sensor._raw_fn(sensor_context(list(runs)))


def _clean(*runs):
    dagster_wap_sensors.wap_branch_cleanup_sensor._raw_fn(sensor_context(list(runs)))


@pytest.fixture
def published_after_approval(environment, monkeypatch):
    """Whether every run waits for a person, and no other hold applies."""
    settings = SimpleNamespace(
        second_gold_reviewer=False, require_merge_reason=False, settings_revision=1
    )
    monkeypatch.setattr(wap_sensors, "get_operational_settings", lambda: settings)
    monkeypatch.setattr(dagster_wap_sensors, "_approval_assets", lambda _context: frozenset())

    def require(approval: bool) -> None:
        if approval:
            environment.config.write_text(
                environment.config.read_text(encoding="utf-8") + "  require_approval: true\n",
                encoding="utf-8",
            )
        load_project_model.cache_clear()
        load_wap_config.cache_clear()

    return require


def _undated_branches(environment, monkeypatch, *, launched_hours_ago):
    """Branches as Nessie lists them, without a creation time, and reports of some age."""
    catalog = environment.catalog
    monkeypatch.setattr(
        catalog,
        "list_branches",
        lambda: [
            SimpleNamespace(name=name, hash=value, created_at=None)
            for name, value in catalog.refs.items()
        ],
    )
    moment = datetime.now(UTC) - timedelta(hours=launched_hours_ago)
    for path in environment.evidence.directory.glob("*.json"):
        report = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps({**report, "created_at": moment.isoformat()}), encoding="utf-8")


@pytest.mark.parametrize(("hours", "deleted"), [(23, False), (25, True)])
def test_a_failed_run_is_deleted_after_a_day_on_a_catalogue_without_branch_dates(
    environment, monkeypatch, published_after_approval, hours, deleted
):
    published_after_approval(False)
    launch, run = _staged(environment, "failed-run")
    run.status = dg.DagsterRunStatus.FAILURE
    _promote(run)
    _undated_branches(environment, monkeypatch, launched_hours_ago=hours)

    _clean(run)

    assert (launch.branch not in environment.catalog.refs) is deleted


def test_cleanup_never_deletes_a_good_run_that_promotion_has_not_looked_at(
    environment, monkeypatch, published_after_approval
):
    published_after_approval(False)
    launch, run = _staged(environment, "over-the-weekend")
    _undated_branches(environment, monkeypatch, launched_hours_ago=60)

    _clean(run)
    assert launch.branch in environment.catalog.refs

    _promote(run)
    assert environment.catalog.refs["qa"] == "audited"


def test_a_held_run_that_was_re_executed_can_still_be_approved(
    environment, monkeypatch, published_after_approval, tmp_path
):
    from phlo.wap_approval import decide

    published_after_approval(True)
    launch, run = _staged(environment, "held")
    _promote(run)
    again = run_for(launch, physical="re-executed")
    again.status = dg.DagsterRunStatus.FAILURE
    _undated_branches(environment, monkeypatch, launched_hours_ago=60)

    _clean(again, run)
    decide(tmp_path, "held", decision="approved", actor="alice")
    _promote(run)

    assert environment.catalog.refs["qa"] == "audited"


def test_a_rejection_outlasts_a_catalogue_outage(environment, published_after_approval, tmp_path):
    from phlo.wap_approval import decide

    published_after_approval(True)
    _, run = _staged(environment, "rejected")
    _promote(run)
    decide(tmp_path, "rejected", decision="rejected", actor="bob", reason="bad totals")
    _promote(run)
    environment.catalog.unavailable = True
    _promote(run)
    environment.catalog.unavailable = False
    _promote(run)

    report = environment.evidence.read_report("rejected")
    assert (report["status"], report["failure_reason"]) == (
        "promotion_blocked",
        "approval_rejected",
    )
    rejections = [
        o for o in environment.observations if o.get("merge_outcome") == "rejected_approval"
    ]
    assert len(rejections) == 1


def _busy_target(environment, monkeypatch):
    """A catalogue that can rebase, where another writer is first at the first publication."""
    catalog = environment.catalog

    def rebase(name, *, onto, expected_hash, onto_hash, message=None):
        catalog.refs[name] = f"{expected_hash} on {onto_hash}"
        return catalog.refs[name]

    monkeypatch.setattr(catalog, "rebase_branch", rebase, raising=False)
    merge = catalog.merge_branch
    raced = []

    def merge_branch(source, target="main", **pins):
        if not raced:
            raced.append(True)
            catalog.refs[target] = "another-writer"
        return merge(source, target, **pins)

    monkeypatch.setattr(catalog, "merge_branch", merge_branch)


def test_a_catalogue_that_does_not_answer_keeps_the_run_waiting(
    environment, monkeypatch, published_after_approval
):
    """An outage says nothing about the tables, so nobody is told that they conflict."""
    from phlo.orchestrators.wap.wait import outcome_from_report

    published_after_approval(False)
    _, run = _staged(environment, "away")
    environment.catalog.refs["qa"] = "other-table"

    def away(*_args, **_kwargs):
        raise ConnectionError("no answer")

    monkeypatch.setattr(environment.catalog, "rebase_branch", away, raising=False)
    _promote(run)
    report = environment.evidence.read_report("away")
    assert report["failure_reason"] == "catalog_hash_unavailable"
    assert outcome_from_report(report, logical_run_id="away", run_id="x") is None

    monkeypatch.setattr(
        environment.catalog,
        "rebase_branch",
        lambda name, **pins: environment.catalog.refs.update({name: "moved"}) or "moved",
        raising=False,
    )
    _promote(run)
    assert environment.evidence.read_report("away")["status"] == "promoted"
    assert environment.catalog.refs["qa"] == "moved"


def test_an_approval_holds_when_phlo_moves_the_run_onto_a_newer_target(
    environment, monkeypatch, published_after_approval, tmp_path
):
    from phlo.orchestrators.wap.wait import outcome_from_report
    from phlo.wap_approval import decide

    published_after_approval(True)
    _, run = _staged(environment, "approved")
    _promote(run)
    decide(tmp_path, "approved", decision="approved", actor="alice")
    environment.catalog.refs["qa"] = "other-table"
    _busy_target(environment, monkeypatch)

    _promote(run)
    # Refused once: --wait keeps waiting, since the next pass tries again.
    report = environment.evidence.read_report("approved")
    assert outcome_from_report(report, logical_run_id="approved", run_id="x") is None
    _promote(run)

    report = environment.evidence.read_report("approved")
    assert report["status"] == "promoted"
    assert report["approval"]["decided_by"] == "alice"
    assert environment.catalog.refs["qa"] == "audited on other-table on another-writer"


def test_an_approved_run_that_is_held_later_no_longer_waits_for_a_person(
    environment, published_after_approval, tmp_path
):
    from phlo.wap_approval import decide

    published_after_approval(True)
    _, run = _staged(environment, "drifted")
    _promote(run)
    decide(tmp_path, "drifted", decision="approved", actor="alice")
    environment.catalog.refs["qa"] = "same-table-changed"
    _promote(run)

    report = environment.evidence.read_report("drifted")
    assert report["failure_reason"] == "target_hash_drift"
    assert not report.get("review_message")
    assert not report.get("review_required")


def _cut_off_while_publishing(environment, monkeypatch, run):
    class Killed(BaseException):
        pass

    def die(*_args, **_kwargs):
        raise Killed

    with monkeypatch.context() as patch:
        patch.setattr(environment.catalog, "merge_branch", die)
        with pytest.raises(Killed):
            _promote(run)


def test_a_publication_cut_off_half_way_is_settled_before_other_runs(
    environment, monkeypatch, published_after_approval
):
    published_after_approval(False)
    _, first = _staged(environment, "first", data="first-data")
    _, second = _staged(environment, "second", assets=("customers",), data="second-data")
    _cut_off_while_publishing(environment, monkeypatch, first)

    _promote(second, first)  # Newest first, as Dagster lists them.

    assert environment.evidence.read_report("first")["status"] == "promoted"


@pytest.mark.parametrize("published", [True, False, None])
def test_the_targets_history_settles_a_publication_another_writer_passed(
    environment, monkeypatch, published_after_approval, published
):
    published_after_approval(False)
    _, run = _staged(environment, "cut-off")
    _cut_off_while_publishing(environment, monkeypatch, run)
    environment.catalog.refs["qa"] = "someone-else"
    asked = []

    def was_published(ref, *, source_hash, since_hash):
        asked.append((ref, source_hash, since_hash))
        return published

    monkeypatch.setattr(environment.catalog, "was_published", was_published, raising=False)
    _promote(run)

    assert asked == [("qa", "audited", "qa-0")]
    report = environment.evidence.read_report("cut-off")
    if published:
        assert report["status"] == "promoted"
        assert environment.catalog.merges == []
    elif published is None:
        assert report["failure_reason"] == "merge_outcome_unknown"
    else:
        # It never landed, so it is judged against the target as it is now.
        _promote(run)
        report = environment.evidence.read_report("cut-off")
        assert report["failure_reason"] == "target_hash_drift"


def _settle(tmp_path, run_id, outcome):
    from phlo.wap_settle import request_settlement

    return request_settlement(
        tmp_path, run_id, outcome, actor="local:ana", reason="Read the history of qa"
    )


@pytest.mark.parametrize("outcome", ["published", "not_published"])
def test_a_person_settles_a_publication_whose_outcome_is_unknown(
    environment, monkeypatch, published_after_approval, tmp_path, outcome
):
    from phlo.wap_settle import WapSettlements

    published_after_approval(False)
    launch, run = _staged(environment, "cut-off")
    _cut_off_while_publishing(environment, monkeypatch, run)
    environment.catalog.refs["qa"] = "someone-else"
    _promote(run)
    held = environment.evidence.read_report("cut-off")
    assert held["failure_reason"] == "merge_outcome_unknown"

    _settle(tmp_path, "cut-off", outcome)
    _promote(run)
    _promote(run)

    report = environment.evidence.read_report("cut-off")
    assert report["settlement"]["outcome"] == outcome
    assert report["settlement"]["decided_by"] == "local:ana"
    assert report["settlement"]["reason"] == "Read the history of qa"
    # Nothing is published on a person's word: the target keeps what it had.
    assert environment.catalog.merges == []
    assert environment.catalog.refs["qa"] == "someone-else"
    assert WapSettlements(tmp_path).requested() == []
    if outcome == "published":
        assert report["status"] == "promoted"
        assert launch.branch not in environment.catalog.refs
    else:
        # Judged again against the target as it is now, which has moved.
        assert report["failure_reason"] == "target_hash_drift"
        assert launch.branch in environment.catalog.refs


def test_a_run_a_second_person_published_is_finished_once_they_say_so(
    environment, monkeypatch, published_after_approval, tmp_path
):
    from phlo.wap_approval import unpublished_runs
    from phlo.wap_settle import SettleError

    published_after_approval(False)
    monkeypatch.setattr(
        wap_sensors,
        "get_operational_settings",
        lambda: SimpleNamespace(
            second_gold_reviewer=True, require_merge_reason=False, settings_revision=1
        ),
    )
    launch, run = _staged(environment, "gold")
    _promote(run)
    held = environment.evidence.read_report("gold")
    assert held["failure_reason"] == "independent_gold_review_required"
    with pytest.raises(SettleError, match="second person"):
        _settle(tmp_path, "gold", "not_published")

    # Said too early: the target has not moved, so nothing can be in it.
    _settle(tmp_path, "gold", "published")
    _promote(run)
    assert environment.evidence.read_report("gold")["status"] == "promotion_blocked"
    assert launch.branch in environment.catalog.refs
    [item] = unpublished_runs(tmp_path)
    assert "nothing went live" in item["note"]

    environment.catalog.refs["qa"] = "merged-by-a-reviewer"
    _settle(tmp_path, "gold", "published")
    _promote(run)

    report = environment.evidence.read_report("gold")
    assert report["status"] == "promoted"
    assert report["settlement"]["held_for"] == "independent_gold_review_required"
    assert launch.branch not in environment.catalog.refs
    assert environment.catalog.merges == []


def test_nobody_can_say_published_while_the_target_never_moved(
    environment, monkeypatch, published_after_approval, tmp_path
):
    published_after_approval(False)
    launch, run = _staged(environment, "cut-off")
    _cut_off_while_publishing(environment, monkeypatch, run)
    environment.catalog.refs[launch.branch] = "changed-since"
    _promote(run)
    held = environment.evidence.read_report("cut-off")
    assert held["failure_reason"] == "merge_outcome_unknown"

    _settle(tmp_path, "cut-off", "published")
    _promote(run)

    report = environment.evidence.read_report("cut-off")
    assert report["failure_reason"] == "merge_outcome_unknown"
    assert "nothing went live" in report["settlement_refused"]
    assert launch.branch in environment.catalog.refs


def test_a_settlement_answers_only_the_hold_it_was_given_for(
    environment, monkeypatch, published_after_approval, tmp_path
):
    from phlo.wap_settle import SettleError, WapSettlements

    published_after_approval(False)
    _, run = _staged(environment, "cut-off")
    with pytest.raises(SettleError, match="No such WAP run"):
        _settle(tmp_path, "unknown", "published")
    with pytest.raises(SettleError, match="phlo knows how this run stands"):
        _settle(tmp_path, "cut-off", "published")
    _cut_off_while_publishing(environment, monkeypatch, run)
    environment.catalog.refs["qa"] = "someone-else"
    _promote(run)
    _settle(tmp_path, "cut-off", "not_published")
    with pytest.raises(SettleError, match="already settled cut-off as not published"):
        _settle(tmp_path, "cut-off", "published")

    # The catalog's own proof goes first, whatever a person said.
    environment.catalog.refs["qa"] = "audited"
    _promote(run)
    assert environment.evidence.read_report("cut-off")["status"] == "promoted"
    assert WapSettlements(tmp_path).requested() == []
