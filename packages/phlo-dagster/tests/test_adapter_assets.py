"""Asset policies, scoped execution, and deferred failures without external services."""

from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import dagster as dg
import pytest
from phlo.capabilities.specs import (
    AssetCheckSpec,
    AssetSpec,
    CheckResult,
    MaterializeResult,
    PartitionSpec,
    ResourceSpec,
    RunGroupResult,
    RunGroupSpec,
    RunSpec,
)
from phlo.exceptions import NonRetryableError

from phlo_dagster import adapter


@pytest.fixture
def execution(monkeypatch):
    active = []
    events = []
    policies = {}

    @contextmanager
    def scope(name, **kwargs):
        active.append(name)
        events.append((name, "enter", kwargs))
        try:
            yield SimpleNamespace(set=lambda **said: events.append((name, "set", said)))
        except dg.Failure:
            events.append((name, "failed", kwargs))
            raise
        finally:
            active.pop()

    def asset(**kwargs):
        policies.update(kwargs)
        return lambda fn: fn

    monkeypatch.setattr(adapter.dg, "asset", asset)
    monkeypatch.setattr(
        adapter, "setup_logging", lambda **kwargs: events.append(("logging", kwargs))
    )
    monkeypatch.setattr(
        adapter.phlo_observe, "dagster_run_scope", lambda context, **kw: scope("run", **kw)
    )
    monkeypatch.setattr(adapter.phlo_observe, "dagster_step", lambda context: scope("step"))
    monkeypatch.setattr(
        adapter.phlo_observe,
        "emit_materialization",
        lambda context, **kw: scope("materialize", **kw),
    )
    monkeypatch.setattr(
        adapter.phlo_observe,
        "emit_asset_check",
        lambda context, **kw: events.append(("check", tuple(active), kw)),
    )
    return active, events, policies


def _execute(fn, **kwargs):
    spec = AssetSpec(key="raw.orders", group=None, description=None, run=RunSpec(fn=fn), **kwargs)
    execute = adapter.DagsterOrchestratorAdapter()._build_asset(spec)
    context = SimpleNamespace(
        run=SimpleNamespace(run_id="physical-run", tags={}), has_partition_key=False
    )
    return execute(context)


def test_a_table_without_a_description_shows_none():
    spec = AssetSpec(key="orders", group=None, description=None, run=RunSpec(fn=lambda _: []))
    asset = adapter.DagsterOrchestratorAdapter()._build_asset(spec)
    assert not asset.descriptions_by_key.get(dg.AssetKey(["orders"]))


def test_asset_policies():
    spec = AssetSpec(
        key="raw.orders",
        group="raw",
        description="Orders",
        partitions=PartitionSpec(kind="daily"),
        deps=["raw.customers"],
        resources={"store"},
        metadata={"rows": 2},
        checks=[
            AssetCheckSpec(name="volume", asset_key="raw.orders"),
            AssetCheckSpec(name="external", asset_key="raw.orders", fn=lambda runtime: None),
        ],
        run=RunSpec(
            fn=lambda runtime: [],
            max_runtime_seconds=60,
            max_retries=2,
            retry_delay_seconds=0,
            cron="0 0 * * *",
            freshness_hours=(1, 2),
        ),
    )
    definitions = adapter.DagsterOrchestratorAdapter().build_definitions(
        assets=[spec], checks=[], resources=[ResourceSpec(name="store", resource=object())]
    )
    key = dg.AssetKey(["raw", "orders"])
    asset = definitions.resolve_assets_def(key)
    assert asset.asset_deps[key] == {dg.AssetKey(["raw", "customers"])}
    assert asset.group_names_by_key[key] == "raw"
    assert "store" in asset.required_resource_keys
    assert asset.op.tags == {"dagster/max_runtime": "60"}
    assert asset.op.retry_policy == dg.RetryPolicy(max_retries=2, delay=0)
    assert asset.automation_conditions_by_key[key].get_label() == "on_cron(0 0 * * *, UTC)"
    assert asset.get_asset_spec(key).freshness_policy == dg.FreshnessPolicy.time_window(
        warn_window=timedelta(hours=1), fail_window=timedelta(hours=2)
    )
    assert "2025-01-01" in asset.partitions_def.get_partition_keys()
    assert [check.name for check in asset.check_specs] == ["volume"]


@pytest.mark.parametrize(
    "results", [None, [], [object()], [MaterializeResult(metadata={"rows": 3}, status="success")]]
)
def test_materializations_never_suspend_with_correlation(execution, results):
    active, events, _ = execution

    def run(runtime):
        assert active == ["run", "step"]
        assert runtime.run_id == "physical-run"
        return results

    iterator = _execute(run)
    result = next(iterator)
    assert isinstance(result, dg.MaterializeResult)
    assert active == []
    with pytest.raises(StopIteration):
        next(iterator)
    assert len([event for event in events if event[0] == "materialize"]) == 1


@pytest.mark.parametrize("status", ["failure", "FAILED", "error"])
def test_checks_are_emitted_in_step_and_yielded_before_failure(execution, status):
    active, events, _ = execution
    results = [
        MaterializeResult(status="success"),
        MaterializeResult(status=status, metadata={"reason": "boom"}),
        CheckResult(check_name="volume", asset_key="raw.orders", passed=False),
        CheckResult(check_name="freshness", asset_key="raw.orders", passed=True, severity="warn"),
        CheckResult(check_name="other", asset_key="raw.orders", passed=True),
    ]
    iterator = _execute(lambda runtime: results)
    for name in ("volume", "freshness", "other"):
        assert next(iterator).check_name == name
        assert active == []
    with pytest.raises(dg.Failure, match="Asset run reported status") as exc:
        next(iterator)
    assert exc.value.metadata["reason"].value == "boom"
    assert not any(event[0] == "materialize" for event in events)
    checks = [event for event in events if event[0] == "check"]
    assert all(event[1] == ("run", "step") for event in checks)
    assert [event[2]["severity"] for event in checks] == ["error", "warn", "info"]
    assert any(event[:2] == ("step", "failed") for event in events)


def test_user_failure_and_non_dagster_exception_leave_scopes(execution):
    active, _, _ = execution

    def failed(runtime):
        raise dg.Failure("user failure")

    with pytest.raises(dg.Failure, match="user failure"):
        next(_execute(failed))
    assert active == []

    def broken(runtime):
        raise ValueError("broken")

    with pytest.raises(ValueError, match="broken"):
        next(_execute(broken))
    assert active == []


def test_a_step_says_how_many_rows_it_wrote(execution):
    """Its materializations are reported after it ended, too late for its own line."""
    _, events, _ = execution

    list(_execute(lambda runtime: [MaterializeResult(metadata={"rows_inserted": 20})]))

    said = events.index(("step", "set", {"rows": 20}))
    assert said < next(i for i, event in enumerate(events) if event[0] == "materialize")


@pytest.fixture
def candidate_environments(monkeypatch):
    monkeypatch.setattr(
        "phlo.config.project.get_environment_targets",
        lambda: {"research": SimpleNamespace(nessie_ref="release_test")},
    )


def test_source_owned_candidate_executes_with_wap_enabled(
    execution, monkeypatch, candidate_environments
):
    from phlo.capabilities.specs import IsolatedWriteSpec

    writes = []
    monkeypatch.setattr(
        "phlo.infrastructure.load_wap_config", lambda: SimpleNamespace(enabled=True)
    )
    monkeypatch.setattr(
        "phlo.orchestrators.wap.launch.verify_wap_execution",
        lambda *args, **kwargs: pytest.fail("Candidate must not enter WAP promotion"),
    )
    spec = AssetSpec(
        key="reviewed_csv",
        group=None,
        description=None,
        run=RunSpec(
            fn=lambda runtime: writes.append(runtime.tags["phlo/ref"]),
            isolated_write=IsolatedWriteSpec(ref="sandbox-upload-abc", actor="alice"),
        ),
    )
    context = SimpleNamespace(
        run=SimpleNamespace(
            run_id="candidate-run",
            tags={"phlo/ref": "sandbox-upload-abc", "phlo/actor": "alice"},
        )
    )
    assert len(list(adapter._execute_asset(context, spec))) == 1
    assert writes == ["sandbox-upload-abc"]


@pytest.mark.parametrize(
    "changes",
    [
        {"phlo/ref": "main"},
        {"phlo/ref": "other-candidate"},
        {"phlo/actor": "bob"},
        {"phlo/actor": ""},
        {"phlo/wap_branch": "sandbox-upload-abc"},
        {"phlo/wap_binding": "forged-binding"},
    ],
)
def test_isolated_candidate_rejects_identity_or_promotion_tag_changes(
    execution, monkeypatch, candidate_environments, changes
):
    from phlo.capabilities.specs import IsolatedWriteSpec
    from phlo.exceptions import PhloConfigError

    monkeypatch.setattr(
        "phlo.infrastructure.load_wap_config", lambda: SimpleNamespace(enabled=True)
    )
    writes = []
    spec = AssetSpec(
        key="reviewed_csv",
        group=None,
        description=None,
        run=RunSpec(
            fn=lambda runtime: writes.append("write"),
            isolated_write=IsolatedWriteSpec(ref="sandbox-upload-abc", actor="alice"),
        ),
    )
    tags = {"phlo/ref": "sandbox-upload-abc", "phlo/actor": "alice", **changes}
    context = SimpleNamespace(run=SimpleNamespace(run_id="candidate-run", tags=tags))
    with pytest.raises(PhloConfigError, match="may only write to its reviewed"):
        list(adapter._execute_asset(context, spec))
    assert writes == []


@pytest.mark.parametrize(
    "day,hours,tags",
    [
        ("2026-03-29", 23, {"phlo/interval_mode": "replay"}),
        ("2026-10-25", 25, {"dagster/backfill": "historical-orders"}),
    ],
)
def test_calendar_intervals_cross_london_dst(day, hours, tags):
    """The actual Dagster runtime supplies instants, not a guessed 24-hour day."""
    from datetime import date

    spec = AssetSpec(
        key="interval_orders",
        group=None,
        description=None,
        partitions=PartitionSpec(
            kind="daily", start_date=date(2026, 1, 1), timezone="Europe/London"
        ),
    )
    partitions = adapter._asset_policies(spec)["partitions_def"]
    observed = []

    @dg.asset(partitions_def=partitions)
    def interval_orders(context):
        routing = adapter.DagsterRuntime(context).routing
        observed.append(routing)

    result = dg.materialize([interval_orders], partition_key=day, tags=tags)
    assert result.success
    assert observed[0].data_interval.end - observed[0].data_interval.start == timedelta(hours=hours)
    assert observed[0].interval_mode == "replay"


def test_caller_tags_cannot_exempt_ordinary_asset_from_wap(execution, monkeypatch):
    monkeypatch.setattr(
        "phlo.infrastructure.load_wap_config", lambda: SimpleNamespace(enabled=True)
    )
    verified = []

    def require_manifest(run, **kwargs):
        verified.append(run.run_id)
        raise ValueError("Missing WAP manifest")

    monkeypatch.setattr("phlo.orchestrators.wap.launch.verify_wap_execution", require_manifest)
    writes = []
    spec = AssetSpec(
        key="ordinary",
        group=None,
        description=None,
        run=RunSpec(fn=lambda runtime: writes.append("write")),
    )
    tags = {
        "phlo/ref": "sandbox-upload-abc",
        "phlo/actor": "alice",
        "phlo/isolated_write": "true",
        "phlo/skip_wap": "true",
    }
    context = SimpleNamespace(run=SimpleNamespace(run_id="ordinary-run", tags=tags))
    with pytest.raises(dg.Failure, match="Missing WAP manifest") as refused:
        list(adapter._execute_asset(context, spec))
    # Retrying cannot turn a run into the launch it is not.
    assert refused.value.allow_retries is False
    assert verified == ["ordinary-run"]
    assert writes == []


def test_isolated_contract_cannot_write_configured_custom_primary(
    execution, monkeypatch, candidate_environments
):
    from phlo.capabilities.specs import IsolatedWriteSpec
    from phlo.exceptions import PhloConfigError

    monkeypatch.setattr(
        "phlo.infrastructure.load_wap_config", lambda: SimpleNamespace(enabled=True)
    )
    writes = []
    spec = AssetSpec(
        key="unsafe_direct_write",
        group=None,
        description=None,
        run=RunSpec(
            fn=lambda runtime: writes.append("write"),
            isolated_write=IsolatedWriteSpec(ref="release_test", actor="alice"),
        ),
    )
    context = SimpleNamespace(
        run=SimpleNamespace(
            run_id="candidate-run", tags={"phlo/ref": "release_test", "phlo/actor": "alice"}
        )
    )
    with pytest.raises(PhloConfigError, match="may only write to its reviewed"):
        list(adapter._execute_asset(context, spec))
    assert writes == []


def test_cron_assets_get_a_running_automation_sensor() -> None:
    """A declared cron must launch runs without starting a sensor by hand."""

    def spec(key: str, cron: str | None) -> AssetSpec:
        return AssetSpec(
            key=key, group="raw", description=key, run=RunSpec(fn=lambda runtime: [], cron=cron)
        )

    definitions = adapter.DagsterOrchestratorAdapter().build_definitions(
        assets=[spec("raw.scheduled", "*/10 * * * *"), spec("raw.manual", None)],
        checks=[],
        resources=[],
    )

    (sensor,) = definitions.sensors
    assert sensor.name == adapter.CRON_SENSOR_NAME
    assert sensor.default_status == dg.DefaultSensorStatus.RUNNING
    selected = sensor.asset_selection.resolve(definitions.resolve_asset_graph())
    assert selected == {dg.AssetKey(["raw", "scheduled"])}

    unscheduled = adapter.DagsterOrchestratorAdapter().build_definitions(
        assets=[spec("raw.manual", None)], checks=[], resources=[]
    )
    assert not unscheduled.sensors


def _cron_spec(key: str, cron: str | None = "*/10 * * * *") -> AssetSpec:
    return AssetSpec(
        key=key, group="raw", description=key, run=RunSpec(fn=lambda runtime: [], cron=cron)
    )


def test_wap_projects_run_cron_assets_through_wap_schedules(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Under WAP each cron becomes a schedule that prepares and submits a WAP launch.

    Assets sharing a cron and partitioning launch together; no automation
    condition is left for any automation sensor to start unprepared runs.
    """
    import phlo.infrastructure

    from phlo_dagster import wap_schedules

    monkeypatch.setattr(
        phlo.infrastructure, "load_wap_config", lambda: SimpleNamespace(enabled=True)
    )
    monkeypatch.setattr(wap_schedules, "_wap_enabled", lambda: True)
    launches = []

    def launch(trigger, keys, partition, partitioned=()):
        launches.append((trigger, list(keys), partition))
        return "Launched WAP run"

    monkeypatch.setattr(wap_schedules, "launch_unattended_wap", launch)

    definitions = adapter.DagsterOrchestratorAdapter().build_definitions(
        assets=[
            _cron_spec("raw.first"),
            _cron_spec("raw.second"),
            _cron_spec("raw.hourly", "0 * * * *"),
            _cron_spec("raw.manual", None),
        ],
        checks=[],
        resources=[],
    )

    # No automation sensor: only the sensor that starts launches queued behind
    # an earlier run of the same assets.
    assert [sensor.name for sensor in definitions.sensors] == [wap_schedules.QUEUED_LAUNCH_SENSOR]
    schedules = {schedule.cron_schedule: schedule for schedule in definitions.schedules}
    assert set(schedules) == {"*/10 * * * *", "0 * * * *"}
    every_ten = schedules["*/10 * * * *"]
    assert every_ten.name.startswith(wap_schedules.WAP_SCHEDULE_PREFIX)
    assert every_ten.execution_timezone == "UTC"
    assert every_ten.default_status == dg.DefaultScheduleStatus.RUNNING
    graph = definitions.resolve_asset_graph()
    assert all(graph.get(key).automation_condition is None for key in graph.get_all_asset_keys())

    tick = datetime(2026, 12, 17, 10, 30, tzinfo=UTC)
    with dg.build_schedule_context(scheduled_execution_time=tick) as context:
        result = every_ten.evaluate_tick(context)
    assert result.run_requests == []
    [(trigger, keys, partition)] = launches
    assert keys == ["raw/first", "raw/second"]
    assert (trigger.kind, trigger.name) == ("cron", every_ten.name)
    assert trigger.occurrence == tick.isoformat()
    assert trigger.tags == {"phlo/schedule_name": every_ten.name, "phlo/trigger": "cron"}
    # The same tick names the same logical run, so a retried tick cannot launch twice.
    assert (
        trigger.logical_run_id
        == wap_schedules.WapTrigger("cron", every_ten.name, tick.isoformat()).logical_run_id
    )
    assert partition is None


def test_a_manual_only_wap_project_still_starts_requested_launches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Observatory Materialize queues launches; the sensor must exist to start them."""
    import phlo.infrastructure

    from phlo_dagster import wap_schedules

    monkeypatch.setattr(
        phlo.infrastructure, "load_wap_config", lambda: SimpleNamespace(enabled=True)
    )
    monkeypatch.setattr(wap_schedules, "_wap_enabled", lambda: True)
    definitions = adapter.DagsterOrchestratorAdapter().build_definitions(
        assets=[_cron_spec("raw.manual", None)], checks=[], resources=[]
    )
    assert [sensor.name for sensor in definitions.sensors] == [wap_schedules.QUEUED_LAUNCH_SENSOR]


@pytest.mark.parametrize(
    ("project_target", "expected_cron_keys"),
    [
        (dg.AssetSelection.all(), None),
        (dg.AssetSelection.assets(["raw", "first"]), {dg.AssetKey(["raw", "second"])}),
    ],
)
def test_project_automation_sensor_keeps_the_cron_assets_it_targets(
    project_target: dg.AssetSelection, expected_cron_keys: set[dg.AssetKey] | None
) -> None:
    """Dagster refuses overlapping automation sensors, so the project sensor wins."""
    from phlo_dagster.framework.definitions import _cede_cron_assets_to_project_sensors

    phlo_defs = adapter.DagsterOrchestratorAdapter().build_definitions(
        assets=[_cron_spec("raw.first"), _cron_spec("raw.second")], checks=[], resources=[]
    )
    project_sensor = dg.AutomationConditionSensorDefinition("project_sensor", target=project_target)
    merged = dg.Definitions.merge(phlo_defs, dg.Definitions(sensors=[project_sensor]))

    sensors = _cede_cron_assets_to_project_sensors(merged)
    final = dg.Definitions(assets=merged.assets, sensors=sensors)
    final.get_repository_def()  # raises DagsterInvalidDefinitionError on overlap

    cron_sensors = [s for s in sensors if s.name == adapter.CRON_SENSOR_NAME]
    if expected_cron_keys is None:
        assert cron_sensors == []
    else:
        (cron_sensor,) = cron_sensors
        assert cron_sensor.default_status == dg.DefaultSensorStatus.RUNNING
        graph = final.resolve_asset_graph()
        assert cron_sensor.asset_selection.resolve(graph) == expected_cron_keys


def test_grouped_assets_keep_subset_results_and_failures():
    """A provider group retains asset identities and successful siblings on failure."""

    def run(runtime, selected):
        assert runtime.asset_key is None
        assert selected == frozenset({"raw.first", "raw.second"})
        return RunGroupResult(
            {
                "raw.first": [MaterializeResult(status="success", metadata={"rows": 7})],
                "raw.second": [
                    CheckResult("valid", "raw.second", passed=False, severity="error"),
                    MaterializeResult(status="failure"),
                ],
            }
        )

    group = RunGroupSpec(name="provider_project", fn=run)
    assets = [
        AssetSpec(
            key=key,
            group="raw",
            description=key,
            run=RunSpec(fn=lambda runtime: pytest.fail("Individual runner used"), group=group),
            checks=[AssetCheckSpec("valid", key)] if key == "raw.second" else [],
        )
        for key in ("raw.first", "raw.second", "raw.unselected")
    ]
    definitions = adapter.DagsterOrchestratorAdapter().build_definitions(
        assets=assets, checks=[], resources=[]
    )
    assert len(definitions.assets) == 1
    result = definitions.resolve_implicit_global_asset_job_def().execute_in_process(
        asset_selection=[dg.AssetKey(["raw", "first"]), dg.AssetKey(["raw", "second"])],
        raise_on_error=False,
    )
    assert not result.success
    assert [e.asset_key for e in result.get_asset_materialization_events()] == [
        dg.AssetKey(["raw", "first"])
    ]
    (check,) = result.get_asset_check_evaluations()
    assert check.asset_key == dg.AssetKey(["raw", "second"]) and not check.passed
    (failure,) = [e for e in result.all_events if e.event_type_value == "STEP_FAILURE"]
    errors = failure.step_failure_data.user_failure_data.metadata[adapter.ASSET_ERRORS_METADATA]
    assert list(errors.value) == ["raw.second"]


def test_groups_preserve_external_dependencies_and_individual_policies():
    """Grouping cannot introduce a cycle through a non-group asset or erase retries."""
    group = RunGroupSpec(name="project", fn=lambda runtime, selected: RunGroupResult({}))
    first = AssetSpec(
        key="first", group=None, description=None, run=RunSpec(fn=lambda runtime: [], group=group)
    )
    bridge = AssetSpec(
        key="bridge",
        group=None,
        description=None,
        deps=["first"],
        run=RunSpec(fn=lambda runtime: []),
    )
    last = replace(first, key="last", deps=["bridge"])
    builder = adapter.DagsterOrchestratorAdapter()
    definitions = builder.build_definitions(assets=[first, bridge, last], checks=[], resources=[])
    definitions.get_repository_def()
    assert len(definitions.assets) == 3
    last = replace(last, deps=[], run=replace(last.run, max_retries=2))
    definitions = builder.build_definitions(assets=[first, last], checks=[], resources=[])
    assert len(definitions.assets) == 2
    assert definitions.resolve_assets_def("last").op.retry_policy.max_retries == 2


def test_a_table_with_one_freshness_limit_stays_in_its_group():
    group = RunGroupSpec(name="project", fn=lambda runtime, selected: RunGroupResult({}))
    first = AssetSpec(
        key="first", group=None, description=None, run=RunSpec(fn=lambda runtime: [], group=group)
    )
    watched = replace(first, key="watched", run=replace(first.run, freshness_hours=(24, 24)))
    definitions = adapter.DagsterOrchestratorAdapter().build_definitions(
        assets=[first, watched], checks=[], resources=[]
    )
    assert len(definitions.assets) == 1
    group_def = definitions.resolve_assets_def("watched")
    policies = {
        key.to_user_string(): group_def.get_asset_spec(key).freshness_policy
        for key in group_def.keys
    }
    # Dagster takes no warning that comes at the same moment as the failure.
    limit = dg.FreshnessPolicy.time_window(fail_window=timedelta(hours=24))
    assert policies == {"first": None, "watched": limit}


def test_cross_project_groups_do_not_contract_an_acyclic_graph_into_a_cycle():
    groups = [
        RunGroupSpec(name=name, fn=lambda runtime, selected: RunGroupResult({}))
        for name in ("a", "b")
    ]
    specs = [
        AssetSpec(
            key=key,
            group=None,
            description=None,
            deps=deps,
            run=RunSpec(fn=lambda runtime: [], group=groups[group]),
        )
        for key, deps, group in (("a1", [], 0), ("a2", ["b2"], 0), ("b1", ["a1"], 1), ("b2", [], 1))
    ]
    definitions = adapter.DagsterOrchestratorAdapter().build_definitions(
        assets=specs, checks=[], resources=[]
    )
    definitions.get_repository_def()
    assert len(definitions.assets) == 4


def test_full_refresh_keeps_independent_branches_after_failure():
    def runner(runtime):
        if runtime.asset_key == "first":
            return [MaterializeResult(status="failure")]
        assert runtime.asset_key == "refresh"
        assert runtime.tags["phlo/full_refresh_asset"] == "refresh"
        return [MaterializeResult(status="success")]

    group = RunGroupSpec(name="project", fn=lambda *a: pytest.fail("Grouped full refresh"))
    specs = [
        AssetSpec(
            key=key, group=None, description=None, deps=deps, run=RunSpec(fn=runner, group=group)
        )
        for key, deps in (("first", []), ("dependent", ["first"]), ("refresh", []))
    ]
    definitions = adapter.DagsterOrchestratorAdapter().build_definitions(
        assets=specs, checks=[], resources=[]
    )
    result = definitions.resolve_implicit_global_asset_job_def().execute_in_process(
        tags={"phlo/full_refresh_asset": "refresh"}, raise_on_error=False
    )
    assert not result.success
    assert [e.asset_key.to_user_string() for e in result.get_asset_materialization_events()] == [
        "refresh"
    ]


def test_invocation_failure_keeps_all_successful_asset_outcomes():
    group = RunGroupSpec(
        name="project",
        fn=lambda runtime, selected: RunGroupResult(
            {key: [MaterializeResult(status="success")] for key in selected},
            error="End hook failed",
        ),
    )
    specs = [
        AssetSpec(
            key=key, group=None, description=None, run=RunSpec(fn=lambda runtime: [], group=group)
        )
        for key in ("first", "second")
    ]
    definitions = adapter.DagsterOrchestratorAdapter().build_definitions(
        assets=specs, checks=[], resources=[]
    )
    result = definitions.resolve_implicit_global_asset_job_def().execute_in_process(
        raise_on_error=False
    )
    assert not result.success
    assert {e.asset_key.to_user_string() for e in result.get_asset_materialization_events()} == {
        "first",
        "second",
    }


def test_check_only_selection_is_rejected_before_provider_execution():
    group = RunGroupSpec(name="project", fn=lambda *a: pytest.fail("Unexpected provider execution"))
    specs = [
        AssetSpec(
            key=key,
            group=None,
            description=None,
            checks=[AssetCheckSpec("valid", key)],
            run=RunSpec(fn=lambda runtime: [], group=group),
        )
        for key in ("first", "second")
    ]
    definitions = adapter.DagsterOrchestratorAdapter().build_definitions(
        assets=specs, checks=[], resources=[]
    )
    job = dg.define_asset_job("checks", selection=dg.AssetSelection.checks_for_assets("first"))
    definitions = dg.Definitions.merge(definitions, dg.Definitions(jobs=[job]))
    result = definitions.resolve_job_def("checks").execute_in_process(raise_on_error=False)
    assert not result.success
    assert result.get_asset_check_evaluations() == []
    failure = result.get_step_failure_events()[0].event_specific_data.user_failure_data
    assert (
        failure.description
        == "Select each check's asset too; attached checks execute with their asset"
    )


def test_a_step_retried_inside_a_run_is_a_new_attempt():
    """Regression: every in-run retry reported attempt 1, so its evidence clashed."""
    observed = []

    @dg.asset(retry_policy=dg.RetryPolicy(max_retries=2))
    def flaky(context):
        observed.append(adapter.DagsterRuntime(context).routing.attempt)
        if len(observed) < 3:
            raise RuntimeError("try again")

    assert dg.materialize([flaky]).success
    assert observed == [1, 2, 3]


def test_an_explicit_attempt_tag_wins_over_the_retry_count():
    observed = []

    @dg.asset
    def tagged(context):
        observed.append(adapter.DagsterRuntime(context).routing.attempt)

    assert dg.materialize([tagged], tags={"phlo/attempt": "4"}).success
    assert observed == [4]


def test_unpartitioned_asset_has_no_partition_in_a_partitioned_run():
    """A seed next to daily models runs once, with no partition of its own."""
    seen: dict[str, str | None] = {}

    @dg.asset
    def seed(context):
        seen["seed"] = adapter.DagsterRuntime(context).partition_key

    @dg.asset(partitions_def=dg.DailyPartitionsDefinition(start_date="2026-01-01"), deps=[seed])
    def model(context):
        seen["model"] = adapter.DagsterRuntime(context).partition_key

    assert dg.materialize([seed, model], partition_key="2026-02-01").success
    assert seen == {"seed": None, "model": "2026-02-01"}


def _attempts_until_failure(error: Exception) -> tuple[int, dg.ExecuteInProcessResult]:
    attempts = []

    def run(runtime):
        # Like dlt ingestion: a generator that fails while it is consumed.
        attempts.append(runtime.run_id)
        raise error
        yield

    spec = AssetSpec(
        key="rejected",
        group=None,
        description=None,
        run=RunSpec(fn=run, max_retries=2, retry_delay_seconds=0),
    )
    definitions = adapter.DagsterOrchestratorAdapter().build_definitions(
        assets=[spec], checks=[], resources=[]
    )
    result = dg.materialize([definitions.resolve_assets_def("rejected")], raise_on_error=False)
    return len(attempts), result


@pytest.mark.parametrize(
    "error",
    [
        ValueError("row 3: amount is not a number"),
        NonRetryableError("export is empty"),
        RuntimeError("extract worker process crashed"),
    ],
)
def test_an_error_a_retry_cannot_fix_fails_once_with_its_message(error):
    attempts, result = _attempts_until_failure(error)
    assert attempts == 1
    assert not result.success
    (failure,) = [event for event in result.all_events if event.is_step_failure]
    message = failure.step_failure_data.user_failure_data.description
    assert message.startswith(f"{type(error).__name__}: {error}")
    assert "not retried" in message


def test_a_transient_error_is_still_retried():
    attempts, result = _attempts_until_failure(ConnectionError("source reset the connection"))
    assert attempts == 3
    assert not result.success


def test_a_wap_cron_runs_unpartitioned_and_partitioned_assets_as_one_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Seeds, daily marts and exports on one cron publish as one commit per tick.

    Only a second partitioning on the same cron needs its own schedule.
    """
    import phlo.infrastructure
    from phlo.capabilities.specs import PartitionSpec

    from phlo_dagster import wap_schedules

    monkeypatch.setattr(
        phlo.infrastructure, "load_wap_config", lambda: SimpleNamespace(enabled=True)
    )
    monkeypatch.setattr(wap_schedules, "_wap_enabled", lambda: True)
    launches = []

    def launch(trigger, keys, partition, partitioned):
        launches.append((list(keys), partition, list(partitioned)))
        return "Launched WAP run"

    monkeypatch.setattr(wap_schedules, "launch_unattended_wap", launch)

    def spec(key: str, cron: str, partitions: PartitionSpec | None) -> AssetSpec:
        return AssetSpec(
            key=key,
            group="orders",
            description=key,
            partitions=partitions,
            run=RunSpec(fn=lambda runtime: [], cron=cron),
        )

    daily = PartitionSpec(kind="daily")
    definitions = adapter.DagsterOrchestratorAdapter().build_definitions(
        assets=[
            spec("seed_regions", "0 2 * * *", None),
            spec("orders", "0 2 * * *", daily),
            spec("fct_orders", "0 2 * * *", daily),
            spec("orders_export", "0 2 * * *", None),
            spec("legacy_daily", "0 3 * * *", daily),
            spec(
                "legacy_daily_2020",
                "0 3 * * *",
                PartitionSpec(kind="daily", start_date=date(2020, 1, 1)),
            ),
            spec("legacy_seed", "0 3 * * *", None),
        ],
        checks=[],
        resources=[],
    )

    by_cron: dict[str, list] = {}
    for schedule in definitions.schedules:
        by_cron.setdefault(schedule.cron_schedule, []).append(schedule)
    assert len(by_cron["0 2 * * *"]) == 1
    assert len(by_cron["0 3 * * *"]) == 3

    tick = datetime(2026, 12, 17, 2, 0, tzinfo=UTC)
    with (
        dg.instance_for_test() as instance,
        dg.build_schedule_context(instance=instance, scheduled_execution_time=tick) as context,
    ):
        by_cron["0 2 * * *"][0].evaluate_tick(context)
    assert launches == [
        (
            ["fct_orders", "orders", "orders_export", "seed_regions"],
            "2026-12-16",
            ["fct_orders", "orders"],
        )
    ]


def test_a_contract_that_fails_before_the_error_is_recorded():
    def run(runtime):
        yield CheckResult(check_name="contract", asset_key="orders", passed=False)
        # Dagster refuses a check the asset does not declare; it must not hide the error.
        yield CheckResult(check_name="undeclared", asset_key="orders", passed=False)
        raise ValueError("3 rows break the contract")

    spec = AssetSpec(
        key="orders",
        group=None,
        description=None,
        run=RunSpec(fn=run),
        checks=[AssetCheckSpec("contract", "orders")],
    )
    definitions = adapter.DagsterOrchestratorAdapter().build_definitions(
        assets=[spec], checks=[], resources=[]
    )
    result = dg.materialize([definitions.resolve_assets_def("orders")], raise_on_error=False)

    assert not result.success
    (evaluation,) = result.get_asset_check_evaluations()
    assert (evaluation.check_name, evaluation.passed) == ("contract", False)
    (failure,) = [event for event in result.all_events if event.is_step_failure]
    assert "3 rows break the contract" in str(failure.step_failure_data)
    assert not result.asset_materializations_for_node("orders")


def test_the_size_of_a_partition_is_noted_and_that_of_a_range_is_not(tmp_path, monkeypatch):
    from datetime import date

    from phlo.load_sizes import sizes

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    (tmp_path / ".phlo").mkdir()
    spec = AssetSpec(
        key="orders",
        group=None,
        description=None,
        partitions=PartitionSpec(kind="daily", start_date=date(2026, 1, 1)),
        run=RunSpec(
            fn=lambda _runtime: [MaterializeResult(status="success", metadata={"rows_out": 7})]
        ),
    )
    job = (
        adapter.DagsterOrchestratorAdapter()
        .build_definitions(assets=[spec], checks=[], resources=[])
        .resolve_implicit_global_asset_job_def()
    )

    one = job.execute_in_process(partition_key="2026-03-02")
    several = job.execute_in_process(
        tags={
            "dagster/asset_partition_range_start": "2026-03-03",
            "dagster/asset_partition_range_end": "2026-03-05",
        }
    )

    assert one.success and several.success
    noted = sizes(tmp_path, "main", "orders", {one.run_id, several.run_id})
    assert {run_id: (load.rows, load.partition) for run_id, load in noted.items()} == {
        one.run_id: (7, "2026-03-02")
    }


def _scheduled(
    key: str, cron: str | None, deps: tuple[str, ...] = (), daily: bool = False
) -> AssetSpec:
    return AssetSpec(
        key=key,
        group="shop",
        description=None,
        deps=list(deps),
        partitions=PartitionSpec(kind="daily") if daily else None,
        run=RunSpec(fn=lambda _runtime: [], cron=cron),
    )


def _three_days_of(
    assets: list[AssetSpec], *, every_half_hour: bool = False
) -> list[tuple[int, int, str]]:
    """The day, hour and asset of each run that Dagster's schedule sensor would start."""
    definitions = adapter.DagsterOrchestratorAdapter().build_definitions(
        assets=assets, checks=[], resources=[]
    )
    cursor, started = None, []
    if every_half_hour:
        start = datetime(2026, 12, 1, 3, 30, tzinfo=UTC)
        moments = [start + timedelta(minutes=30 * step) for step in range(144)]
    else:
        # Evaluate before, on, between, and after the 05:00/06:00 cron windows across 3 days.
        moments = [
            datetime(2026, 12, day, hour, minute, tzinfo=UTC)
            for day in (1, 2, 3)
            for hour, minute in ((4, 30), (5, 0), (5, 30), (6, 0), (6, 30), (12, 0))
        ]
    with dg.DagsterInstance.ephemeral() as instance:
        for moment in moments:
            result = dg.evaluate_automation_conditions(
                definitions, instance, evaluation_time=moment, cursor=cursor
            )
            cursor = result.cursor
            for spec in assets:
                key = dg.AssetKey(spec.key.split("."))
                if not result.get_num_requested(key):
                    continue
                started.append((moment.day, moment.hour, spec.key))
                days = result.get_requested_partitions(key) if spec.partitions else [None]
                for day in days:
                    instance.report_runless_asset_event(dg.AssetMaterialization(key, partition=day))
    return started


@pytest.mark.filterwarnings("ignore::dagster_shared.utils.warnings.BetaWarning")
@pytest.mark.parametrize(
    ("reads", "every_half_hour"),
    [
        pytest.param([_scheduled("load", "0 5 * * *")], True, id="another schedule"),
        pytest.param([_scheduled("load", "0 5 * * 0")], False, id="a weekly schedule"),
        pytest.param([_scheduled("load", None)], False, id="no schedule"),
        pytest.param(
            [_scheduled("load", "0 6 * * *", daily=True)], False, id="days, at the same time"
        ),
    ],
)
def test_a_schedule_runs_whatever_the_asset_reads(
    reads: list[AssetSpec], every_half_hour: bool
) -> None:
    """Dagster's on_cron waited for every table to be loaded since the tick, some of them for ever."""
    model = _scheduled("model", "0 6 * * *", ("load", "outside.table"))
    started = [
        run
        for run in _three_days_of([*reads, model], every_half_hour=every_half_hour)
        if run[2] == "model"
    ]
    assert started == [(day, 6, "model") for day in (1, 2, 3)]


@pytest.mark.filterwarnings("ignore::dagster_shared.utils.warnings.BetaWarning")
def test_a_schedule_waits_for_what_the_same_schedule_loads() -> None:
    load, model = _scheduled("load", "0 6 * * *"), _scheduled("model", "0 6 * * *", ("load",))
    definitions = adapter.DagsterOrchestratorAdapter().build_definitions(
        assets=[load, model], checks=[], resources=[]
    )
    condition = definitions.resolve_assets_def("model").automation_conditions_by_key[
        dg.AssetKey("model")
    ]
    alone = dg.Definitions(
        assets=[
            dg.asset(name="load")(lambda: None),
            dg.asset(name="model", deps=["load"], automation_condition=condition)(lambda: None),
        ]
    )
    cursor = None
    requested = []
    with dg.DagsterInstance.ephemeral() as instance:
        for minute in (0, 50, 70, 90):
            if minute == 90:
                instance.report_runless_asset_event(dg.AssetMaterialization("load"))
            moment = datetime(2026, 12, 1, 5, 0, tzinfo=UTC) + timedelta(minutes=minute)
            result = dg.evaluate_automation_conditions(
                alone, instance, evaluation_time=moment, cursor=cursor
            )
            cursor = result.cursor
            requested.append(result.get_num_requested(dg.AssetKey("model")))
    assert requested == [0, 0, 0, 1]


def test_an_asset_turned_off_after_the_launch_is_not_written(turn_off):
    seen: list[object] = []

    def run(_runtime, selected):
        seen.append(selected)
        return RunGroupResult({key: [MaterializeResult(status="success")] for key in selected})

    group = RunGroupSpec(name="tool", fn=run)
    assets = [
        AssetSpec("alone", None, None, run=RunSpec(fn=lambda _: seen.append("alone") or [])),
        *(
            AssetSpec(key, None, None, run=RunSpec(fn=lambda _: [], group=group))
            for key in ("first", "second")
        ),
    ]
    definitions = adapter.DagsterOrchestratorAdapter().build_definitions(
        assets=assets, checks=[], resources=[]
    )
    job = definitions.resolve_implicit_global_asset_job_def()
    turn_off("alone", "second")
    result = job.execute_in_process(raise_on_error=False)
    assert seen == [frozenset({"first"})]
    built = {e.asset_key.to_user_string() for e in result.get_asset_materialization_events()}
    assert built == {"first"}
    (failure,) = [e for e in result.all_events if e.event_type_value == "STEP_FAILURE"]
    assert "alone is turned off, so nothing runs it" in str(failure.step_failure_data)
