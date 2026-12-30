"""Whole-operation behavioral tests for WAP promotion: merge retries, blocked runs, and half-way runs.

Drives ``promote_wap_runs`` and ``cleanup_wap_branches`` against in-memory catalogue,
query-catalog, and run-store fakes, asserting the exact step transcript, durable
report transitions, and catalogue state invariants on every pass.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from phlo.capabilities.interfaces import CommitMetadata, IndependentReviewRequired
from phlo.orchestrators.wap import launch as wap_launch
from phlo.orchestrators.wap import promotion as wap_promotion
from phlo.wap_evidence import WapEvidence

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

# ---------------------------------------------------------------------------
# In-memory fakes recording every external call in order
# ---------------------------------------------------------------------------


class _FakeCatalog:
    """In-memory versioned catalogue recording every branch read, merge, and delete."""

    def __init__(
        self,
        branches: dict[str, str],
        transcript: list[str],
        *,
        merge_outcomes: list[bool | Exception] | None = None,
        created_at: dict[str, datetime] | None = None,
    ) -> None:
        self.branches = dict(branches)
        self.transcript = transcript
        self.merge_outcomes = list(merge_outcomes or [])
        self.created_at = dict(created_at or {})

    def get_branch_hash(self, branch: str) -> str | None:
        return self.branches.get(branch)

    def list_branches(self) -> list[Any]:
        return [
            SimpleNamespace(name=k, hash=v, created_at=self.created_at.get(k))
            for k, v in sorted(self.branches.items())
        ]

    def merge_branch(
        self,
        *,
        source: str,
        target: str,
        message: str | None = None,
        expected_target_hash: str | None = None,
        expected_source_hash: str | None = None,
        commit_meta: CommitMetadata | None = None,
    ) -> bool:
        self.transcript.append(
            f"catalog:merge:{source}->{target}:exp_tgt={expected_target_hash}:exp_src={expected_source_hash}"
        )
        if self.merge_outcomes:
            outcome = self.merge_outcomes.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            if not outcome:
                return False
        if expected_target_hash is not None and self.branches.get(target) != expected_target_hash:
            return False
        if expected_source_hash is not None and self.branches.get(source) != expected_source_hash:
            return False
        self.branches[target] = self.branches[source]
        return True

    def delete_branch(self, branch: str, *, expected_hash: str | None = None) -> bool:
        self.transcript.append(f"catalog:delete:{branch}:exp={expected_hash}")
        if expected_hash is not None and self.branches.get(branch) != expected_hash:
            return False
        self.branches.pop(branch, None)
        return True


class _FakeQueryCatalogManager:
    """In-memory ref query-catalog manager recording drops."""

    def __init__(self, transcript: list[str]) -> None:
        self.transcript = transcript

    def drop_ref_query_catalog(self, ref_name: str) -> None:
        self.transcript.append(f"query_catalog:drop:{ref_name}")


class _FakeRunStore:
    """In-memory orchestrator run store implementing WapRunStore."""

    orchestrator = "dagster"

    def __init__(
        self,
        runs: list[Any],
        checks: dict[str, list[dict[str, Any]] | None],
        transcript: list[str],
    ) -> None:
        self._runs = list(runs)
        self._checks = dict(checks)
        self.transcript = transcript
        self.promoted: list[str] = []

    def terminal_runs(self, *, updated_after: datetime) -> Iterable[Any]:
        return list(self._runs)

    def terminal_runs_by_id(self, run_ids: list[str]) -> Iterable[Any]:
        wanted = set(run_ids)
        return [r for r in self._runs if r.run_id in wanted]

    def runs_with_logical_id(self, logical_run_id: str) -> Iterable[Any]:
        return [r for r in self._runs if (r.tags or {}).get("phlo/run_id") == logical_run_id]

    def check_records(self, run_id: str) -> list[dict[str, Any]] | None:
        return self._checks.get(run_id, [])

    def mark_promoted(self, run_id: str) -> None:
        self.promoted.append(run_id)
        self.transcript.append(f"store:mark_promoted:{run_id}")

    def evidence_source(self, *, project_id: str) -> Any:
        return None


def _make_run(
    run_id: str,
    logical_id: str,
    *,
    status: str = "success",
    asset_selection: list[str] | None = None,
    extra_tags: dict[str, str] | None = None,
) -> SimpleNamespace:
    branch = f"pipeline-run-{logical_id}"
    return SimpleNamespace(
        run_id=run_id,
        status=status,
        job_name="daily_job",
        asset_selection=asset_selection,
        tags={
            "phlo/run_id": logical_id,
            "phlo/wap_branch": branch,
            "phlo/ref": branch,
            "phlo/project_id": "shop",
            "phlo/attempt": "1",
            **(extra_tags or {}),
        },
    )


def _wire_world(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    catalog: _FakeCatalog,
    qcm: _FakeQueryCatalogManager,
) -> WapEvidence:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.delenv("PHLO_WAP_DISABLED", raising=False)
    monkeypatch.setattr(wap_promotion, "_load_wap_catalog", lambda: catalog)
    monkeypatch.setattr(wap_promotion, "_load_versioned_catalog", lambda: catalog)
    monkeypatch.setattr(wap_promotion, "_load_ref_query_catalog_manager", lambda: qcm)
    monkeypatch.setattr(
        wap_promotion,
        "load_wap_config",
        lambda: SimpleNamespace(strategy="branch", retention_hours=24),
        raising=False,
    )
    import phlo.infrastructure.config as infra_config

    monkeypatch.setattr(
        infra_config,
        "load_wap_config",
        lambda: SimpleNamespace(
            enabled=True,
            strategy="branch",
            retention_hours=24,
            require_approval=False,
        ),
    )
    monkeypatch.setattr(
        wap_promotion,
        "get_operational_settings",
        lambda: SimpleNamespace(
            second_gold_reviewer=False,
            require_merge_reason=False,
            require_independent_gold_review=False,
            wap_approval_required=False,
            settings_revision="rev-1",
        ),
    )
    monkeypatch.setattr(
        wap_promotion,
        "_persist_aggregate_quality_decision",
        lambda **kw: "qd-1",
    )
    monkeypatch.setattr(wap_promotion, "_emit_wap_observation", lambda **kw: None)
    monkeypatch.setattr(wap_promotion, "_reconcile_promoted_wap_run", lambda *a, **kw: True)
    monkeypatch.setattr(wap_promotion, "publish_counts", lambda *a, **kw: None, raising=False)
    monkeypatch.setattr(wap_promotion, "validate_wap_context", lambda *a, **kw: None)
    return WapEvidence(tmp_path)


def _seed_launch(
    logical_id: str,
    *,
    run_id: str,
    branch_hash: str,
    main_hash: str,
    status: str = "success",
    require_candidate_bound_checks: bool = False,
    extra_report: dict[str, Any] | None = None,
) -> SimpleNamespace:
    from phlo.orchestrators.wap.context import WapContext

    branch = f"pipeline-run-{logical_id}"
    ctx = WapContext(
        environment="prod",
        target_ref="main",
        location="phlo",
        backend_id="a" * 64,
        strategy="branch",
        require_candidate_bound_checks=require_candidate_bound_checks,
    )
    launch = wap_launch.WapLaunch(
        logical_run_id=logical_id,
        branch=branch,
        catalog=None,
        created_branch=True,
        source_hash=branch_hash,
        target_hash_before=main_hash,
        project_id="shop",
        attempt=1,
        strategy="branch",
        context=ctx,
    ).seal()
    launch.record_launch_result(status="launched", dagster_run_id=run_id)
    if extra_report:
        wap_launch.write_wap_report(logical_id, **extra_report)
    return SimpleNamespace(
        run_id=run_id,
        status=status,
        job_name="daily_job",
        asset_selection=None,
        tags=launch.tags,
    )


# ---------------------------------------------------------------------------
# 1. Merge retries: recover on retry vs fail after PUBLICATION_ATTEMPTS
# ---------------------------------------------------------------------------


def test_promote_wap_runs_retries_refused_merge_and_succeeds_on_third_attempt(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    transcript: list[str] = []
    catalog = _FakeCatalog(
        {"main": "h-main-1", "pipeline-run-r1": "h-src-1"},
        transcript,
        merge_outcomes=[False, False, True],
    )
    qcm = _FakeQueryCatalogManager(transcript)
    evidence = _wire_world(monkeypatch, tmp_path, catalog, qcm)
    run = _seed_launch("r1", run_id="phys-1", branch_hash="h-src-1", main_hash="h-main-1")
    store = _FakeRunStore(
        [run],
        {"phys-1": [{"event_id": "e1", "passed": True, "severity": "error"}]},
        transcript,
    )
    policy = wap_promotion.approval_policy(frozenset())

    with caplog.at_level("INFO"):
        # Pass 1: merge refused -> pending with 1 refusal; main untouched.
        cursor = wap_promotion.promote_wap_runs(store, cursor=None, approval_policy=policy)
        rep1 = evidence.read_report("r1")
        assert rep1 is not None
        assert rep1["status"] == "promotion_pending"
        assert rep1["publication_refusals"] == 1
        assert rep1["failure_reason"] == "merge_branch_returned_false"
        assert catalog.branches["main"] == "h-main-1"

        # Pass 2: merge refused again -> pending with 2 refusals; main untouched.
        cursor = wap_promotion.promote_wap_runs(store, cursor=cursor, approval_policy=policy)
        rep2 = evidence.read_report("r1")
        assert rep2 is not None
        assert rep2["status"] == "promotion_pending"
        assert rep2["publication_refusals"] == 2
        assert catalog.branches["main"] == "h-main-1"

        # Pass 3: merge succeeds -> promoted, main advances, branch deleted, query catalog dropped.
        wap_promotion.promote_wap_runs(store, cursor=cursor, approval_policy=policy)
        rep3 = evidence.read_report("r1")
        assert rep3 is not None
        assert rep3["status"] == "promoted"
        assert catalog.branches["main"] == "h-src-1"
        assert "pipeline-run-r1" not in catalog.branches
        assert store.promoted == ["phys-1"]

    assert "wap_run_processing_failed" not in caplog.text
    assert "wap_auto_promotion_sensor_completed" in caplog.text
    assert "'promoted': 1" in caplog.text
    assert transcript == [
        "catalog:merge:pipeline-run-r1->main:exp_tgt=h-main-1:exp_src=h-src-1",
        "catalog:merge:pipeline-run-r1->main:exp_tgt=h-main-1:exp_src=h-src-1",
        "catalog:merge:pipeline-run-r1->main:exp_tgt=h-main-1:exp_src=h-src-1",
        "query_catalog:drop:pipeline-run-r1",
        "catalog:delete:pipeline-run-r1:exp=h-src-1",
        "store:mark_promoted:phys-1",
    ]


def test_promote_wap_runs_marks_promotion_failed_after_max_refusals_and_keeps_main_unchanged(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    transcript: list[str] = []
    catalog = _FakeCatalog(
        {"main": "h-main-1", "pipeline-run-r2": "h-src-2"},
        transcript,
        merge_outcomes=[False, False, False],
    )
    qcm = _FakeQueryCatalogManager(transcript)
    evidence = _wire_world(monkeypatch, tmp_path, catalog, qcm)
    run = _seed_launch("r2", run_id="phys-2", branch_hash="h-src-2", main_hash="h-main-1")
    store = _FakeRunStore([run], {"phys-2": []}, transcript)
    policy = wap_promotion.approval_policy(frozenset())

    cursor: str | None = None
    for expected_refusals, expected_status in [
        (1, "promotion_pending"),
        (2, "promotion_pending"),
        (3, "promotion_failed"),
    ]:
        cursor = wap_promotion.promote_wap_runs(store, cursor=cursor, approval_policy=policy)
        rep = evidence.read_report("r2")
        assert rep is not None
        assert rep["publication_refusals"] == expected_refusals
        assert rep["status"] == expected_status
        assert catalog.branches["main"] == "h-main-1"

    # Staging branch is retained for audit and run is never marked promoted.
    assert "pipeline-run-r2" in catalog.branches
    assert store.promoted == []


# ---------------------------------------------------------------------------
# 2. Blocked runs: quality checks, drift, review required, approval, warnings
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("checks", "expected_status", "expected_main"),
    [
        (
            [{"event_id": "e1", "passed": False, "severity": "error"}],
            "promotion_blocked",
            "h-main-1",
        ),
        (
            [{"event_id": "e2", "passed": False, "severity": "warn"}],
            "promoted",
            "h-src-q",
        ),
    ],
)
def test_promote_wap_runs_quality_check_blocking_vs_warning_table(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    checks: list[dict[str, Any]],
    expected_status: str,
    expected_main: str,
) -> None:
    transcript: list[str] = []
    catalog = _FakeCatalog({"main": "h-main-1", "pipeline-run-rq": "h-src-q"}, transcript)
    qcm = _FakeQueryCatalogManager(transcript)
    evidence = _wire_world(monkeypatch, tmp_path, catalog, qcm)
    run = _seed_launch("rq", run_id="phys-q", branch_hash="h-src-q", main_hash="h-main-1")

    store = _FakeRunStore([run], {"phys-q": checks}, transcript)
    wap_promotion.promote_wap_runs(
        store, cursor=None, approval_policy=wap_promotion.approval_policy(frozenset())
    )
    rep = evidence.read_report("rq")
    assert rep is not None
    assert rep["status"] == expected_status
    assert catalog.branches["main"] == expected_main


def test_promote_wap_runs_blocks_on_target_drift_and_independent_review_without_changing_main(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    transcript: list[str] = []
    catalog = _FakeCatalog(
        {
            "main": "h-main-MOVED",
            "pipeline-run-drift": "h-src-d",
            "pipeline-run-gold": "h-src-g",
        },
        transcript,
        merge_outcomes=[IndependentReviewRequired("gold table changed")],
    )
    qcm = _FakeQueryCatalogManager(transcript)
    evidence = _wire_world(monkeypatch, tmp_path, catalog, qcm)

    # Run 1: expected target hash is stale -> target_hash_drift blocks before merge.
    run_drift = _seed_launch(
        "drift", run_id="phys-d", branch_hash="h-src-d", main_hash="h-main-OLD"
    )
    # Run 2: expected target hash matches, but catalog raises IndependentReviewRequired.
    run_gold = _seed_launch(
        "gold", run_id="phys-g", branch_hash="h-src-g", main_hash="h-main-MOVED"
    )

    store = _FakeRunStore(
        [run_drift, run_gold],
        {"phys-d": [], "phys-g": []},
        transcript,
    )
    with caplog.at_level("INFO"):
        wap_promotion.promote_wap_runs(
            store, cursor=None, approval_policy=wap_promotion.approval_policy(frozenset())
        )

    assert "wap_run_processing_failed" not in caplog.text
    assert "wap_auto_promotion_sensor_completed" in caplog.text
    assert "'blocked': 2" in caplog.text

    drift_rep = evidence.read_report("drift")
    gold_rep = evidence.read_report("gold")
    assert drift_rep is not None
    assert drift_rep["status"] == "promotion_blocked"
    assert drift_rep["failure_reason"] == "target_hash_drift"

    assert gold_rep is not None
    assert gold_rep["status"] == "promotion_blocked"
    assert gold_rep["failure_reason"] == "independent_gold_review_required"
    assert gold_rep["review_required"] is True
    assert catalog.branches["main"] == "h-main-MOVED"
    assert store.promoted == []


def test_promote_wap_runs_blocks_candidate_bound_checks_when_binding_missing_or_changed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    transcript: list[str] = []
    catalog = _FakeCatalog(
        {
            "main": "h-main-1",
            "pipeline-run-cb1": "h-src-cb1",
            "pipeline-run-cb2": "h-src-cb2",
        },
        transcript,
    )
    qcm = _FakeQueryCatalogManager(transcript)
    evidence = _wire_world(monkeypatch, tmp_path, catalog, qcm)

    run_cb1 = _seed_launch(
        "cb1",
        run_id="phys-cb1",
        branch_hash="h-src-cb1",
        main_hash="h-main-1",
        require_candidate_bound_checks=True,
    )
    run_cb2 = _seed_launch(
        "cb2",
        run_id="phys-cb2",
        branch_hash="h-src-cb2",
        main_hash="h-main-1",
        require_candidate_bound_checks=True,
    )

    store = _FakeRunStore(
        [run_cb1, run_cb2],
        {
            "phys-cb1": [{"event_id": "e1", "passed": True, "severity": "error"}],
            "phys-cb2": [
                {
                    "event_id": "e2",
                    "passed": True,
                    "severity": "error",
                    "candidate": {"ref": "pipeline-run-cb2", "hash": "h-OLD-HASH"},
                }
            ],
        },
        transcript,
    )
    wap_promotion.promote_wap_runs(
        store, cursor=None, approval_policy=wap_promotion.approval_policy(frozenset())
    )

    rep1 = evidence.read_report("cb1")
    rep2 = evidence.read_report("cb2")
    assert rep1 is not None and rep1["failure_reason"] == "audit_candidate_binding_missing"
    assert rep2 is not None and rep2["failure_reason"] == "audit_candidate_changed"
    assert catalog.branches["main"] == "h-main-1"
    assert transcript == []


# ---------------------------------------------------------------------------
# 3. Runs that stop half-way: unacknowledged merge, failed/canceled, abandoned
# ---------------------------------------------------------------------------


def test_promote_wap_runs_settles_unacknowledged_merge_already_published_without_remerging(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    transcript: list[str] = []
    # Main is ALREADY at h-src-half: the previous tick merged then crashed before writing receipt.
    catalog = _FakeCatalog(
        {"main": "h-src-half", "pipeline-run-half": "h-src-half"},
        transcript,
    )
    qcm = _FakeQueryCatalogManager(transcript)
    evidence = _wire_world(monkeypatch, tmp_path, catalog, qcm)
    run_half = _seed_launch(
        "half",
        run_id="phys-half",
        branch_hash="h-src-half",
        main_hash="h-main-before",
        extra_report={"status": "promotion_pending", "merge_state": "merge_started"},
    )

    store = _FakeRunStore([run_half], {"phys-half": []}, transcript)
    wap_promotion.promote_wap_runs(
        store, cursor=None, approval_policy=wap_promotion.approval_policy(frozenset())
    )
    rep = evidence.read_report("half")
    assert rep is not None
    assert rep["status"] == "promoted"
    assert store.promoted == ["phys-half"]
    # Never called merge_branch again; went straight to cleanup and marking promoted.
    assert not any(step.startswith("catalog:merge:") for step in transcript)
    assert transcript == [
        "query_catalog:drop:pipeline-run-half",
        "catalog:delete:pipeline-run-half:exp=h-src-half",
        "store:mark_promoted:phys-half",
    ]


def test_promote_wap_runs_terminalizes_failed_and_canceled_runs_and_settles_abandoned_launches(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    transcript: list[str] = []
    catalog = _FakeCatalog(
        {
            "main": "h-main-1",
            "pipeline-run-fail": "h-src-fail",
            "pipeline-run-cancel": "h-src-cancel",
            "pipeline-run-abandoned": "h-main-1",
        },
        transcript,
    )
    qcm = _FakeQueryCatalogManager(transcript)
    evidence = _wire_world(monkeypatch, tmp_path, catalog, qcm)

    run_fail = _seed_launch(
        "fail", run_id="phys-f", branch_hash="h-src-fail", main_hash="h-main-1", status="failure"
    )
    run_cancel = _seed_launch(
        "cancel",
        run_id="phys-c",
        branch_hash="h-src-cancel",
        main_hash="h-main-1",
        status="canceled",
    )
    # Abandoned launch: created 20 minutes ago with no dagster_run_id and unchanged branch hash.
    stale_time = (datetime.now(UTC) - timedelta(minutes=20)).isoformat()
    wap_launch.write_wap_report(
        "abandoned",
        status="branch_created",
        branch="pipeline-run-abandoned",
        target_branch="main",
        target_hash_before="h-main-1",
        source_hash="h-main-1",
        launch_source_hash="h-main-1",
        updated_at=stale_time,
        created_at=stale_time,
    )

    store = _FakeRunStore(
        [run_fail, run_cancel],
        {},
        transcript,
    )
    wap_promotion.promote_wap_runs(
        store, cursor=None, approval_policy=wap_promotion.approval_policy(frozenset())
    )

    fail_rep = evidence.read_report("fail")
    cancel_rep = evidence.read_report("cancel")
    abandoned_rep = evidence.read_report("abandoned")
    assert fail_rep is not None and fail_rep["status"] == "failed"
    assert cancel_rep is not None and cancel_rep["status"] == "cancelled"
    assert abandoned_rep is not None and abandoned_rep["status"] == "launch_rejected"
    assert abandoned_rep["failure_reason"] == "launch_abandoned"

    # Main is untouched; failed/canceled branches are retained for audit; abandoned empty branch deleted.
    assert catalog.branches["main"] == "h-main-1"
    assert "pipeline-run-fail" in catalog.branches
    assert "pipeline-run-cancel" in catalog.branches
    assert "pipeline-run-abandoned" not in catalog.branches
    assert "query_catalog:drop:pipeline-run-fail" in transcript
    assert "query_catalog:drop:pipeline-run-cancel" in transcript
    assert store.promoted == []


@pytest.mark.parametrize(
    ("approval_assets", "expected_required_by"),
    [
        (None, ["approval_policy_unavailable"]),
        (frozenset({"marts/orders"}), ["asset:marts/orders"]),
    ],
)
def test_promote_wap_runs_approval_gate_holds_run_and_unreadable_policy_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    approval_assets: frozenset[str] | None,
    expected_required_by: list[str],
) -> None:
    transcript: list[str] = []
    catalog = _FakeCatalog({"main": "h-main-1", "pipeline-run-appr": "h-src-a"}, transcript)
    qcm = _FakeQueryCatalogManager(transcript)
    evidence = _wire_world(monkeypatch, tmp_path, catalog, qcm)
    run = _seed_launch("appr", run_id="phys-a", branch_hash="h-src-a", main_hash="h-main-1")
    run.asset_selection = ["marts/orders"]
    store = _FakeRunStore([run], {"phys-a": []}, transcript)

    policy = wap_promotion.approval_policy(approval_assets)
    with caplog.at_level("INFO"):
        wap_promotion.promote_wap_runs(store, cursor=None, approval_policy=policy)

    assert "wap_run_processing_failed" not in caplog.text
    assert "'blocked': 1" in caplog.text
    assert catalog.branches["main"] == "h-main-1"
    assert store.promoted == []
    rep = evidence.read_report("appr")
    assert rep is not None
    assert rep["status"] == "promotion_blocked"
    assert rep["failure_reason"] == "approval_required"
    assert rep["approval"]["required_by"] == expected_required_by


def test_promote_wap_runs_settles_after_max_reconciliation_attempts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    transcript: list[str] = []
    catalog = _FakeCatalog({"main": "h-main-1", "pipeline-run-rec": "h-src-rec"}, transcript)
    qcm = _FakeQueryCatalogManager(transcript)
    evidence = _wire_world(monkeypatch, tmp_path, catalog, qcm)
    monkeypatch.setattr(wap_promotion, "_reconcile_promoted_wap_run", lambda *a, **kw: False)

    run = _seed_launch("rec", run_id="phys-rec", branch_hash="h-src-rec", main_hash="h-main-1")
    store = _FakeRunStore([run], {"phys-rec": []}, transcript)
    policy = wap_promotion.approval_policy(frozenset())

    cursor: str | None = None
    with caplog.at_level("INFO"):
        for attempt in range(1, wap_promotion.RECONCILIATION_ATTEMPTS):
            cursor = wap_promotion.promote_wap_runs(store, cursor=cursor, approval_policy=policy)
            rep = evidence.read_report("rec")
            assert rep is not None
            assert rep["status"] == "promotion_pending"
            assert rep["reconciliation_failures"] == attempt

        # Final attempt settles and completes promotion with reconciliation_abandoned warning.
        wap_promotion.promote_wap_runs(store, cursor=cursor, approval_policy=policy)
    rep = evidence.read_report("rec")
    assert rep is not None
    assert rep["status"] == "promoted"
    assert rep["reconciliation_failures"] == wap_promotion.RECONCILIATION_ATTEMPTS
    assert store.promoted == ["phys-rec"]
    assert "wap_promotion_reconciliation_abandoned" in caplog.text
    assert "wap_run_processing_failed" not in caplog.text
    assert "'promoted': 1" in caplog.text


def test_cleanup_wap_branches_deletes_expired_branches_and_skips_recent_ones(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    transcript: list[str] = []
    old_dt = datetime.now(UTC) - timedelta(hours=48)
    fresh_dt = datetime.now(UTC) - timedelta(minutes=10)
    catalog = _FakeCatalog(
        {
            "main": "h-main-1",
            "pipeline-run-old": "h-old",
            "pipeline-run-fresh": "h-fresh",
        },
        transcript,
        created_at={"pipeline-run-old": old_dt, "pipeline-run-fresh": fresh_dt},
    )
    qcm = _FakeQueryCatalogManager(transcript)
    _wire_world(monkeypatch, tmp_path, catalog, qcm)

    run_old = _seed_launch(
        "old", run_id="phys-old", branch_hash="h-old", main_hash="h-main-1", status="failure"
    )
    run_fresh = _seed_launch(
        "fresh", run_id="phys-fresh", branch_hash="h-fresh", main_hash="h-main-1", status="failure"
    )
    wap_launch.write_wap_report("old", status="failed")
    wap_launch.write_wap_report("fresh", status="failed")

    store = _FakeRunStore([run_old, run_fresh], {}, transcript)
    with caplog.at_level("INFO"):
        wap_promotion.cleanup_wap_branches(store)

    assert "pipeline-run-old" not in catalog.branches
    assert "pipeline-run-fresh" in catalog.branches
    assert transcript == [
        "query_catalog:drop:pipeline-run-old",
        "catalog:delete:pipeline-run-old:exp=None",
    ]
    assert "wap_branch_cleanup_sensor_completed" in caplog.text
    assert "'deleted': 1" in caplog.text
    assert "'skipped': 1" in caplog.text
