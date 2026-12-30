"""Behavioral contracts for WAP promotion, launch, context, serial queue, evidence and approvals.

Drives real phlo WAP lifecycle code against small in-memory fakes for catalogues
and run stores, checking commit metadata, quality evidence, retention cutoffs,
phase monotonicity, approval boundaries, serial queue deadlines and CLI outputs.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import threading
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest
from click.testing import CliRunner

from phlo.capabilities.interfaces import CommitMetadata, SnapshotPromotionCatalog
from phlo.cli.commands import approved as approved_cmd
from phlo.cli.commands import wap as wap_cmd
from phlo.exceptions import PhloConfigError
from phlo.governance.surface import _TableBuilder
from phlo.orchestrators.wap import context as wap_context
from phlo.orchestrators.wap import launch as wap_launch
from phlo.orchestrators.wap import promotion as wap_promotion
from phlo.orchestrators.wap import serial as wap_serial
from phlo.orchestrators.wap import wait as wap_wait
from phlo.run_evidence.hooks import UNDECLARED_EVIDENCE_PROVIDER
from phlo.wap_approval import (
    _REASON_LIMIT,
    ApprovalError,
    WapApprovals,
    unpublished_runs,
)
from phlo.wap_evidence import WapEvidence

if TYPE_CHECKING:
    from pathlib import Path


def _make_run(
    run_id: str = "phys-1",
    logical_id: str = "run-1",
    *,
    status: str = "success",
    job_name: str | None = "daily_job",
    asset_selection: list[str] | None = None,
    extra_tags: dict[str, str] | None = None,
) -> SimpleNamespace:
    tags = {
        "phlo/run_id": logical_id,
        "phlo/wap_branch": f"pipeline-run-{logical_id}",
        "phlo/ref": f"pipeline-run-{logical_id}",
        "phlo/project_id": "shop",
        "phlo/attempt": "1",
        **(extra_tags or {}),
    }
    return SimpleNamespace(
        run_id=run_id,
        status=status,
        tags=tags,
        job_name=job_name,
        asset_selection=asset_selection,
    )


def test_publication_commit_meta_collects_authors_properties_and_truncates_selection(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    wap_launch.write_wap_report(
        "meta-run",
        status="promotion_pending",
        approval={"state": "approved", "decided_by": "approver@example.com"},
    )
    long_assets = [f"marts/table_{i:03d}_very_long_name" for i in range(60)]
    run = _make_run(
        "dagster-99",
        "meta-run",
        job_name="orders_job",
        asset_selection=long_assets,
        extra_tags={
            "phlo/actor": "alice",
            "phlo/initiating_principal": "alice",
            "phlo/launched_by": "cli-user",
            "phlo/schedule_name": "nightly",
            "phlo/sensor_name": "watcher",
            "phlo/executing_principal": "worker",
            "phlo/code_version": "v1.2.3",
            "dagster/partition": "2026-12-01",
            "phlo/trigger": "schedule",
        },
    )
    meta = wap_promotion._publication_commit_meta(run, "meta-run")
    assert isinstance(meta, CommitMetadata)
    assert meta.authors == (
        "alice",
        "cli-user",
        "schedule:nightly",
        "sensor:watcher",
        "worker",
    )
    assert meta.properties["phlo.run_id"] == "meta-run"
    assert meta.properties["phlo.dagster_run_id"] == "dagster-99"
    assert meta.properties["phlo.job"] == "orders_job"
    assert meta.properties["phlo.code_version"] == "v1.2.3"
    assert meta.properties["phlo.project_id"] == "shop"
    assert meta.properties["phlo.partition"] == "2026-12-01"
    assert meta.properties["phlo.trigger"] == "schedule"
    assert meta.properties["phlo.approved_by"] == "approver@example.com"
    assert len(meta.properties["phlo.asset_selection"]) == 1000
    assert meta.properties["phlo.asset_selection"].endswith("...")

    bare = _make_run("dagster-100", "bare-run", job_name=None, asset_selection=None)
    bare_meta = wap_promotion._publication_commit_meta(bare, "bare-run")
    assert bare_meta.authors == ("unattributed",)
    assert "phlo.job" not in bare_meta.properties
    assert "phlo.asset_selection" not in bare_meta.properties
    assert "phlo.approved_by" not in bare_meta.properties


def test_persist_aggregate_quality_decision_reuses_matching_stored_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    checks = [{"event_id": "e1", "passed": True, "severity": "error"}]
    other_checks = [{"event_id": "e2", "passed": True, "severity": "error"}]

    class FakeStore:
        def __init__(self, rows: list[dict[str, Any]]) -> None:
            self._rows = rows

        def __enter__(self) -> FakeStore:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def list_quality_results(self, project_id: str, run_id: str, attempt: int) -> list[dict]:
            return list(self._rows)

    class SilentBus:
        def emit(self, event: Any) -> None:
            return None

    monkeypatch.setattr(wap_promotion, "get_hook_bus", lambda: SilentBus())
    rows = [
        {
            "check_id": "other",
            "passed": True,
            "metadata": {"checks": checks},
            "quality_result_id": "wrong-id",
        },
        {
            "check_id": "wap.aggregate",
            "passed": False,
            "metadata": {"checks": checks},
            "quality_result_id": "wrong-passed",
        },
        {
            "check_id": "wap.aggregate",
            "passed": True,
            "metadata": {"checks": other_checks},
            "quality_result_id": "wrong-checks",
        },
        {
            "check_id": "wap.aggregate",
            "passed": True,
            "metadata": {"checks": checks},
            "quality_result_id": "exact-match",
        },
    ]
    monkeypatch.setattr(wap_promotion, "default_run_evidence_store", lambda: FakeStore(rows))
    found = wap_promotion._persist_aggregate_quality_decision(
        project_id="shop",
        run_id="r1",
        attempt=1,
        checks=checks,
    )
    assert found == "exact-match"

    # Nothing matches if any of check_id, passed, or checks differs.
    monkeypatch.setattr(wap_promotion, "default_run_evidence_store", lambda: FakeStore(rows[:3]))
    assert (
        wap_promotion._persist_aggregate_quality_decision(
            project_id="shop",
            run_id="r1",
            attempt=1,
            checks=checks,
        )
        is None
    )


def test_quality_evidence_reports_observed_vs_unavailable_fields(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    checks = [
        {"event_id": "e1", "passed": True, "severity": "error"},
        {"event_id": "e2", "passed": False, "severity": "warn"},
    ]

    class Store:
        def __init__(self, records: list[dict[str, Any]] | None) -> None:
            self._records = records

        def check_records(self, run_id: str) -> list[dict[str, Any]] | None:
            return self._records

    monkeypatch.setattr(
        wap_promotion,
        "_persist_aggregate_quality_decision",
        lambda **kwargs: "wap-quality-abc",
    )
    qid, meta = wap_promotion._quality_evidence(
        "phys-q1",
        Store(checks),
        project_id="shop",
        attempt=1,
        evidence_run_id="run-q1",
    )
    assert qid == "wap-quality-abc"
    evidence = meta["quality_evidence"]
    assert evidence["status"] == "observed"
    assert evidence["identifier_source"] == "durable_aggregate_quality_result"
    assert evidence["decision_scope"] == "aggregate"
    assert evidence["decision"] == "passed_with_warnings"
    assert evidence["warned_check_ids"] == ["e2"]
    assert evidence["failed_check_ids"] == []

    # When checks cannot be read, status and scope are unavailable.
    qid_unavail, meta_unavail = wap_promotion._quality_evidence(
        "phys-q1",
        Store(None),
        project_id="shop",
        attempt=1,
        evidence_run_id="run-q1",
    )
    assert qid_unavail is None
    unavail = meta_unavail["quality_evidence"]
    assert unavail["status"] == "unavailable"
    assert unavail["identifier_source"] is None
    assert unavail["decision_scope"] == "unavailable"

    # When attempt is missing, identifier_source is None even if checks exist.
    qid_no_att, meta_no_att = wap_promotion._quality_evidence(
        "phys-q2",
        Store(checks),
        project_id="shop",
        attempt=None,
        evidence_run_id="run-q2",
    )
    assert qid_no_att is None
    assert meta_no_att["quality_evidence"]["identifier_source"] is None
    assert meta_no_att["quality_evidence"]["decision_scope"] == "aggregate"


def test_reconcile_promoted_wap_run_rejects_missing_ids_and_filters_stage_providers(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))

    class Store:
        orchestrator = "dagster"

        def evidence_source(self, *, project_id: str) -> Any:
            return SimpleNamespace(name="dagster")

    assert (
        wap_promotion._reconcile_promoted_wap_run(SimpleNamespace(run_id="", tags={}), Store())
        is False
    )
    assert (
        wap_promotion._reconcile_promoted_wap_run(
            SimpleNamespace(run_id="phys-1", tags={"phlo/run_id": "r1"}), Store()
        )
        is False
    )

    seen_used: list[set[str] | None] = []

    class FakeEvidenceStore:
        def __enter__(self) -> FakeEvidenceStore:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def list_stages(self, project_id: str, logical_run_id: str) -> list[dict[str, Any]]:
            return [
                {"provider": UNDECLARED_EVIDENCE_PROVIDER},
                {"provider": "dagster"},
                {"provider": ""},
                {"provider": "dbt"},
            ]

    class FakeReconciler:
        def __init__(self, store: Any, source: Any) -> None:
            pass

        def reconcile(self, project_id: str, dagster_run_id: str, profile: Any) -> SimpleNamespace:
            return SimpleNamespace(evidence_completeness="complete", missing_evidence=())

    monkeypatch.setattr(wap_promotion, "default_run_evidence_store", lambda: FakeEvidenceStore())
    monkeypatch.setattr(wap_promotion, "discover_evidence_contributions", lambda: ())
    monkeypatch.setattr(
        wap_promotion,
        "compose_evidence_profile",
        lambda *a, **kw: SimpleNamespace(available=True, profile=object()),
    )
    monkeypatch.setattr(wap_promotion, "RunReconciler", FakeReconciler)

    def capture_contributions(orchestrator, *, catalog_provider, used_providers, contributions):
        seen_used.append(set(used_providers) if used_providers is not None else None)
        return ()

    monkeypatch.setattr(wap_promotion, "wap_run_contributions", capture_contributions)
    token = wap_promotion._EVIDENCE_CONTEXT.set(
        wap_promotion.EvidenceContext(asset_tags={"a": {}}, catalog_provider="nessie")
    )
    try:
        run = _make_run("phys-1", "run-1", asset_selection=["a"])
        assert wap_promotion._reconcile_promoted_wap_run(run, Store()) is True
    finally:
        wap_promotion._EVIDENCE_CONTEXT.reset(token)
    assert seen_used == [{"dbt"}]


def test_snapshot_candidate_cleanup_honors_retention_cutoff_and_bounds(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    now = datetime.now(UTC)

    class FakeSnapshotCatalog(SnapshotPromotionCatalog):
        def __init__(self) -> None:
            self.aborted: list[str] = []
            self.fail_on: set[str] = set()

        def release_revision(self) -> int:
            return 1

        def list_candidates(self, *, namespace: str) -> list[Any]:
            return []

        def promote_candidates(self, **kwargs: Any) -> bool:
            return True

        def abort_candidates(self, *, namespace: str) -> bool:
            self.aborted.append(namespace)
            return namespace not in self.fail_on

    catalog = FakeSnapshotCatalog()
    monkeypatch.setattr(wap_promotion, "_wap_disabled_skip", lambda strategy=None: None)
    monkeypatch.setattr(wap_promotion, "_load_snapshot_promotion_catalog", lambda: catalog)
    monkeypatch.setattr(wap_promotion, "_check_wap_run_context", lambda *a, **kw: True)
    monkeypatch.setattr(wap_promotion, "_emit_wap_observation", lambda **kw: None)

    reports = [
        # Fresh (1 hour old): must NOT be aborted.
        {
            "run_id": "fresh-run",
            "branch": "pipeline-run-fresh-run",
            "strategy": "snapshot",
            "updated_at": (now - timedelta(hours=1)).isoformat(),
        },
        # Expired (25 hours old): must be aborted.
        {
            "run_id": "old-run",
            "branch": "pipeline-run-old-run",
            "strategy": "snapshot",
            "updated_at": (now - timedelta(hours=25)).isoformat(),
        },
        # Expired but abort fails: marks cleanup_incomplete.
        {
            "run_id": "fail-run",
            "branch": "pipeline-run-fail-run",
            "strategy": "snapshot",
            "updated_at": (now - timedelta(hours=26)).isoformat(),
        },
    ]
    catalog.fail_on.add("pipeline-run-fail-run")
    monkeypatch.setattr(wap_promotion, "_iter_snapshot_strategy_reports", lambda: list(reports))

    class Store:
        def runs_with_logical_id(self, logical_run_id: str) -> list[Any]:
            return [_make_run(f"phys-{logical_run_id}", logical_run_id, status="failure")]

    assert wap_promotion.cleanup_wap_candidates(Store()) is None
    assert catalog.aborted == ["pipeline-run-old-run", "pipeline-run-fail-run"]
    assert WapEvidence(tmp_path).read_report("fresh-run") is None
    old_report = WapEvidence(tmp_path).read_report("old-run")
    assert old_report is not None
    assert old_report["status"] == "cleanup_complete"
    assert old_report["cleanup_complete"] is True
    fail_report = WapEvidence(tmp_path).read_report("fail-run")
    assert fail_report is not None
    assert fail_report["status"] == "cleanup_incomplete"
    assert fail_report["failure_reason"] == "candidate_cleanup_incomplete"


def test_held_for_and_approval_hold_only_rewrites_when_state_changes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    assert wap_promotion._held_for(None, "approval_required") is False
    assert (
        wap_promotion._held_for(
            {"status": "promotion_blocked", "failure_reason": "approval_required"},
            "approval_required",
        )
        is True
    )
    assert (
        wap_promotion._held_for(
            {"status": "promotion_blocked", "failure_reason": "other"},
            "approval_required",
        )
        is False
    )

    writes: list[dict[str, Any]] = []
    monkeypatch.setattr(
        wap_promotion,
        "write_wap_report",
        lambda lid, **kw: writes.append(kw) or True,
    )
    monkeypatch.setattr(wap_promotion, "_candidate_identity", lambda *a: "sha-cand-1")
    policy = SimpleNamespace(required_by=lambda run: ["orders"])
    run = _make_run("phys-a", "run-a")

    # First pass with prior_report=None writes the hold.
    ok, _ = wap_promotion._approval_gate(
        run=run,
        logical_run_id="run-a",
        branch_name="pipeline-run-run-a",
        strategy="branch",
        catalog=object(),
        policy=policy,
        prior_report=None,
        quality_decision_id=None,
        quality_metadata={},
    )
    assert ok is False
    assert len(writes) == 1
    approval_payload = writes[0]["approval"]

    # Second pass with identical prior_report does not rewrite.
    prior_same = {
        "status": "promotion_blocked",
        "failure_reason": "approval_required",
        "approval": approval_payload,
    }
    ok2, _ = wap_promotion._approval_gate(
        run=run,
        logical_run_id="run-a",
        branch_name="pipeline-run-run-a",
        strategy="branch",
        catalog=object(),
        policy=policy,
        prior_report=prior_same,
        quality_decision_id=None,
        quality_metadata={},
    )
    assert ok2 is False
    assert len(writes) == 1

    # Prior report with matching approval dict but NOT held for approval_required MUST rewrite.
    prior_not_held = {
        "status": "promotion_pending",
        "failure_reason": None,
        "approval": approval_payload,
    }
    ok3, _ = wap_promotion._approval_gate(
        run=run,
        logical_run_id="run-a",
        branch_name="pipeline-run-run-a",
        strategy="branch",
        catalog=object(),
        policy=policy,
        prior_report=prior_not_held,
        quality_decision_id=None,
        quality_metadata={},
    )
    assert ok3 is False
    assert len(writes) == 2


def test_abandoned_cleanup_rejects_missing_branch_or_wrong_strategy() -> None:
    assert (
        wap_promotion._clean_abandoned_launch(
            "r1", {"branch": ""}, strategy="branch", catalog=object(), query_catalog_manager=None
        )
        is False
    )
    assert (
        wap_promotion._clean_abandoned_launch(
            "r1", {"branch": None}, strategy="branch", catalog=object(), query_catalog_manager=None
        )
        is False
    )
    assert (
        wap_promotion._clean_abandoned_launch(
            "r1",
            {"branch": "pipeline-run-r1", "strategy": "snapshot"},
            strategy="branch",
            catalog=object(),
            query_catalog_manager=None,
        )
        is False
    )


def test_launch_report_phase_monotonicity_snapshot_dir_and_capability_guards(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))

    # First and second writes both succeed (exercises snapshot_path.parent.mkdir(exist_ok=True)).
    assert (
        wap_launch.write_wap_report("mono-1", status="promotion_pending", merge_state="merged")
        is True
    )
    assert (
        wap_launch.write_wap_report("mono-1", status="promotion_pending", source_deleted=True)
        is True
    )

    # Regressing merge_state from merged back to merge_started must be refused.
    assert (
        wap_launch.write_wap_report(
            "mono-1", status="promotion_pending", merge_state="merge_started"
        )
        is False
    )
    # Invalid merge_state value is refused by _advance_report_phase.
    assert (
        wap_launch.write_wap_report("mono-1", status="promotion_pending", merge_state="bogus")
        is False
    )

    # Corrupt existing report (read_report_snapshot returns None under strict=False, or mocked None).
    monkeypatch.setattr(WapEvidence, "read_report_snapshot", lambda self, lid, strict=False: None)
    assert wap_launch.write_wap_report("mono-1", status="promoted") is False
    monkeypatch.undo()

    # Context / launch refuse missing catalog resolution.
    monkeypatch.setattr(
        wap_context,
        "select_wap_target",
        lambda env: ("dev", SimpleNamespace(nessie_ref="main")),
    )
    monkeypatch.setattr(wap_context, "resolve_capability", lambda name: None)
    with pytest.raises(ValueError, match="WAP catalogue provider is unavailable"):
        wap_context.resolve_wap_context(environment="dev")

    monkeypatch.setattr(wap_launch, "resolve_capability", lambda name: None)
    monkeypatch.setattr(
        "phlo.infrastructure.config.load_wap_config",
        lambda: SimpleNamespace(require_candidate_bound_checks=True),
    )
    monkeypatch.setattr(wap_launch, "verify_wap_execution", lambda r: {})
    run = _make_run("phys-1", "run-1")
    with (
        pytest.raises(ValueError, match="WAP audit catalogue unavailable"),
        wap_launch.bind_wap_audit(run),
    ):
        pass

    # run_location returns None for empty or non-string location_name.
    for loc in ("", None, 123):
        fake = SimpleNamespace(
            remote_job_origin=SimpleNamespace(
                repository_origin=SimpleNamespace(
                    code_location_origin=SimpleNamespace(location_name=loc)
                )
            )
        )
        assert wap_context.run_location(fake) is None


def test_validate_wap_execution_binding_rejects_capability_overrides(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setattr(
        WapEvidence,
        "read_execution_seal",
        lambda self, lid, checksum, tags, *, project_id: {"context": {"environment": "dev"}},
    )
    run = _make_run(
        "phys-1",
        "run-1",
        extra_tags={"phlo/wap_binding": "a" * 64},
    )
    with pytest.raises(PhloConfigError, match="WAP execution capability routing is invalid"):
        wap_launch.verify_wap_execution(
            run,
            capability_overrides={"catalog": "rogue"},
        )


def test_serial_parse_time_wait_deadline_and_daemon_heartbeat(tmp_path: Path) -> None:
    assert wap_serial._parse_time("") is None
    assert wap_serial._parse_time(None) is None
    assert wap_serial._parse_time(123) is None
    assert wap_serial._parse_time("not-a-date") is None
    parsed = wap_serial._parse_time("2026-12-01T00:00:00+00:00")
    assert parsed == datetime(2026, 12, 1, tzinfo=UTC)

    queue = wap_serial.WapLaunchQueue(tmp_path)
    queue.enqueue("first", assets=("orders",))
    queue.enqueue("second", assets=("orders",))

    # Exact deadline boundary: clock() == deadline raises WaitInLineTimeout immediately.
    times = iter([100.0, 110.0])
    with (
        pytest.raises(wap_serial.WaitInLineTimeout),
        wap_serial.waiting_in_line(
            "second",
            ("orders",),
            timeout_seconds=10.0,
            queue=queue,
            clock=lambda: next(times),
            sleep=lambda _s: None,
        ),
    ):
        pass

    # holding_place spawns a daemon thread so interpreter exit is never blocked.
    before = {t.ident for t in threading.enumerate()}
    with wap_serial.holding_place(queue, "first"):
        spawned = [
            t for t in threading.enumerate() if t.ident not in before and t.name == "phlo-wap-place"
        ]
        assert len(spawned) == 1
        assert spawned[0].daemon is True


def test_wait_for_wap_report_backoff_caps_at_thirty_seconds(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    sleeps: list[float] = []
    attempts = 0

    def fake_read_report(self, logical_id: str) -> dict[str, Any] | None:
        nonlocal attempts
        attempts += 1
        if attempts < wap_wait._MAX_POLL_FAILURES:
            raise OSError("temporary")
        return {"status": "promoted", "dagster_run_id": "r1"}

    monkeypatch.setattr(WapEvidence, "read_report", fake_read_report)
    outcome = wap_wait.wait_for_wap_outcome(
        logical_run_id="run-1",
        run_id="r1",
        poll_seconds=10.0,
        timeout_seconds=300.0,
        project_root=tmp_path,
        sleep=sleeps.append,
    )
    assert outcome.published is True
    assert sleeps[0] == 20.0
    assert all(s == 30 for s in sleeps[1:])


def test_approval_reason_limit_and_unpublished_runs_waiting_since(tmp_path: Path) -> None:
    approvals = WapApprovals(tmp_path)
    exact = "x" * _REASON_LIMIT
    recorded = approvals.record(
        "run-limit",
        candidate="cand-1",
        decision="rejected",
        actor="alice",
        reason=exact,
    )
    assert recorded.reason == exact

    with pytest.raises(ApprovalError, match=f"longer than {_REASON_LIMIT}"):
        approvals.record(
            "run-limit-2",
            candidate="cand-1",
            decision="rejected",
            actor="alice",
            reason="x" * (_REASON_LIMIT + 1),
        )

    # unpublished_runs uses approval.requested_at when present, else report.updated_at.
    reports_dir = tmp_path / ".phlo" / "wap-reports"
    reports_dir.mkdir(parents=True)
    (reports_dir / "run-a.json").write_text(
        json.dumps(
            {
                "status": "promotion_blocked",
                "failure_reason": "approval_required",
                "updated_at": "2026-12-01T10:00:00+00:00",
                "approval": {
                    "state": "awaiting",
                    "candidate": "c-a",
                    "requested_at": "2026-12-01T12:00:00+00:00",
                },
            }
        )
    )
    (reports_dir / "run-b.json").write_text(
        json.dumps(
            {
                "status": "promotion_blocked",
                "failure_reason": "approval_required",
                "updated_at": "2026-12-01T11:00:00+00:00",
                "approval": {"state": "awaiting", "candidate": "c-b"},
            }
        )
    )
    items = unpublished_runs(tmp_path)
    assert [(i["run_id"], i["waiting_since"]) for i in items] == [
        ("run-a", "2026-12-01T12:00:00+00:00"),
        ("run-b", "2026-12-01T11:00:00+00:00"),
    ]


def test_wap_evidence_pending_ids_and_v2_binding_validation(tmp_path: Path) -> None:
    evidence = WapEvidence(tmp_path)
    evidence.directory.mkdir(parents=True)
    (evidence.directory / "corrupt.json").write_text("{not json")
    for status in ("failed", "cancelled", "launch_rejected", "cleanup_complete"):
        (evidence.directory / f"term-{status}.json").write_text(
            json.dumps({"status": status, "dagster_run_id": f"d-{status}"})
        )
    (evidence.directory / "done.json").write_text(
        json.dumps({"status": "promoted", "delivery_complete": True, "dagster_run_id": "d-done"})
    )
    (evidence.directory / "pending.json").write_text(
        json.dumps({"status": "promotion_pending", "dagster_run_id": "d-pending"})
    )
    assert evidence.pending_publication_run_ids() == ["d-pending"]

    # v2 binding must have context and matching target_branch == context.target_ref.
    logical = "bind-v2"
    tags = {
        "phlo/run_id": logical,
        "phlo/wap_branch": f"pipeline-run-{logical}",
        "phlo/ref": f"pipeline-run-{logical}",
        "phlo/project_id": "shop",
        "phlo/attempt": "1",
    }
    bad_payloads = [
        # Missing context on v2
        {
            "schema_version": "phlo.wap_launch_manifest.v2",
            "logical_run_id": logical,
            "dagster_run_id": "d1",
            "branch": f"pipeline-run-{logical}",
            "tags": tags,
            "source_hash": "abc",
            "target_branch": "main",
            "target_hash_before": "def",
        },
        # Mismatched target_branch vs context.target_ref
        {
            "schema_version": "phlo.wap_launch_manifest.v2",
            "logical_run_id": logical,
            "dagster_run_id": "d1",
            "branch": f"pipeline-run-{logical}",
            "tags": tags,
            "source_hash": "abc",
            "target_branch": "other",
            "target_hash_before": "def",
            "context": {
                "environment": "prod",
                "target_ref": "main",
                "location": "loc",
                "backend_id": "a" * 64,
                "strategy": "branch",
            },
        },
    ]
    for payload in bad_payloads:
        raw = json.dumps(payload).encode()
        checksum = hashlib.sha256(raw).hexdigest()
        path = evidence.binding_path(logical, checksum)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        assert evidence.read_binding(logical, checksum) is None


def test_governance_surface_freshness_hours_does_not_overwrite_existing_sla() -> None:
    record = _TableBuilder(table="orders")
    record.apply_publish({"sla": {"freshness_hours": 6, "owner": "data"}, "freshness_hours": 24})
    assert record.sla == {"freshness_hours": 6, "owner": "data"}

    bare = _TableBuilder(table="events")
    bare.apply_publish({"freshness_hours": 12})
    assert bare.sla == {"freshness_hours": 12}


def test_cli_wap_discard_json_error_and_approved_start_new_session(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    result = CliRunner().invoke(
        wap_cmd.wap_group,
        ["discard", "missing-run", "--reason", "not needed", "--json"],
    )
    assert result.exit_code == 1
    payload = json.loads(result.output)
    assert payload["status"] == "error"
    assert payload["errors"]

    # phlo approved run launches child in its own session so timeouts kill cleanly.
    seen_popen: dict[str, Any] = {}
    killed: list[tuple[int, int]] = []

    class FakeProc:
        pid = 12345

        def wait(self, timeout: float | None = None) -> int:
            return 0

    def fake_popen(argv: list[str], **kwargs: Any) -> FakeProc:
        seen_popen.update(kwargs)
        return FakeProc()

    monkeypatch.setattr(approved_cmd, "_root", lambda: tmp_path)
    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    monkeypatch.setattr("os.killpg", lambda pgid, sig: killed.append((pgid, int(sig))))
    res = CliRunner().invoke(approved_cmd.approved_group, ["run"], input="echo ok\n")
    assert res.exit_code == 0
    assert seen_popen.get("start_new_session") is True
    assert killed and killed[0][0] == 12345


def test_finalize_snapshot_promotion_marks_evidence_unknown_when_reconciliation_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    wap_launch.write_wap_report(
        "snap-fin-1",
        status="promotion_pending",
        merge_state="merged",
        branch="pipeline-run-snap-fin-1",
    )
    marked: list[str] = []

    class Store:
        def mark_promoted(self, run_id: str) -> None:
            marked.append(run_id)

        def check_records(self, run_id: str) -> list[dict[str, Any]]:
            return []

    monkeypatch.setattr(wap_promotion, "_emit_wap_observation", lambda **kw: None)
    monkeypatch.setattr(wap_promotion, "_reconcile_promoted_wap_run", lambda *a, **kw: False)
    monkeypatch.setattr(wap_promotion, "_release_exports", lambda lid: None)
    monkeypatch.setattr(wap_promotion, "_publish_row_counts", lambda b, t: None)
    monkeypatch.setattr(wap_promotion, "_quality_evidence", lambda *a, **kw: ("q-1", {}))
    monkeypatch.setattr(wap_promotion, "_publication_target", lambda r: "main")

    run = _make_run("phys-snap-1", "snap-fin-1")
    ok = wap_promotion._finalize_wap_promotion(
        run,
        Store(),
        logical_run_id="snap-fin-1",
        branch_name="pipeline-run-snap-fin-1",
        source_hash="src-1",
        target_hash_before="rev-0",
        target_hash_after="rev-1",
        source_deleted=True,
        target_catalog_ref="main",
    )
    assert ok is True
    assert marked == ["phys-snap-1"]
    report = WapEvidence(tmp_path).read_report("snap-fin-1")
    assert report is not None
    assert report["evidence_completeness"] == "unknown"
    assert report["delivery_complete"] is True


def test_promotion_published_source_blocking_checks_and_approval_evidence(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))

    # _published_source handles None commit_hash, missing method, and resolved hash.
    assert wap_promotion._published_source(SimpleNamespace(), "main", None) is None
    assert wap_promotion._published_source(SimpleNamespace(), "main", "h1") == "h1"
    cat = SimpleNamespace(published_source_hash=lambda ref, h: "src-orig")
    assert wap_promotion._published_source(cat, "main", "merge-commit") == "src-orig"

    # _all_checks_passed fails closed when check_records returns None.
    assert (
        wap_promotion._all_checks_passed(SimpleNamespace(check_records=lambda rid: None), "r1")
        is False
    )
    assert (
        wap_promotion._all_checks_passed(SimpleNamespace(check_records=lambda rid: []), "r1")
        is True
    )

    # _persist_aggregate_quality_decision emits rejected event on blocking error failure.
    emitted: list[Any] = []

    class CaptureBus:
        def emit(self, event: Any) -> None:
            emitted.append(event)

    monkeypatch.setattr(wap_promotion, "get_hook_bus", lambda: CaptureBus())
    checks = [{"event_id": "e-fail", "passed": False, "severity": "error"}]
    wap_promotion._persist_aggregate_quality_decision(
        project_id="shop", run_id="r-fail", attempt=1, checks=checks
    )
    assert len(emitted) == 1
    assert emitted[0].passed is False
    assert emitted[0].severity == "error"
    assert emitted[0].metadata["decision"] == "rejected"
    assert emitted[0].metadata["failed_check_ids"] == ["e-fail"]

    # _approval_evidence returns dict when report has approval dict, else {}.
    assert wap_promotion._approval_evidence("no-report") == {}
    wap_launch.write_wap_report(
        "with-approval",
        status="promotion_pending",
        approval={"state": "approved", "decided_by": "bob"},
    )
    assert wap_promotion._approval_evidence("with-approval") == {
        "approval": {"state": "approved", "decided_by": "bob"}
    }

    # _finalize_wap_promotion returns False and does not mark promoted if report write fails.
    marked: list[str] = []
    monkeypatch.setattr(wap_promotion, "write_wap_report", lambda *a, **kw: False)
    monkeypatch.setattr(wap_promotion, "_publication_target", lambda r: "main")
    ok = wap_promotion._finalize_wap_promotion(
        _make_run("p-fail", "r-fail-write"),
        SimpleNamespace(mark_promoted=marked.append),
        logical_run_id="r-fail-write",
        branch_name="pipeline-run-r-fail-write",
        source_hash="s1",
        target_hash_before="t0",
        target_hash_after="t1",
        source_deleted=True,
        target_catalog_ref="main",
    )
    assert ok is False
    assert marked == []


def test_clean_abandoned_launch_checks_strategy_before_deleting_branch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    deleted: list[str] = []

    class FakeCatalog:
        def get_branch_hash(self, branch: str) -> str:
            return "h1"

        def delete_branch(self, branch: str, **kwargs: Any) -> bool:
            deleted.append(branch)
            return True

    # Mismatched strategy must NOT touch the catalog.
    assert (
        wap_promotion._clean_abandoned_launch(
            "ab-1",
            {"branch": "pipeline-run-ab-1", "strategy": "snapshot"},
            strategy="branch",
            catalog=FakeCatalog(),
            query_catalog_manager=None,
        )
        is False
    )
    assert deleted == []

    # Matching strategy deletes the owned branch.
    assert (
        wap_promotion._clean_abandoned_launch(
            "ab-2",
            {"branch": "pipeline-run-ab-2", "strategy": "branch", "launch_source_hash": "h1"},
            strategy="branch",
            catalog=FakeCatalog(),
            query_catalog_manager=None,
        )
        is True
    )
    assert deleted == ["pipeline-run-ab-2"]


def test_cleanup_wap_candidates_emits_observation_on_abort(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    now = datetime.now(UTC)
    observations: list[dict[str, Any]] = []

    class FakeSnapCat(SnapshotPromotionCatalog):
        def release_revision(self) -> int:
            return 1

        def list_candidates(self, *, namespace: str) -> list[Any]:
            return []

        def promote_candidates(self, **kwargs: Any) -> bool:
            return True

        def abort_candidates(self, *, namespace: str) -> bool:
            return True

    monkeypatch.setattr(wap_promotion, "_wap_disabled_skip", lambda strategy=None: None)
    monkeypatch.setattr(wap_promotion, "_load_snapshot_promotion_catalog", lambda: FakeSnapCat())
    monkeypatch.setattr(wap_promotion, "_check_wap_run_context", lambda *a, **kw: True)
    monkeypatch.setattr(
        wap_promotion, "_emit_wap_observation", lambda **kw: observations.append(kw)
    )
    monkeypatch.setattr(
        wap_promotion,
        "_iter_snapshot_strategy_reports",
        lambda: [
            {
                "run_id": "obs-run",
                "branch": "pipeline-run-obs-run",
                "strategy": "snapshot",
                "updated_at": (now - timedelta(hours=30)).isoformat(),
            }
        ],
    )

    class Store:
        def runs_with_logical_id(self, lid: str) -> list[Any]:
            return [_make_run("p-obs", lid, status="failure")]

    wap_promotion.cleanup_wap_candidates(Store())
    assert len(observations) == 1
    assert observations[0]["operation"] == "cleanup"
    assert observations[0]["merge_outcome"] == "deleted"


def test_context_snapshot_non_main_launch_phase_and_identity_edge_cases(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from phlo.helpers.publishing import publish_eligibility_report
    from phlo.wap_identity import canonical_endpoint

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))

    # Snapshot strategy refuses non-main target ref.
    fake_wap_cfg = SimpleNamespace(
        strategy="snapshot",
        repository_location_name="loc",
    )
    monkeypatch.setattr(wap_context, "load_wap_config", lambda: fake_wap_cfg)
    monkeypatch.setattr(
        wap_context,
        "get_environment_targets",
        lambda: {"staging": SimpleNamespace(nessie_ref="staging", dagster_location="loc")},
    )
    with pytest.raises(ValueError, match="Snapshot WAP does not support"):
        wap_context.select_wap_target("staging")

    # Launch state cannot regress from launched to branch_created.
    assert wap_launch.write_wap_report("ls-1", status="launched") is True
    assert wap_launch.write_wap_report("ls-1", status="branch_created") is False

    # Snapshot launch requires catalog supporting promote + snapshots.
    monkeypatch.setattr(wap_launch, "resolve_capability", lambda name: None)
    with pytest.raises(PhloConfigError):
        wap_launch._prepare_snapshot_wap_launch(
            logical_run_id="snap-no-cat",
            project_id="shop",
            attempt=1,
            environment="prod",
            asset_selection=None,
            partitioning=None,
        )

    # WapLaunchQueue._from_record refuses missing/invalid queued_at.
    with pytest.raises(ValueError, match="queued launch has no time"):
        wap_serial.WapLaunchQueue._from_record({"logical_run_id": "x", "queued_at": ""})

    # WapApprovals.path refuses empty candidate.
    with pytest.raises(ApprovalError, match="private copy to decide on is unknown"):
        WapApprovals(tmp_path).path("run-1", "")

    # canonical_endpoint refuses query or fragment.
    with pytest.raises(ValueError, match="query or fragment"):
        canonical_endpoint("https://nessie.example.com/api?token=abc")
    with pytest.raises(ValueError, match="query or fragment"):
        canonical_endpoint("https://nessie.example.com/api#frag")
    assert canonical_endpoint("https://Nessie.Example.COM/api/") == (
        "https://nessie.example.com:443/api"
    )

    # publish_eligibility_report flags missing_key_count == 1 as a reference gap.
    gap_report = publish_eligibility_report(reference_reports=[{"missing_key_count": 1}])
    assert gap_report["eligible"] is False
    assert gap_report["reference_gap_count"] == 1
    clean_report = publish_eligibility_report(reference_reports=[{"missing_key_count": 0}])
    assert clean_report["eligible"] is True
    assert clean_report["reference_gap_count"] == 0


def test_wap_evidence_verify_rejects_strategy_or_target_mismatch(tmp_path: Path) -> None:
    evidence = WapEvidence(tmp_path)
    logical = "ev-mis"
    branch = f"pipeline-run-{logical}"
    tags = {
        "phlo/run_id": logical,
        "phlo/wap_branch": branch,
        "phlo/ref": branch,
        "phlo/project_id": "shop",
        "phlo/attempt": "1",
    }
    ctx = {
        "environment": "prod",
        "target_ref": "main",
        "location": "loc",
        "backend_id": "a" * 64,
        "strategy": "branch",
    }
    binding = {
        "schema_version": "phlo.wap_launch_manifest.v2",
        "logical_run_id": logical,
        "dagster_run_id": "d-1",
        "branch": branch,
        "tags": tags,
        "source_hash": "h1",
        "target_branch": "main",
        "target_hash_before": "h0",
        "context": ctx,
    }
    raw = json.dumps(binding).encode()
    checksum = hashlib.sha256(raw).hexdigest()
    bpath = evidence.binding_path(logical, checksum)
    bpath.parent.mkdir(parents=True, exist_ok=True)
    bpath.write_bytes(raw)

    base_report = {
        "schema_version": "phlo.wap_report.v2",
        "run_id": logical,
        "dagster_run_id": "d-1",
        "branch": branch,
        "launch_tags": tags,
        "launch_manifest_checksum": checksum,
        "strategy": "branch",
        "status": "launched",
        "updated_at": "2026-12-01T00:00:00+00:00",
        "context": ctx,
        "target_branch": "main",
    }
    # Valid verifies.
    evidence.report_path(logical).write_text(json.dumps(base_report))
    assert evidence.verify(logical, "d-1", tags) is not None

    # Wrong strategy fails even if target_branch matches.
    evidence.report_path(logical).write_text(json.dumps({**base_report, "strategy": "snapshot"}))
    assert evidence.verify(logical, "d-1", tags) is None

    # Wrong target_branch fails even if strategy matches.
    evidence.report_path(logical).write_text(json.dumps({**base_report, "target_branch": "dev"}))
    assert evidence.verify(logical, "d-1", tags) is None


def test_cli_wap_list_settle_and_approved_write_reload(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setattr(wap_cmd, "resolve_project_root", lambda: tmp_path)
    monkeypatch.setattr(
        wap_cmd,
        "unpublished_runs",
        lambda root: [
            {
                "run_id": "r-list-1",
                "reason": "approval_required",
                "note": "Check totals",
                "assets": ["marts/orders", "marts/customers"],
                "staging_ref": "pipeline-run-r-list-1",
                "target_ref": "main",
                "candidate": "cand-sha",
                "required_by": ["marts/orders"],
                "stale": False,
                "waiting_since": "2026-12-01T00:00:00+00:00",
            }
        ],
    )
    res = CliRunner().invoke(wap_cmd.wap_group, ["list"])
    assert res.exit_code == 0
    assert "assets:      marts/orders, marts/customers" in res.output
    assert "branch:      pipeline-run-r-list-1 -> main" in res.output

    # wap settle asks "was published" vs "was not published".
    prompts: list[str] = []
    monkeypatch.setattr(
        wap_cmd,
        "confirm_action",
        lambda msg, **kw: prompts.append(msg),
    )

    def fake_settle(root, run_id, outcome, *, actor, reason, approve):
        approve()
        return {"run_id": run_id, "outcome": outcome, "actor": actor}

    monkeypatch.setattr("phlo.wap_settle.request_settlement", fake_settle)
    r_pub = CliRunner().invoke(
        wap_cmd.wap_group, ["settle", "r-1", "--live", "--reason", "verified"]
    )
    r_unpub = CliRunner().invoke(
        wap_cmd.wap_group, ["settle", "r-1", "--not-live", "--reason", "missing"]
    )
    assert r_pub.exit_code == 0 and r_unpub.exit_code == 0
    assert prompts == [
        "Record that r-1 went live?",
        "Record that r-1 did not go live?",
    ]

    # approved write calls _reload(warnings) when there are no warnings.
    reloaded: list[list[str]] = []
    target_file = tmp_path / "models" / "orders.sql"
    target_file.parent.mkdir(parents=True)
    target_file.write_text("SELECT 1\n")
    from phlo import project_files

    was_digest = project_files.digest("SELECT 1\n")
    monkeypatch.setattr(approved_cmd, "_root", lambda: tmp_path)
    monkeypatch.setattr(approved_cmd, "_why_not_loaded", lambda: None)
    monkeypatch.setattr(approved_cmd, "_commit", lambda root, path, warnings: None)
    monkeypatch.setattr(approved_cmd, "_reload", lambda warnings: reloaded.append(list(warnings)))
    w_res = CliRunner().invoke(
        approved_cmd.approved_group,
        ["write", "models/orders.sql", "--was", was_digest],
        input="SELECT 2\n",
    )
    assert w_res.exit_code == 0
    assert reloaded == [[]]


def test_discard_settle_evidence_approval_helpers_and_surface_edge_cases(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from phlo.governance.surface import _metadata_classifications
    from phlo.helpers.publishing import _check_passed
    from phlo.wap_discard import request_discard
    from phlo.wap_evidence import _launch_tags
    from phlo.wap_settle import SettleError, request_settlement

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))

    # request_discard invokes approve() before writing the discard request.
    approved_calls: list[str] = []
    wap_launch.write_wap_report(
        "disc-1",
        status="failed",
        branch="pipeline-run-disc-1",
        failure_reason="checks_failed",
    )
    req = request_discard(
        tmp_path,
        "disc-1",
        actor="alice",
        reason="no longer needed",
        approve=lambda: approved_calls.append("confirmed"),
    )
    assert approved_calls == ["confirmed"]
    assert req["actor"] == "alice"

    # request_settlement refuses blank/whitespace reason.
    with pytest.raises(SettleError, match="reason"):
        request_settlement(tmp_path, "disc-1", "published", actor="alice", reason="   ")

    # _launch_tags rejects blank/padded project_id and non-canonical attempt.
    with pytest.raises(ValueError, match="Invalid WAP project or attempt"):
        _launch_tags("r1", {"phlo/project_id": " shop ", "phlo/attempt": "1"})
    with pytest.raises(ValueError, match="Invalid WAP project or attempt"):
        _launch_tags("r1", {"phlo/project_id": "shop", "phlo/attempt": "01"})

    # _check_passed honors passed flag and status values.
    assert _check_passed({"status": "passed"}) is True
    assert _check_passed({"status": "success"}) is True
    assert _check_passed({"status": "ok"}) is True
    assert _check_passed({"status": "failed"}) is False
    assert _check_passed({"passed": False, "status": "ok"}) is False

    # _metadata_classifications handles strings and sequences.
    assert _metadata_classifications({"classifications": " pii "}) == ["pii"]
    assert _metadata_classifications({"classifications": ["pii", " finance "]}) == [
        "pii",
        "finance",
    ]
    assert _metadata_classifications({}) == []

    # _catalog_evidence_provider handles valid string, blank, and non-string.
    assert (
        wap_promotion._catalog_evidence_provider(SimpleNamespace(evidence_provider="nessie"))
        == "nessie"
    )
    assert (
        wap_promotion._catalog_evidence_provider(SimpleNamespace(evidence_provider="   ")) is None
    )
    assert wap_promotion._catalog_evidence_provider(SimpleNamespace(evidence_provider=123)) is None

    # bind_wap_audit refuses empty candidate hash from catalog.
    fake_cat = SimpleNamespace(get_branch_hash=lambda b: "")
    monkeypatch.setattr(
        wap_launch, "resolve_capability", lambda name: SimpleNamespace(provider=fake_cat)
    )
    monkeypatch.setattr(
        "phlo.infrastructure.config.load_wap_config",
        lambda: SimpleNamespace(require_candidate_bound_checks=True),
    )
    monkeypatch.setattr(wap_launch, "verify_wap_execution", lambda r: {})
    with (
        pytest.raises(ValueError, match="WAP audit candidate hash unavailable"),
        wap_launch.bind_wap_audit(_make_run("p1", "r1")),
    ):
        pass

    # _finalize_wap_promotion emits success/deleted cleanup observation when source_deleted=True.
    obs: list[dict[str, Any]] = []
    wap_launch.write_wap_report("fin-inc", status="promotion_pending", merge_state="merged")
    monkeypatch.setattr(wap_promotion, "_publication_target", lambda r: "main")
    monkeypatch.setattr(wap_promotion, "_quality_evidence", lambda *a, **kw: ("q1", {}))
    monkeypatch.setattr(wap_promotion, "_emit_wap_observation", lambda **kw: obs.append(kw))
    monkeypatch.setattr(wap_promotion, "_reconcile_promoted_wap_run", lambda *a, **kw: True)
    monkeypatch.setattr(wap_promotion, "_release_exports", lambda lid: None)
    monkeypatch.setattr(wap_promotion, "_publish_row_counts", lambda b, t: None)
    wap_promotion._finalize_wap_promotion(
        _make_run("p-inc", "fin-inc"),
        SimpleNamespace(mark_promoted=lambda rid: None),
        logical_run_id="fin-inc",
        branch_name="pipeline-run-fin-inc",
        source_hash="s1",
        target_hash_before="t0",
        target_hash_after="t1",
        source_deleted=True,
        target_catalog_ref="main",
    )
    cleanup_obs = [o for o in obs if o["operation"] == "cleanup"]
    assert len(cleanup_obs) == 1
    assert cleanup_obs[0]["status"] == "success"
    assert cleanup_obs[0]["merge_outcome"] == "deleted"
