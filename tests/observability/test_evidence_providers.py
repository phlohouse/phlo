"""Stages are recorded under the provider that reported them, and a run is held
only to the contributions of the providers it used (WAP completeness).
"""

from __future__ import annotations

from datetime import UTC, datetime

from phlo.capabilities import ResourceRef
from phlo.hooks.emitters import (
    IngestionEventContext,
    IngestionEventEmitter,
    QualityResultEventContext,
    QualityResultEventEmitter,
)
from phlo.hooks.events import HookCorrelation, IngestionEvent, RunEvidenceObservationEvent
from phlo.run_evidence import SQLiteRunEvidenceStore
from phlo.run_evidence.declared import (
    declared_evidence_providers,
    evidence_providers_tag,
    union_declared_providers,
)
from phlo.run_evidence.hooks import UNDECLARED_EVIDENCE_PROVIDER, CoreRunEvidenceHookProvider
from phlo.run_evidence.models import RunEvent
from phlo.run_evidence.profiles import (
    EvidenceProfileContribution,
    compose_evidence_profile,
    run_contribution_ids,
)
from phlo.run_evidence.reconciliation import (
    RequiredEvidenceProfile,
    RequiredEvidenceRecord,
    RequiredEvidenceStage,
    RunObservation,
    RunReconciler,
)


def _bus(provider: CoreRunEvidenceHookProvider):
    return type("Bus", (), {"emit": lambda self, event: provider._handle_event(event)})()


def _stages(store: SQLiteRunEvidenceStore) -> list[dict]:
    return store.list_stages("project", "run")


def test_declared_evidence_provider_becomes_the_stage_provider() -> None:
    store = SQLiteRunEvidenceStore(":memory:")
    recorder = CoreRunEvidenceHookProvider(store)
    context = IngestionEventContext(
        asset_key="raw",
        table_name="raw",
        group_name="raw",
        project_id="project",
        run_id="run",
        evidence_provider="ingestor",
    )
    IngestionEventEmitter(context, hook_bus=_bus(recorder)).emit_end(status="success")

    (stage,) = _stages(store)
    assert (stage["stage_type"], stage["provider"]) == ("ingest", "ingestor")


def test_undeclared_events_keep_the_hook_provider_and_their_stage_ids() -> None:
    store = SQLiteRunEvidenceStore(":memory:")
    recorder = CoreRunEvidenceHookProvider(store)
    correlation = HookCorrelation(project_id="project", run_id="run")
    event = IngestionEvent(
        event_type="ingestion.end",
        asset_key="raw",
        table_name="raw",
        group_name="raw",
        status="success",
        correlation=correlation,
    )
    recorder._handle_event(event)

    (stage,) = _stages(store)
    assert stage["provider"] == UNDECLARED_EVIDENCE_PROVIDER


def test_two_providers_reporting_one_stage_of_one_asset_stay_separate() -> None:
    store = SQLiteRunEvidenceStore(":memory:")
    recorder = CoreRunEvidenceHookProvider(store)
    for provider in ("tables", "catalogue"):
        recorder._handle_event(
            RunEvidenceObservationEvent(
                event_type="run_evidence.observation",
                observation_type="publish",
                status="success",
                producer=provider,
                evidence_provider=provider,
                correlation=HookCorrelation(project_id="project", run_id="run", asset_key="orders"),
            )
        )

    assert sorted(stage["provider"] for stage in _stages(store)) == ["catalogue", "tables"]


def test_the_same_check_on_two_assets_records_two_results() -> None:
    store = SQLiteRunEvidenceStore(":memory:")
    recorder = CoreRunEvidenceHookProvider(store)
    for asset in ("orders", "customers"):
        QualityResultEventEmitter(
            QualityResultEventContext(
                asset_key=asset,
                project_id="project",
                run_id="run",
                evidence_provider="checker",
            ),
            hook_bus=_bus(recorder),
        ).emit_result(check_name="contract", passed=True)

    assert len(store.list_quality_results("project", "run")) == 2
    assert {stage["provider"] for stage in _stages(store)} == {"checker"}


def test_evidence_provider_does_not_change_the_retry_event_id() -> None:
    events = []
    bus = type("Bus", (), {"emit": lambda self, event: events.append(event)})()
    for provider in (None, "ingestor"):
        IngestionEventEmitter(
            IngestionEventContext(
                asset_key="raw",
                table_name="raw",
                group_name="raw",
                project_id="project",
                run_id="run",
                evidence_provider=provider,
            ),
            hook_bus=bus,
        ).emit_start()
    assert events[0].event_id == events[1].event_id


def test_asset_tags_declare_evidence_providers() -> None:
    from dagster._utils.tags import normalize_tags

    # Orchestrators accept the tags as strict definition tags.
    normalize_tags(evidence_providers_tag("dlt", "pandera"), strict=True)
    tags = {**evidence_providers_tag("ingestor", None, "checker", "ingestor"), "other": "x"}
    assert tags == {
        "phlo/evidence.checker": "declared",
        "phlo/evidence.ingestor": "declared",
        "other": "x",
    }
    assert declared_evidence_providers(tags) == {"checker", "ingestor"}
    assert evidence_providers_tag(None) == {}
    assert union_declared_providers([tags, None, evidence_providers_tag("builder")]) == {
        "builder",
        "checker",
        "ingestor",
    }


def _contribution(contribution_id: str, provider: str, stage: str | None, family: str | None):
    return EvidenceProfileContribution(
        contribution_id=contribution_id,
        provider=provider,
        profile_id="wap",
        profile_version="1",
        stages=(RequiredEvidenceStage(stage_type=stage, provider=provider),) if stage else (),
        required_records=(RequiredEvidenceRecord(family=family, minimum=1),) if family else (),
    )


CONTRIBUTIONS = [
    _contribution("ingestor.ingest", "ingestor", "ingest", "resource"),
    _contribution("builder.transform", "builder", "transform", "artifact"),
    _contribution("checker.check", "checker", "check", "quality_result"),
    _contribution("catalogue.publish", "catalogue", "publish", "catalog_change"),
    _contribution("runner.terminal", "runner", None, "resource"),
    _contribution("other.terminal", "other", None, "resource"),
]


def test_a_run_is_held_to_the_providers_it_used() -> None:
    ids = run_contribution_ids(
        "wap",
        "1",
        CONTRIBUTIONS,
        required_providers=("runner", "catalogue"),
        used_providers={"ingestor", "checker", "not-installed"},
    )
    assert ids == ("catalogue.publish", "checker.check", "ingestor.ingest", "runner.terminal")
    composed = compose_evidence_profile("wap", "1", ids, CONTRIBUTIONS)
    assert composed.available
    assert {stage.stage_type for stage in composed.profile.stages} == {"ingest", "check", "publish"}
    assert "artifact" not in {record.family for record in composed.profile.required_records}


def test_a_required_provider_without_a_contribution_is_unavailable() -> None:
    ids = run_contribution_ids(
        "wap", "1", CONTRIBUTIONS, required_providers=("airflowish",), used_providers=set()
    )
    assert ids == ("airflowish.wap",)
    assert compose_evidence_profile("wap", "1", ids, CONTRIBUTIONS).available is False


def test_unknown_run_providers_fail_closed_to_every_contribution() -> None:
    ids = run_contribution_ids(
        "wap", "1", CONTRIBUTIONS, required_providers=("runner",), used_providers=None
    )
    assert set(ids) == {c.contribution_id for c in CONTRIBUTIONS}


def test_unused_installed_contributions_add_no_requirement() -> None:
    composed = compose_evidence_profile("wap", "1", ("runner.terminal",), CONTRIBUTIONS)
    assert composed.available
    assert composed.profile.stages == ()
    assert set(composed.discovered_contribution_ids) == {c.contribution_id for c in CONTRIBUTIONS}


class _Source:
    name = "runner"

    def observe_run(self, project_id: str, run_id: str) -> RunObservation:
        now = datetime.now(UTC)
        ref = ResourceRef(resource_type="run", resource_id=run_id, tenant=project_id)
        return RunObservation(
            project_id=project_id,
            run_id=run_id,
            attempt=1,
            provider="runner",
            provider_run_id=run_id,
            status="success",
            started_at=now,
            finished_at=now,
            source="runner",
            events=(
                RunEvent(
                    project_id=project_id,
                    run_id=run_id,
                    event_id="terminal",
                    event_type="run.terminal",
                    producer="runner",
                    payload={"status": "success"},
                    observed_at=now,
                    attempt=1,
                    resource_ref=ref,
                ),
            ),
        )


def test_missing_provider_stage_is_named_and_a_provided_one_satisfies() -> None:
    store = SQLiteRunEvidenceStore(":memory:")
    recorder = CoreRunEvidenceHookProvider(store)
    profile = RequiredEvidenceProfile(
        profile_id="wap",
        version="1",
        stages=(RequiredEvidenceStage(stage_type="ingest", provider="ingestor"),),
    )
    # Undeclared evidence never stands in for a provider's.
    recorder._handle_event(
        IngestionEvent(
            event_type="ingestion.end",
            asset_key="raw",
            table_name="raw",
            group_name="raw",
            status="success",
            correlation=HookCorrelation(project_id="project", run_id="run"),
        )
    )
    decision = RunReconciler(store, _Source()).reconcile("project", "run", profile)
    assert "stage:ingest/ingestor" in decision.missing_evidence

    IngestionEventEmitter(
        IngestionEventContext(
            asset_key="raw",
            table_name="raw",
            group_name="raw",
            project_id="project",
            run_id="run",
            evidence_provider="ingestor",
        ),
        hook_bus=_bus(recorder),
    ).emit_end(status="success")
    decision = RunReconciler(store, _Source()).reconcile("project", "run", profile)
    assert decision.missing_evidence == ()
    assert decision.evidence_completeness.value == "complete"


def test_a_retried_step_records_its_outcome_next_to_the_failed_try() -> None:
    from phlo.hooks.step_try import step_try_scope

    store = SQLiteRunEvidenceStore(":memory:")
    recorder = CoreRunEvidenceHookProvider(store)
    context = IngestionEventContext(
        asset_key="raw",
        table_name="raw",
        group_name="raw",
        project_id="project",
        run_id="run",
        evidence_provider="ingestor",
    )
    emitter = IngestionEventEmitter(context, hook_bus=_bus(recorder))
    # A WAP run keeps logical attempt 1 while the orchestrator retries a step.
    emitter.emit_start()
    emitter.emit_end(status="failed", error="source timed out")
    with step_try_scope(1):
        emitter.emit_start()
        emitter.emit_end(status="success")

    assert sorted(stage["status"] for stage in _stages(store)) == ["failed", "success"]


def test_a_first_try_keeps_its_identity() -> None:
    from phlo.hooks.step_try import step_try_scope

    events = []
    bus = type("Bus", (), {"emit": lambda self, event: events.append(event)})()
    context = IngestionEventContext(
        asset_key="raw", table_name="raw", group_name="raw", project_id="project", run_id="run"
    )
    IngestionEventEmitter(context, hook_bus=bus).emit_start()
    with step_try_scope(0):
        IngestionEventEmitter(context, hook_bus=bus).emit_start()
    with step_try_scope(2):
        IngestionEventEmitter(context, hook_bus=bus).emit_start()
    assert events[0].event_id == events[1].event_id != events[2].event_id
