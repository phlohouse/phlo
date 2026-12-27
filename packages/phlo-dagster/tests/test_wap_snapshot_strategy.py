"""Tests for the snapshot-based WAP strategy (launch, promotion, cleanup).

The snapshot strategy stages runs as candidate snapshots on a
SnapshotPromotionCatalog and publishes them by advancing a durable release
pointer with a compare-and-swap guard. Branch-based Nessie behavior is
covered by test_wap_launch.py / test_wap_sensors.py and must remain unchanged.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

import dagster as dg
import phlo.infrastructure
import pytest
from phlo.capabilities.interfaces import CandidateSnapshot
from phlo.config_schema import WapConfig
from phlo.orchestrators.wap.context import WapContext
from phlo.orchestrators.wap.launch import (
    WAP_ATTEMPT_TAG,
    WAP_BRANCH_TAG,
    WAP_PROJECT_ID_TAG,
    WAP_REF_TAG,
    WAP_RUN_ID_TAG,
    WapLaunch,
    prepare_wap_launch,
)
from phlo.orchestrators.wap.launch import (
    _write_launch_manifest as _write_immutable_launch_manifest,
)
from phlo.orchestrators.wap.promotion import (
    _advance_snapshot_promotion,
    write_wap_report,
)
from phlo.wap_evidence import WapEvidence

from phlo_dagster.wap_sensors import (
    get_wap_definitions,
    wap_auto_promotion_sensor,
    wap_branch_cleanup_sensor,
    wap_candidate_cleanup_sensor,
)

pytestmark = pytest.mark.usefixtures("synthetic_wap_context")
TEST_CONTEXT = WapContext("test", "main", "phlo_dagster", "a" * 64, strategy="snapshot")


class _PromotionCatalog:
    """Fake SnapshotPromotionCatalog with a revisioned release pointer."""

    def __init__(self, revision: int = 0) -> None:
        self.revision = revision
        self.candidates: list[CandidateSnapshot] = [
            CandidateSnapshot(
                table_name="bronze.events",
                snapshot_id=101,
                run_id="logical-snap",
                namespace="pipeline-run-logical-snap",
            )
        ]
        self.promoted: list[dict] = []
        self.aborted: list[str] = []

    def create_candidate(self, *, table_name: str, run_id: str) -> CandidateSnapshot:
        return CandidateSnapshot(table_name=table_name, snapshot_id=101, run_id=run_id)

    def list_candidates(self, *, namespace: str) -> list[CandidateSnapshot]:
        return list(self.candidates)

    def promote_candidates(
        self,
        *,
        namespace: str,
        release_id: str,
        expected_revision: int | None = None,
        tables: list[str] | None = None,
    ) -> list:
        self.promoted.append(
            {
                "namespace": namespace,
                "release_id": release_id,
                "expected_revision": expected_revision,
            }
        )
        self.revision += 1
        return [{"table_name": "bronze.events", "snapshot_id": 101}]

    def resolve_release(self, *, table_name: str):
        return None

    def release_revision(self) -> int:
        return self.revision

    def abort_candidates(self, *, namespace: str) -> bool:
        self.aborted.append(namespace)
        return True

    def prune_candidates(self, *, older_than) -> list[str]:
        return []


class _BranchOnlyCatalog:
    def list_branches(self) -> list:
        return []


def _snapshot_strategy(monkeypatch, strategy: str = "snapshot") -> None:
    monkeypatch.setattr(
        phlo.infrastructure,
        "load_wap_config",
        lambda *a, **k: WapConfig(enabled=True, strategy=strategy),
    )


def _write_snapshot_launch(
    logical_run_id: str,
    dagster_run_id: str,
    namespace: str,
    *,
    revision: str = "0",
    project_id: str = "project",
    attempt: int = 1,
) -> None:
    tags = {
        WAP_RUN_ID_TAG: logical_run_id,
        WAP_BRANCH_TAG: namespace,
        WAP_REF_TAG: namespace,
        WAP_PROJECT_ID_TAG: project_id,
        WAP_ATTEMPT_TAG: str(attempt),
    }
    checksum = _write_immutable_launch_manifest(
        logical_run_id=logical_run_id,
        dagster_run_id=dagster_run_id,
        branch=namespace,
        tags=tags,
        source_hash=revision,
        target_hash_before=revision,
        context=TEST_CONTEXT,
    )
    assert checksum is not None
    write_wap_report(
        logical_run_id,
        status="launched",
        strategy="snapshot",
        branch=namespace,
        dagster_run_id=dagster_run_id,
        launch_tags=tags,
        launch_manifest_checksum=checksum,
        launch_source_hash=revision,
        launch_target_hash_before=revision,
        context=TEST_CONTEXT.to_dict(),
        target_branch=TEST_CONTEXT.target_ref,
    )


def _snap_run(dagster_run_id: str, logical_run_id: str, namespace: str) -> SimpleNamespace:
    return SimpleNamespace(
        run_id=dagster_run_id,
        status=dg.DagsterRunStatus.SUCCESS,
        tags={
            WAP_RUN_ID_TAG: logical_run_id,
            WAP_BRANCH_TAG: namespace,
            WAP_REF_TAG: namespace,
            WAP_PROJECT_ID_TAG: "project",
            WAP_ATTEMPT_TAG: "1",
        },
    )


# ---------------------------------------------------------------------------
# Launch path
# ---------------------------------------------------------------------------


def test_snapshot_launch_creates_candidate_namespace_binding(monkeypatch, tmp_path) -> None:
    catalog = _PromotionCatalog(revision=5)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    _snapshot_strategy(monkeypatch)
    monkeypatch.setattr(
        "phlo.orchestrators.wap.launch.configured_project_id",
        lambda: "warehouse",
    )
    monkeypatch.setattr(
        "phlo.orchestrators.wap.launch.resolve_capability",
        lambda _: SimpleNamespace(
            provider=catalog,
            support=SimpleNamespace(
                supports_refs=False, supports_promote=True, supports_snapshots=True
            ),
        ),
    )

    launch = prepare_wap_launch(logical_run_id="request-42")

    assert launch.branch == "pipeline-run-request-42"
    assert launch.strategy == "snapshot"
    assert launch.tags[WAP_REF_TAG] == "pipeline-run-request-42"
    assert launch.source_hash == "5"
    assert launch.target_hash_before == "5"
    report = json.loads(
        (tmp_path / ".phlo" / "wap-reports" / "request-42.json").read_text(encoding="utf-8")
    )
    assert report["strategy"] == "snapshot"
    assert report["branch"] == "pipeline-run-request-42"


def test_snapshot_launch_rejects_branch_only_catalog(monkeypatch) -> None:
    from phlo.exceptions import PhloConfigError

    monkeypatch.setenv("PHLO_PROJECT_PATH", "/tmp")
    _snapshot_strategy(monkeypatch)
    monkeypatch.setattr(
        "phlo.orchestrators.wap.launch.configured_project_id",
        lambda: "warehouse",
    )
    monkeypatch.setattr(
        "phlo.orchestrators.wap.launch.resolve_capability",
        lambda _: SimpleNamespace(
            provider=_BranchOnlyCatalog(),
            support=SimpleNamespace(
                supports_refs=True, supports_promote=True, supports_snapshots=False
            ),
        ),
    )

    with pytest.raises(PhloConfigError, match="snapshot"):
        prepare_wap_launch(logical_run_id="request-42")


def test_snapshot_launch_cleanup_aborts_candidates(monkeypatch, tmp_path) -> None:
    catalog = _PromotionCatalog()
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    _snapshot_strategy(monkeypatch)
    monkeypatch.setattr(
        "phlo.orchestrators.wap.launch.configured_project_id",
        lambda: "warehouse",
    )
    monkeypatch.setattr(
        "phlo.orchestrators.wap.launch.resolve_capability",
        lambda _: SimpleNamespace(
            provider=catalog,
            support=SimpleNamespace(
                supports_refs=False, supports_promote=True, supports_snapshots=True
            ),
        ),
    )

    launch = prepare_wap_launch(logical_run_id="cleanup-1")
    launch.cleanup_if_created()
    assert catalog.aborted == ["pipeline-run-cleanup-1"]


# ---------------------------------------------------------------------------
# Promotion sensor
# ---------------------------------------------------------------------------


def _promotion_sensor_env(monkeypatch, tmp_path, catalog, *, strategy="snapshot"):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    _snapshot_strategy(monkeypatch, strategy=strategy)
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._load_snapshot_promotion_catalog", lambda: catalog
    )
    monkeypatch.setattr("phlo.orchestrators.wap.promotion._all_checks_passed", lambda *a: True)
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._quality_evidence", lambda *a, **k: ("quality-id", {})
    )
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._reconcile_promoted_wap_run", lambda *a, **_k: True
    )
    return MagicMock()


def test_snapshot_promotion_advances_release_pointer_and_aborts_candidates(
    monkeypatch, tmp_path
) -> None:
    logical_run_id = "logical-snap"
    namespace = f"pipeline-run-{logical_run_id}"
    catalog = _PromotionCatalog(revision=0)
    instance = _promotion_sensor_env(monkeypatch, tmp_path, catalog)
    _write_snapshot_launch(logical_run_id, "run-snap", namespace)
    run = _snap_run("run-snap", logical_run_id, namespace)
    instance.get_runs.return_value = [run]

    context = MagicMock(instance=instance, cursor=None)
    wap_auto_promotion_sensor._raw_fn(context)

    assert catalog.promoted == [
        {
            "namespace": namespace,
            "release_id": logical_run_id,
            "expected_revision": 0,
        }
    ]
    assert catalog.aborted == [namespace]
    report = json.loads((tmp_path / ".phlo" / "wap-reports" / f"{logical_run_id}.json").read_text())
    assert report["status"] == "promoted"
    assert report["merge_state"] == "merged"
    assert report["source_deleted"] is True
    assert report["candidates"] == [{"table": "bronze.events", "snapshot_id": "101"}]
    instance.add_run_tags.assert_called_once_with("run-snap", {"phlo/wap_promoted": "true"})


def test_snapshot_promotion_quality_rejection_retains_candidates(monkeypatch, tmp_path) -> None:
    logical_run_id = "logical-snap-q"
    namespace = f"pipeline-run-{logical_run_id}"
    catalog = _PromotionCatalog()
    instance = _promotion_sensor_env(monkeypatch, tmp_path, catalog)
    monkeypatch.setattr("phlo.orchestrators.wap.promotion._all_checks_passed", lambda *a: False)
    _write_snapshot_launch(logical_run_id, "run-snap-q", namespace)
    run = _snap_run("run-snap-q", logical_run_id, namespace)
    instance.get_runs.return_value = [run]

    context = MagicMock(instance=instance, cursor=None)
    wap_auto_promotion_sensor._raw_fn(context)

    assert catalog.promoted == []
    assert catalog.aborted == []
    report = json.loads((tmp_path / ".phlo" / "wap-reports" / f"{logical_run_id}.json").read_text())
    assert report["status"] == "promotion_blocked"
    assert report["failure_reason"] == "asset_checks_failed"


def test_snapshot_promotion_refuses_revision_changed_since_launch(monkeypatch, tmp_path) -> None:
    logical_run_id = "stale-snapshot"
    namespace = f"pipeline-run-{logical_run_id}"
    catalog = _PromotionCatalog(revision=1)
    instance = _promotion_sensor_env(monkeypatch, tmp_path, catalog)
    _write_snapshot_launch(logical_run_id, "run-stale", namespace, revision="0")
    instance.get_runs.return_value = [_snap_run("run-stale", logical_run_id, namespace)]

    wap_auto_promotion_sensor._raw_fn(MagicMock(instance=instance, cursor=None))

    assert catalog.promoted == []
    assert catalog.aborted == []
    assert (
        WapEvidence(tmp_path).read_report(logical_run_id)["failure_reason"]
        == "release_pointer_conflict"
    )


def test_snapshot_promotion_exception_retains_unknown_publication(monkeypatch, tmp_path) -> None:
    logical_run_id = "logical-snap-c"
    namespace = f"pipeline-run-{logical_run_id}"
    catalog = _PromotionCatalog()

    def conflict(*, namespace, release_id, expected_revision=None, tables=None):
        raise RuntimeError("release pointer moved")

    catalog.promote_candidates = conflict
    instance = _promotion_sensor_env(monkeypatch, tmp_path, catalog)
    _write_snapshot_launch(logical_run_id, "run-snap-c", namespace)
    run = _snap_run("run-snap-c", logical_run_id, namespace)
    instance.get_runs.return_value = [run]

    context = MagicMock(instance=instance, cursor=None)
    wap_auto_promotion_sensor._raw_fn(context)

    assert catalog.aborted == []
    report = json.loads((tmp_path / ".phlo" / "wap-reports" / f"{logical_run_id}.json").read_text())
    assert report["status"] == "promotion_pending"
    assert report["merge_state"] == "merge_started"
    assert report["failure_reason"] == "release_outcome_unknown"


class _FailingCatalog(_PromotionCatalog):
    """A release pointer whose ``at``-th answer fails, before or after the work is done."""

    def __init__(self, *, at: int, after: bool) -> None:
        super().__init__()
        self.at, self.after, self.asked = at, after, 0
        self.release_id: str | None = None

    def _step(self, work):
        self.asked += 1
        if self.asked != self.at:
            return work()
        if self.after:
            work()
        raise ConnectionError(f"step {self.at}")

    def list_candidates(self, *, namespace: str) -> list[CandidateSnapshot]:
        return self._step(lambda: list(self.candidates))

    def release_revision(self) -> int:
        return self._step(lambda: self.revision)

    def resolve_release(self, *, table_name: str):
        return self._step(
            lambda: (
                self.release_id
                and SimpleNamespace(release_id=self.release_id, revision=self.revision)
            )
        )

    def promote_candidates(self, *, namespace, release_id, expected_revision=None, tables=None):
        def promote():
            assert expected_revision == self.revision
            self.release_id = release_id
            return super(_FailingCatalog, self).promote_candidates(
                namespace=namespace, release_id=release_id, expected_revision=expected_revision
            )

        return self._step(promote)

    def abort_candidates(self, *, namespace: str) -> bool:
        return self._step(
            lambda: super(_FailingCatalog, self).abort_candidates(namespace=namespace)
        )


@pytest.mark.parametrize("after", [False, True], ids=["request lost", "answer lost"])
def test_a_snapshot_is_released_once_whichever_answer_of_the_catalogue_is_lost(
    monkeypatch, tmp_path, after
) -> None:
    at = 0
    while True:
        at += 1
        logical_run_id = f"lost-{at}"
        namespace = f"pipeline-run-{logical_run_id}"
        catalog = _FailingCatalog(at=at, after=after)
        instance = _promotion_sensor_env(monkeypatch, tmp_path, catalog)
        _write_snapshot_launch(logical_run_id, f"run-{at}", namespace)
        instance.get_runs.return_value = [_snap_run(f"run-{at}", logical_run_id, namespace)]

        for _ in range(4):
            wap_auto_promotion_sensor._raw_fn(MagicMock(instance=instance, cursor=None))

        report = WapEvidence(tmp_path).read_report(logical_run_id)
        assert report["status"] == "promoted", (at, report)
        assert catalog.revision == 1, at
        assert set(catalog.aborted) == {namespace}, at
        if catalog.asked < at:
            break
    assert at > 5


def test_snapshot_run_under_branch_strategy_is_blocked(monkeypatch, tmp_path) -> None:
    logical_run_id = "logical-mixed"
    namespace = f"pipeline-run-{logical_run_id}"
    catalog = MagicMock()
    instance = _promotion_sensor_env(monkeypatch, tmp_path, catalog, strategy="branch")
    monkeypatch.setattr("phlo.orchestrators.wap.promotion._load_versioned_catalog", lambda: catalog)
    _write_snapshot_launch(logical_run_id, "run-mixed", namespace)
    run = _snap_run("run-mixed", logical_run_id, namespace)
    instance.get_runs.return_value = [run]

    context = MagicMock(instance=instance, cursor=None)
    wap_auto_promotion_sensor._raw_fn(context)

    report = json.loads((tmp_path / ".phlo" / "wap-reports" / f"{logical_run_id}.json").read_text())
    assert report["status"] == "promotion_blocked"
    # Strategy is frozen in the real launch context, so live drift is rejected
    # before choosing a promotion strategy.
    assert report["failure_reason"] == "wap_launch_context_invalid"
    catalog.merge_branch.assert_not_called()


def test_advance_snapshot_promotion_resumes_conflicted_intent_when_release_resolved(
    monkeypatch, tmp_path
) -> None:
    logical_run_id = "logical-resume"
    namespace = f"pipeline-run-{logical_run_id}"
    catalog = _PromotionCatalog()
    catalog.revision = 3  # the release pointer moved after the durable intent
    resolved = SimpleNamespace(release_id=logical_run_id, revision=3)
    catalog.resolve_release = lambda *, table_name: resolved
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    write_wap_report(
        logical_run_id,
        status="promotion_pending",
        strategy="snapshot",
        merge_state="merge_started",
        branch=namespace,
        target_hash_before="0",
    )

    advance = _advance_snapshot_promotion(
        catalog=catalog,
        run=SimpleNamespace(run_id="run-resume"),
        branch_name=namespace,
        logical_run_id=logical_run_id,
        prior_report=WapEvidence(tmp_path).read_report(logical_run_id),
        quality_decision_id="q",
        quality_metadata={},
    )

    assert advance == {
        "source_hash": "101",
        "target_hash_before": "0",
        "target_hash_after": "3",
        "source_deleted": True,
    }
    assert catalog.aborted == [namespace]
    report = WapEvidence(tmp_path).read_report(logical_run_id)
    assert report["merge_state"] == "merged"
    assert report["source_deleted"] is True
    assert report["target_hash_after"] == "3"


def test_snapshot_intent_retries_when_release_revision_is_unchanged(monkeypatch, tmp_path):
    logical_run_id = "retry-intent"
    namespace = f"pipeline-run-{logical_run_id}"
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    _write_snapshot_launch(logical_run_id, "retry-run", namespace)
    write_wap_report(
        logical_run_id,
        status="promotion_pending",
        merge_state="merge_started",
        target_hash_before="0",
    )
    catalog = _PromotionCatalog()

    result = _advance_snapshot_promotion(
        catalog=catalog,
        run=SimpleNamespace(run_id="retry-run"),
        branch_name=namespace,
        logical_run_id=logical_run_id,
        prior_report=WapEvidence(tmp_path).read_report(logical_run_id),
        quality_decision_id="q",
        quality_metadata={},
    )

    assert result is not None
    assert catalog.revision == 1
    assert catalog.aborted == [namespace]


def test_oversized_snapshot_outbox_preserves_registration_without_publishing(monkeypatch, tmp_path):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    catalog = _PromotionCatalog()
    logical_id = "large-outbox"
    namespace = f"pipeline-run-{logical_id}"
    catalog.candidates = [
        CandidateSnapshot(
            table_name=f"bronze.table_{index:05d}_{'x' * 100}",
            snapshot_id=index,
            run_id=logical_id,
            namespace=namespace,
        )
        for index in range(16000)
    ]
    launch = WapLaunch(
        logical_run_id=logical_id,
        branch=namespace,
        catalog=catalog,
        created_branch=False,
        source_hash="0",
        target_hash_before="0",
        project_id="warehouse",
        attempt=1,
        strategy="snapshot",
        context=TEST_CONTEXT,
    ).seal()
    assert launch.record_launch_result(status="launched", dagster_run_id="large-run")
    evidence = WapEvidence(tmp_path)
    path = evidence.report_path(logical_id)
    before = path.read_bytes()

    result = _advance_snapshot_promotion(
        catalog=catalog,
        run=SimpleNamespace(run_id="large-run"),
        branch_name=namespace,
        logical_run_id=logical_id,
        prior_report=evidence.read_report(logical_id),
        quality_decision_id="quality",
        quality_metadata={},
    )

    assert result is None
    assert catalog.promoted == []
    assert catalog.aborted == []
    assert catalog.revision == 0
    assert path.read_bytes() == before
    assert evidence.verify(logical_id, "large-run", launch.tags) is not None


# ---------------------------------------------------------------------------
# Candidate cleanup sensor
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("merge_unknown", [False, True])
def test_candidate_cleanup_sensor_aborts_stale_namespace(
    monkeypatch, tmp_path, merge_unknown
) -> None:
    logical_run_id = "logical-old"
    namespace = f"pipeline-run-{logical_run_id}"
    catalog = _PromotionCatalog()
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    _snapshot_strategy(monkeypatch)
    _write_snapshot_launch(logical_run_id, "run-old", namespace)
    if merge_unknown:
        assert write_wap_report(
            logical_run_id, status="promotion_pending", merge_state="merge_started"
        )
    backdated = datetime.now(UTC) - timedelta(hours=48)
    report_path = tmp_path / ".phlo" / "wap-reports" / f"{logical_run_id}.json"
    payload = json.loads(report_path.read_text())
    payload["updated_at"] = backdated.isoformat()
    report_path.write_text(json.dumps(payload))
    run = SimpleNamespace(
        run_id="run-old",
        status=dg.DagsterRunStatus.SUCCESS,
        tags={
            WAP_RUN_ID_TAG: logical_run_id,
            WAP_BRANCH_TAG: namespace,
            WAP_REF_TAG: namespace,
            WAP_PROJECT_ID_TAG: "project",
            WAP_ATTEMPT_TAG: "1",
        },
    )
    instance = MagicMock()
    instance.get_runs.return_value = [run]
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    _snapshot_strategy(monkeypatch)
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._load_snapshot_promotion_catalog", lambda: catalog
    )

    context = MagicMock(instance=instance, cursor=None)
    wap_candidate_cleanup_sensor._raw_fn(context)

    assert catalog.aborted == ([] if merge_unknown else [namespace])
    report = json.loads((tmp_path / ".phlo" / "wap-reports" / f"{logical_run_id}.json").read_text())
    if merge_unknown:
        assert report["merge_state"] == "merge_started"
        assert report.get("cleanup_state") is None
    else:
        assert report["status"] == "launched"
        assert report["cleanup_state"] == "cleanup_complete"


def test_candidate_cleanup_sensor_retains_active_run_candidates(monkeypatch, tmp_path) -> None:
    logical_run_id = "logical-active"
    namespace = f"pipeline-run-{logical_run_id}"
    catalog = _PromotionCatalog()
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    _snapshot_strategy(monkeypatch)
    _write_snapshot_launch(logical_run_id, "run-active", namespace)
    backdated = datetime.now(UTC) - timedelta(hours=48)
    report_path = tmp_path / ".phlo" / "wap-reports" / f"{logical_run_id}.json"
    payload = json.loads(report_path.read_text())
    payload["updated_at"] = backdated.isoformat()
    report_path.write_text(json.dumps(payload))
    run = SimpleNamespace(
        run_id="run-active",
        status=dg.DagsterRunStatus.STARTED,
        tags={
            WAP_RUN_ID_TAG: logical_run_id,
            WAP_BRANCH_TAG: namespace,
            WAP_REF_TAG: namespace,
            WAP_PROJECT_ID_TAG: "project",
            WAP_ATTEMPT_TAG: "1",
        },
    )
    instance = MagicMock()
    instance.get_runs.return_value = [run]
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    _snapshot_strategy(monkeypatch)
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._load_snapshot_promotion_catalog", lambda: catalog
    )

    context = MagicMock(instance=instance, cursor=None)
    wap_candidate_cleanup_sensor._raw_fn(context)

    assert catalog.aborted == []


def test_get_wap_definitions_registers_both_cleanup_sensors() -> None:
    sensors = get_wap_definitions().sensors
    assert wap_candidate_cleanup_sensor in sensors
    assert wap_branch_cleanup_sensor in sensors


def test_snapshot_promotion_waits_for_approval_of_the_exact_candidates(
    monkeypatch, tmp_path
) -> None:
    """Approval binds to the candidate snapshot IDs the release pointer would expose."""
    from phlo.wap_approval import decide

    logical_run_id = "logical-snap"
    namespace = f"pipeline-run-{logical_run_id}"
    catalog = _PromotionCatalog(revision=0)
    instance = _promotion_sensor_env(monkeypatch, tmp_path, catalog)
    monkeypatch.setattr(
        phlo.infrastructure,
        "load_wap_config",
        lambda *a, **k: WapConfig(enabled=True, strategy="snapshot", require_approval=True),
    )
    _write_snapshot_launch(logical_run_id, "run-snap", namespace)
    instance.get_runs.return_value = [_snap_run("run-snap", logical_run_id, namespace)]
    context = MagicMock(instance=instance, cursor=None)

    wap_auto_promotion_sensor._raw_fn(context)
    report = WapEvidence(tmp_path).read_report(logical_run_id)
    assert report["failure_reason"] == "approval_required"
    assert report["approval"]["candidate"] == "101"
    assert catalog.promoted == []

    decide(tmp_path, logical_run_id, decision="approved", actor="alice", expected_candidate="101")
    wap_auto_promotion_sensor._raw_fn(context)
    report = WapEvidence(tmp_path).read_report(logical_run_id)
    assert report["status"] == "promoted"
    assert report["approval"]["decided_by"] == "alice"
    assert [item["release_id"] for item in catalog.promoted] == [logical_run_id]
