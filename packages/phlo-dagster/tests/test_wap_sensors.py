"""Tests for WAP (write-audit-publish) lifecycle sensors.

Launch manifests immutably bind logical run ids to Dagster run ids via tags and
checksums, failing closed when any binding field is tampered with. Promotion
sensors require every quality check to pass before merging a WAP branch, and
terminal runs are reported but never promoted.
"""

from __future__ import annotations

import json
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import ANY, MagicMock, patch

import dagster as dg
import pytest
from phlo.hooks import HookBus
from phlo.orchestrators.wap.context import WapContext
from phlo.orchestrators.wap.launch import (
    _write_launch_manifest as _write_immutable_launch_manifest,
)
from phlo.orchestrators.wap.promotion import (
    _all_checks_passed,
    _cleanup_owned_wap_branch,
    _migrate_launch_hashes,
    _project_identity_for_run,
    _quality_check_records,
    _quality_evidence,
    _wap_branch_name,
    write_wap_report,
)
from phlo.run_evidence import SQLiteRunEvidenceStore
from phlo.run_evidence.hooks import CoreRunEvidenceHookProvider
from phlo.wap_evidence import WapEvidence

from phlo_dagster.wap_sensors import (
    DagsterWapRunStore,
    wap_auto_promotion_sensor,
    wap_branch_cleanup_sensor,
)

pytestmark = pytest.mark.usefixtures("synthetic_wap_context")
TEST_CONTEXT = WapContext("test", "main", "phlo_dagster", "a" * 64)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _write_launch_manifest(
    logical_run_id: str,
    dagster_run_id: str,
    branch: str,
    *,
    project_id: str = "project",
    attempt: int = 1,
    source_hash: str | None = None,
    target_hash_before: str | None = None,
) -> None:
    tags = {
        "phlo/run_id": logical_run_id,
        "phlo/wap_branch": branch,
        "phlo/ref": branch,
        "phlo/project_id": project_id,
        "phlo/attempt": str(attempt),
    }
    checksum = _write_immutable_launch_manifest(
        logical_run_id=logical_run_id,
        dagster_run_id=dagster_run_id,
        branch=branch,
        tags=tags,
        source_hash=source_hash,
        target_hash_before=target_hash_before,
        context=TEST_CONTEXT,
    )
    assert checksum is not None
    write_wap_report(
        logical_run_id,
        status="launched",
        branch=branch,
        dagster_run_id=dagster_run_id,
        launch_tags=tags,
        launch_manifest_checksum=checksum,
        launch_source_hash=source_hash,
        launch_target_hash_before=target_hash_before,
        context=TEST_CONTEXT.to_dict(),
        strategy=TEST_CONTEXT.strategy,
        target_branch=TEST_CONTEXT.target_ref,
    )


def test_wap_branch_name():
    assert _wap_branch_name("abc123") == "pipeline-run-abc123"


def test_wap_launch_manifest_requires_immutable_project_and_attempt_tags(monkeypatch, tmp_path):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    logical_run_id = "logical-correlation"
    dagster_run_id = "run-correlation"
    branch = _wap_branch_name(logical_run_id)
    _write_launch_manifest(
        logical_run_id,
        dagster_run_id,
        branch,
        project_id="warehouse",
        attempt=2,
    )
    run = SimpleNamespace(
        run_id=dagster_run_id,
        tags={
            "phlo/run_id": logical_run_id,
            "phlo/wap_branch": branch,
            "phlo/ref": branch,
            "phlo/project_id": "warehouse",
            "phlo/attempt": "2",
        },
    )

    assert _migrate_launch_hashes(run) is not None

    run.tags["phlo/project_id"] = "other-project"
    assert _migrate_launch_hashes(run) is None

    run.tags["phlo/project_id"] = "warehouse"
    run.tags.pop("phlo/attempt")
    assert _migrate_launch_hashes(run) is None


def test_wap_launch_manifest_uses_launch_hashes_after_lifecycle_hashes_advance(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    logical_run_id = "logical-hash-ownership"
    dagster_run_id = "run-hash-ownership"
    branch = _wap_branch_name(logical_run_id)
    _write_launch_manifest(
        logical_run_id,
        dagster_run_id,
        branch,
        source_hash="launch-h0",
        target_hash_before="main-h0",
    )
    run = SimpleNamespace(
        run_id=dagster_run_id,
        tags={
            "phlo/run_id": logical_run_id,
            "phlo/wap_branch": branch,
            "phlo/ref": branch,
            "phlo/project_id": "project",
            "phlo/attempt": "1",
        },
    )

    write_wap_report(
        logical_run_id,
        status="promotion_pending",
        source_hash="branch-h1",
        target_hash_before="main-h1",
    )

    assert _migrate_launch_hashes(run) is not None


@pytest.mark.parametrize("tamper", ["tag", "dagster_run_id", "launch_hash", "checksum"])
def test_wap_launch_manifest_fails_closed_when_immutable_binding_is_tampered(
    monkeypatch, tmp_path, tamper
):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    logical_run_id = "logical-tampered-binding"
    dagster_run_id = "run-tampered-binding"
    branch = _wap_branch_name(logical_run_id)
    _write_launch_manifest(
        logical_run_id,
        dagster_run_id,
        branch,
        source_hash="launch-h0",
        target_hash_before="main-h0",
    )
    run = SimpleNamespace(
        run_id=dagster_run_id,
        tags={
            "phlo/run_id": logical_run_id,
            "phlo/wap_branch": branch,
            "phlo/ref": branch,
            "phlo/project_id": "project",
            "phlo/attempt": "1",
        },
    )
    if tamper == "tag":
        run.tags["phlo/ref"] = "pipeline-run-other"
    elif tamper == "dagster_run_id":
        run.run_id = "different-dagster-run"
    elif tamper == "launch_hash":
        path = WapEvidence(tmp_path).report_path(logical_run_id)
        payload = json.loads(path.read_text())
        payload["launch_source_hash"] = "tampered-hash"
        path.write_text(json.dumps(payload))
    else:
        path = WapEvidence(tmp_path).report_path(logical_run_id)
        payload = json.loads(path.read_text())
        payload["launch_manifest_checksum"] = "0" * 64
        path.write_text(json.dumps(payload))

    assert _migrate_launch_hashes(run) is None


def test_wap_launch_manifest_backfills_hashes_for_existing_reports(monkeypatch, tmp_path):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    logical_run_id = "logical-legacy-binding"
    dagster_run_id = "run-legacy-binding"
    branch = _wap_branch_name(logical_run_id)
    _write_launch_manifest(
        logical_run_id,
        dagster_run_id,
        branch,
        source_hash="launch-h0",
        target_hash_before="main-h0",
    )
    write_wap_report(
        logical_run_id,
        status="promotion_pending",
        source_hash="branch-h1",
        target_hash_before="main-h1",
    )
    report_path = tmp_path / ".phlo" / "wap-reports" / f"{logical_run_id}.json"
    report = json.loads(report_path.read_text())
    report.pop("launch_source_hash")
    report.pop("launch_target_hash_before")
    report_path.write_text(json.dumps(report))
    run = SimpleNamespace(
        run_id=dagster_run_id,
        tags={
            "phlo/run_id": logical_run_id,
            "phlo/wap_branch": branch,
            "phlo/ref": branch,
            "phlo/project_id": "project",
            "phlo/attempt": "1",
        },
    )

    assert _migrate_launch_hashes(run) is not None
    migrated = json.loads(report_path.read_text())
    assert migrated["launch_source_hash"] == "launch-h0"
    assert migrated["launch_target_hash_before"] == "main-h0"


def test_wap_sensors_default_to_running() -> None:
    assert wap_auto_promotion_sensor.default_status == dg.DefaultSensorStatus.RUNNING
    assert wap_branch_cleanup_sensor.default_status == dg.DefaultSensorStatus.RUNNING


def test_write_wap_report_updates_run_json(monkeypatch, tmp_path):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))

    write_wap_report("run-1", status="branch_created", branch="pipeline-run-1")
    write_wap_report(
        "run-1",
        status="promoted",
        branch="pipeline-run-1",
        source_hash="source",
        target_hash_before="before",
        target_hash_after="after",
        merge_state="merged",
        source_deleted=True,
    )

    payload = json.loads((tmp_path / ".phlo" / "wap-reports" / "run-1.json").read_text())
    assert payload["status"] == "promoted"
    assert payload["branch"] == "pipeline-run-1"
    assert payload["target_hash_after"] == "after"
    assert payload["run_id"] == "run-1"
    assert payload["created_at"]


@pytest.mark.parametrize(
    "late_update",
    [
        {"status": "launched"},
        {"status": "promotion_failed"},
        {"merge_state": "merge_failed"},
        {"source_deleted": False},
        {"branch": "pipeline-run-other"},
        {"status": "cleanup_incomplete"},
        {"expected_version": 0, "note": "stale writer"},
    ],
)
def test_report_owner_rejects_late_writes_without_erasing_receipts(
    monkeypatch, tmp_path, late_update
):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    assert write_wap_report("guarded", status="launched", branch="pipeline-run-guarded")
    assert write_wap_report(
        "guarded", expected_version=1, status="promotion_pending", merge_state="merge_started"
    )
    assert write_wap_report(
        "guarded", expected_version=2, status="promoted", merge_state="merged", source_deleted=True
    )
    evidence = WapEvidence(tmp_path)
    before = evidence.report_path("guarded").read_bytes()
    assert not write_wap_report("guarded", **late_update)
    assert evidence.report_path("guarded").read_bytes() == before
    assert write_wap_report("guarded", status="cleanup_complete", source_deleted=True)
    report = evidence.read_report("guarded")
    assert report["status"] == "promoted"
    assert report["publication_state"] == "promoted"
    assert report["cleanup_state"] == "cleanup_complete"
    # The last write said nothing new, so it left no further version.
    assert report["version"] == 3


@pytest.mark.parametrize(
    "damage", ["oversized_update", "oversized_existing", "malformed", "unreadable"]
)
def test_report_write_failure_preserves_existing_evidence(monkeypatch, tmp_path, caplog, damage):
    from pathlib import Path

    from phlo.orchestrators.wap.launch import (
        WapLaunch,
    )

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    launch = WapLaunch(
        logical_run_id="preserved",
        branch="pipeline-run-preserved",
        catalog=None,
        created_branch=False,
        source_hash="initial",
        target_hash_before="target",
        project_id="warehouse",
        attempt=1,
        context=TEST_CONTEXT,
    ).seal()
    assert launch.record_launch_result(status="launched", dagster_run_id="physical")
    evidence = WapEvidence(tmp_path)
    path = evidence.report_path("preserved")
    if damage == "oversized_existing":
        path.write_bytes(b'{"padding":"' + b"x" * (2 * 1024 * 1024) + b'"}')
    elif damage == "malformed":
        path.write_bytes(b"{")
    before = path.read_bytes()
    snapshots = set(evidence.directory.rglob("*.json"))
    original_open = Path.open

    def open_report(self, *args, **kwargs):
        if damage == "unreadable" and self == path and args == ("rb",):
            raise PermissionError("cannot read existing evidence")
        return original_open(self, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", open_report)
        updates = {"padding": "é" * 400000} if damage == "oversized_update" else {}
        assert not write_wap_report("preserved", status="promotion_pending", **updates)
    assert path.read_bytes() == before
    assert set(evidence.directory.rglob("*.json")) == snapshots
    if damage == "oversized_update":
        assert evidence.verify("preserved", "physical", launch.tags) is not None
    else:
        assert "wap_report_update_refused" in caplog.text


def test_promoted_wap_report_replaces_failure_only_outcome_fields(monkeypatch, tmp_path):
    """A successful retry cannot retain a previous terminal failure reason."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    logical_run_id = "run-retried"
    launch_manifest_checksum = "a" * 64

    assert write_wap_report(
        logical_run_id,
        status="promotion_blocked",
        failure_reason="asset_checks_failed",
        branch="pipeline-run-retried",
        source_hash="source-hash",
        target_hash_before="target-before",
        launch_manifest_checksum=launch_manifest_checksum,
    )
    assert write_wap_report(
        logical_run_id,
        status="promoted",
        target_hash_after="target-after",
        merge_state="merged",
        source_deleted=True,
    )

    report = WapEvidence(tmp_path).read_report(logical_run_id)

    assert report is not None
    assert report["status"] == "promoted"
    assert "failure_reason" not in report
    assert report["run_id"] == logical_run_id
    assert report["branch"] == "pipeline-run-retried"
    assert report["launch_manifest_checksum"] == launch_manifest_checksum
    assert report["source_hash"] == "source-hash"
    assert report["target_hash_before"] == "target-before"
    assert report["target_hash_after"] == "target-after"


def test_read_wap_report_treats_null_failure_reason_as_absent(monkeypatch, tmp_path):
    """Older reports with a null failure reason match the current absent-field contract."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    report_path = tmp_path / ".phlo" / "wap-reports" / "run-null-reason.json"
    report_path.parent.mkdir(parents=True)
    report_path.write_text(
        json.dumps({"run_id": "run-null-reason", "status": "promoted", "failure_reason": None}),
        encoding="utf-8",
    )

    report = WapEvidence(tmp_path).read_report("run-null-reason")

    assert report is not None
    assert "failure_reason" not in report


def test_write_wap_report_keeps_identity_fields_and_ignores_write_failure(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))

    write_wap_report(
        "run-1",
        schema_version="wrong",
        updated_at="wrong",
        status="branch_created",
    )

    payload = json.loads((tmp_path / ".phlo" / "wap-reports" / "run-1.json").read_text())
    assert payload["run_id"] == "run-1"
    assert payload["schema_version"] == "phlo.wap_report.v2"
    assert payload["updated_at"] != "wrong"

    def raise_write_error(*args, **kwargs):
        raise OSError("disk unavailable")

    monkeypatch.setattr("pathlib.Path.write_text", raise_write_error)
    write_wap_report("run-2", status="branch_created")


# ---------------------------------------------------------------------------
# _all_checks_passed
# ---------------------------------------------------------------------------


class _FakeCheckEvaluation:
    def __init__(
        self,
        passed: bool,
        severity: str | None = None,
        blocking: bool | None = None,
    ):
        self.passed = passed
        if severity is not None:
            self.severity = severity
        if blocking is not None:
            self.blocking = blocking


class _FakeEvent:
    def __init__(self, passed: bool, severity: str | None = None, blocking: bool | None = None):
        self.asset_check_evaluation = _FakeCheckEvaluation(passed, severity, blocking)


class _FakeRecord:
    def __init__(self, passed: bool, severity: str | None = None, blocking: bool | None = None):
        self.event_log_entry = _FakeEvent(passed, severity, blocking)


def test_all_checks_passed_no_events():
    """No check events means nothing failed — returns True."""
    instance = MagicMock()
    instance.get_records_for_run.return_value = MagicMock(records=[])
    assert _all_checks_passed(DagsterWapRunStore(instance), "run-1") is True


def test_all_checks_passed_one_fails():
    """A single failing check returns False."""
    instance = MagicMock()
    instance.get_records_for_run.return_value = MagicMock(
        records=[
            _FakeRecord(passed=True),
            _FakeRecord(passed=False),
        ]
    )
    assert _all_checks_passed(DagsterWapRunStore(instance), "run-1") is False


def test_all_checks_passed_warn_failure_is_not_gating():
    """A failed WARN-severity check never blocks WAP promotion."""
    instance = MagicMock()
    instance.get_records_for_run.return_value = MagicMock(
        records=[
            _FakeRecord(passed=True),
            _FakeRecord(passed=False, severity="WARN"),
        ]
    )
    assert _all_checks_passed(DagsterWapRunStore(instance), "run-1") is True


# ---------------------------------------------------------------------------
# NessieResource.create_branch / merge_branch
# ---------------------------------------------------------------------------


class TestNessieResourceBranchOps:
    """Unit tests for NessieResource create_branch and merge_branch."""

    def _make_resource(self):
        from phlo_nessie.resource import NessieResource

        return NessieResource(base_url="http://localhost:19120")

    @patch("phlo_nessie.resource.requests")
    def test_create_branch_success(self, mock_requests):
        """create_branch returns hash on success."""
        nessie = self._make_resource()

        # get_branch_hash for source
        mock_get = MagicMock()
        mock_get.status_code = 200
        mock_get.json.return_value = {"hash": "abc123"}

        # create_branch POST
        mock_post = MagicMock()
        mock_post.status_code = 200
        mock_post.json.return_value = {"hash": "def456"}

        mock_requests.get.return_value = mock_get
        mock_requests.post.return_value = mock_post

        result = nessie.create_branch("pipeline-run-1", from_ref="main")
        assert result == "def456"
        mock_requests.post.assert_called_once()

    @patch("phlo_nessie.resource.requests")
    def test_create_branch_source_missing(self, mock_requests):
        """create_branch returns None when source ref doesn't exist."""
        nessie = self._make_resource()

        mock_get = MagicMock()
        mock_get.status_code = 404
        mock_get.json.return_value = {}
        mock_requests.get.return_value = mock_get

        result = nessie.create_branch("pipeline-run-1", from_ref="nonexistent")
        assert result is None

    @patch("phlo_nessie.resource.requests")
    def test_merge_branch_success(self, mock_requests):
        """merge_branch returns True on success."""
        nessie = self._make_resource()

        source_get = MagicMock()
        source_get.status_code = 200
        source_get.json.return_value = {"hash": "source-hash"}

        target_get = MagicMock()
        target_get.status_code = 200
        target_get.json.return_value = {"hash": "main-hash"}

        mock_post = MagicMock()
        mock_post.status_code = 200

        mock_requests.get.side_effect = [source_get, target_get]
        mock_requests.post.return_value = mock_post

        result = nessie.merge_branch(source="pipeline-run-1", target="main")
        assert result is True
        merge_url = mock_requests.post.call_args.args[0]
        assert merge_url.endswith("/api/v2/trees/main@main-hash/history/merge")
        assert mock_requests.post.call_args.kwargs["json"]["fromHash"] == "source-hash"
        assert "params" not in mock_requests.post.call_args.kwargs

    @patch("phlo_nessie.resource.requests")
    def test_merge_branch_conflict(self, mock_requests):
        """merge_branch returns False on conflict."""
        nessie = self._make_resource()

        source_get = MagicMock()
        source_get.status_code = 200
        source_get.json.return_value = {"hash": "source-hash"}

        target_get = MagicMock()
        target_get.status_code = 200
        target_get.json.return_value = {"hash": "main-hash"}

        mock_post = MagicMock()
        mock_post.status_code = 409

        mock_requests.get.side_effect = [source_get, target_get]
        mock_requests.post.return_value = mock_post

        result = nessie.merge_branch(source="pipeline-run-1", target="main")
        assert result is False
        merge_url = mock_requests.post.call_args.args[0]
        assert merge_url.endswith("/api/v2/trees/main@main-hash/history/merge")
        assert mock_requests.post.call_args.kwargs["json"]["fromHash"] == "source-hash"
        assert "params" not in mock_requests.post.call_args.kwargs

    @patch("phlo_nessie.resource.requests")
    def test_delete_branch_uses_branch_endpoint(self, mock_requests):
        """delete_branch uses the Nessie branch delete endpoint."""
        nessie = self._make_resource()

        branch_get = MagicMock()
        branch_get.status_code = 200
        branch_get.json.return_value = {"hash": "branch-hash"}

        delete_response = MagicMock()
        delete_response.status_code = 204

        mock_requests.get.return_value = branch_get
        mock_requests.delete.return_value = delete_response

        result = nessie.delete_branch("pipeline-run-1")

        assert result is True
        first_delete = mock_requests.delete.call_args_list[0]
        assert first_delete.args[0].endswith("/api/v1/trees/branch/pipeline-run-1")
        assert first_delete.kwargs["params"] == {"expectedHash": "branch-hash"}
        # A publication whose answer was lost leaves its scratch branch; it goes too.
        scratch_delete = mock_requests.delete.call_args_list[1]
        assert scratch_delete.args[0].endswith("/api/v1/trees/branch/phlo-publish-pipeline-run-1")


# ---------------------------------------------------------------------------
# get_wap_definitions
# ---------------------------------------------------------------------------


def test_get_wap_definitions_only_registers_post_run_sensors():
    """Ordinary runs cannot acquire a WAP branch after they have started."""
    from phlo_dagster.wap_sensors import (
        get_wap_definitions,
    )

    defs = get_wap_definitions()
    sensors = list(defs.sensors or [])
    sensor_names = {s.name for s in sensors}
    assert sensor_names == {
        "wap_auto_promotion_sensor",
        "wap_branch_cleanup_sensor",
        "wap_candidate_cleanup_sensor",
    }


def test_wap_auto_promotion_sensor_uses_updated_after_filter():
    """Promotion sensor should scan by updated timestamp, not creation timestamp."""
    instance = MagicMock()
    instance.get_runs.return_value = []
    context = MagicMock()
    context.instance = instance
    context.cursor = None

    with patch(
        "phlo.orchestrators.wap.promotion._load_versioned_catalog", return_value=MagicMock()
    ):
        wap_auto_promotion_sensor._raw_fn(context)

    filters = instance.get_runs.call_args.kwargs["filters"]
    assert filters.updated_after is not None
    assert filters.created_after is None
    context.update_cursor.assert_called_once()


def _register_wap_contributions() -> None:
    """Register the ADR-frozen blessed contributions so WAP composition is available."""
    from phlo.capabilities import register_capability
    from phlo.capabilities.specs import EvidenceProfileContributionSpec
    from phlo.run_evidence.profiles import EvidenceProfileContribution
    from phlo.run_evidence.reconciliation import RequiredEvidenceStage

    for contribution_id, stage, provider in [
        ("dlt.ingest", "ingest", "dlt"),
        ("dbt.transform", "transform", "dbt"),
        ("pandera.check", "check", "pandera"),
        ("iceberg.snapshot", "publish", "iceberg"),
        ("nessie.catalog", "publish", "nessie"),
        ("dagster.terminal", "lineage", "dagster"),
    ]:
        contribution = EvidenceProfileContribution(
            contribution_id=contribution_id,
            provider=provider,
            profile_id="wap",
            profile_version="1",
            stages=(RequiredEvidenceStage(stage_type=stage, provider=provider),),
        )
        register_capability(
            "evidence_profile_contribution",
            EvidenceProfileContributionSpec(name=contribution_id, provider=contribution),
        )


@pytest.mark.parametrize(
    "checkpoint_failure", [None, "merge_receipt", "cleanup", "aged_pending", "observation"]
)
def test_wap_successful_promotion_uses_recorded_check_event_identity(
    monkeypatch, tmp_path, checkpoint_failure
):
    """A passing run promotion references its durable aggregate quality result."""
    _register_wap_contributions()
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    dagster_run_id = "run-promote"
    logical_run_id = "logical-promote"
    branch = _wap_branch_name(logical_run_id)
    _write_launch_manifest(
        logical_run_id,
        dagster_run_id,
        branch,
        project_id="project-promote",
        target_hash_before="target-before",
    )

    row_counts = tmp_path / ".phlo" / "state" / "row-counts"
    (row_counts / branch).mkdir(parents=True)
    (row_counts / branch / "raw.orders.json").write_text('{"rows": 120}')

    check_record = SimpleNamespace(
        storage_id=42,
        event_log_entry=SimpleNamespace(
            asset_check_evaluation=SimpleNamespace(passed=True),
        ),
    )
    instance = MagicMock()
    instance.get_runs.return_value = [
        SimpleNamespace(
            run_id=dagster_run_id,
            tags={
                "phlo/wap_branch": branch,
                "phlo/run_id": logical_run_id,
                "phlo/ref": branch,
                "phlo/project_id": "project-promote",
                "phlo/attempt": "1",
            },
        )
    ]
    instance.get_records_for_run.return_value = SimpleNamespace(records=[check_record])
    catalog = MagicMock()
    catalog.get_branch_hash.side_effect = lambda ref: (
        ("target-after" if catalog.merge_branch.called else "target-before")
        if ref == "main"
        else "source-before"
    )
    catalog.merge_branch.return_value = True
    catalog.delete_branch.return_value = True
    context = MagicMock()
    context.instance = instance
    context.cursor = None
    context.evaluation_time = datetime.now(UTC)

    store = SQLiteRunEvidenceStore(":memory:")
    bus = HookBus()
    bus.register_provider(CoreRunEvidenceHookProvider(store), plugin_name="test")
    monkeypatch.setattr("phlo.orchestrators.wap.promotion.get_hook_bus", lambda: bus)
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion.default_run_evidence_store", lambda: nullcontext(store)
    )
    monkeypatch.setattr("phlo.run_evidence.emit.get_hook_bus", lambda: bus)
    monkeypatch.setattr("phlo.orchestrators.wap.promotion._load_versioned_catalog", lambda: catalog)
    query_catalog_manager = MagicMock()
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._load_ref_query_catalog_manager",
        lambda: query_catalog_manager,
    )
    reconciler = MagicMock()
    reconciler_class = MagicMock(return_value=reconciler)
    monkeypatch.setattr("phlo.orchestrators.wap.promotion.RunReconciler", reconciler_class)

    if checkpoint_failure == "merge_receipt":

        def fail_merge_receipt(logical_run_id, **updates):
            if updates.get("merge_state") == "merged":
                return False
            return write_wap_report(logical_run_id, **updates)

        monkeypatch.setattr("phlo.orchestrators.wap.promotion.write_wap_report", fail_merge_receipt)
    elif checkpoint_failure in {"cleanup", "aged_pending"}:
        catalog.delete_branch.side_effect = [False, True]
    elif checkpoint_failure == "observation":
        from phlo.orchestrators.wap import promotion as wap_sensors

        emit = wap_sensors._emit_wap_observation
        failed = False

        def emit_after_recovery(**kwargs):
            nonlocal failed
            if not failed:
                failed = True
                raise RuntimeError("evidence sink unavailable")
            return emit(**kwargs)

        monkeypatch.setattr(wap_sensors, "_emit_wap_observation", emit_after_recovery)
        instance.add_run_tags.side_effect = lambda _id, tags: instance.get_runs.return_value[
            0
        ].tags.update(tags)

    wap_auto_promotion_sensor._raw_fn(context)
    if checkpoint_failure in {"aged_pending", "observation"}:
        pending_run = instance.get_runs.return_value[0]
        # Recent-run discovery no longer contains this publication. Only its
        # durable pending receipt can bring it back on a subsequent tick.
        instance.get_runs.side_effect = lambda *, filters: (
            [pending_run] if filters.run_ids == [dagster_run_id] else []
        )
        context.cursor = (datetime.now(UTC) + timedelta(hours=2)).isoformat()
    if checkpoint_failure:
        wap_auto_promotion_sensor._raw_fn(context)
    if checkpoint_failure == "merge_receipt":
        # The catalog acknowledged the merge but its durable receipt was lost.
        # A subsequent tick must preserve the branch and avoid a second merge.
        catalog.merge_branch.assert_called_once_with(
            source=branch,
            target="main",
            message=None,
            expected_target_hash="target-before",
            expected_source_hash="source-before",
            commit_meta=ANY,
        )
        catalog.delete_branch.assert_not_called()
        query_catalog_manager.drop_ref_query_catalog.assert_not_called()
        report = WapEvidence(tmp_path).read_report(logical_run_id)
        assert report["status"] == "promotion_pending"
        assert report["merge_state"] == "merge_started"
        assert report["failure_reason"] == "merge_outcome_unknown"
        instance.add_run_tags.assert_not_called()
        return

    catalog.merge_branch.assert_called_once_with(
        source=branch,
        target="main",
        message=None,
        expected_target_hash="target-before",
        expected_source_hash="source-before",
        commit_meta=ANY,
    )
    expected_cleanup_attempts = 2 if checkpoint_failure in {"cleanup", "aged_pending"} else 1
    assert query_catalog_manager.drop_ref_query_catalog.call_count == expected_cleanup_attempts
    query_catalog_manager.drop_ref_query_catalog.assert_called_with(branch)
    assert catalog.delete_branch.call_count == expected_cleanup_attempts
    catalog.delete_branch.assert_called_with(branch, expected_hash="source-before")
    manifest = json.loads(
        (tmp_path / ".phlo" / "wap-reports" / f"{logical_run_id}.json").read_text()
    )
    assert manifest["status"] == "promoted"
    assert [folder.name for folder in row_counts.iterdir()] == ["main"]
    assert (row_counts / "main" / "raw.orders.json").read_text() == '{"rows": 120}'
    instance.add_run_tags.assert_called_once_with(dagster_run_id, {"phlo/wap_promoted": "true"})
    assert not (tmp_path / ".phlo" / "wap-reports" / f"{dagster_run_id}.json").exists()
    quality_rows = store.list_quality_results("project-promote", logical_run_id, attempt=1)
    assert len(quality_rows) == 1
    quality_id = quality_rows[0]["quality_result_id"]
    assert quality_rows[0]["check_id"] == "wap.aggregate"
    assert quality_rows[0]["passed"] is True
    assert any(
        row["merge_outcome"] == "promoted" and row["quality_decision_id"] == quality_id
        for row in store.list_catalog_changes("project-promote", logical_run_id, attempt=1)
    )
    run = store.get_run("project-promote", logical_run_id)
    assert run is not None
    assert run["status"] == "success"
    assert run["finished_at"] is not None
    reconciler.reconcile.assert_called_with("project-promote", dagster_run_id, ANY)


@pytest.mark.parametrize(
    ("dagster_status", "report_status", "failure_reason"),
    [
        (dg.DagsterRunStatus.FAILURE, "failed", "dagster_run_failed"),
        (dg.DagsterRunStatus.CANCELED, "cancelled", "dagster_run_cancelled"),
    ],
)
def test_wap_terminal_run_is_reported_and_not_promoted(
    monkeypatch,
    tmp_path,
    dagster_status,
    report_status,
    failure_reason,
):
    """Failed and cancelled runs retain audit refs until cleanup retention expires."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    logical_run_id = "logical-failed"
    dagster_run_id = "run-failed"
    branch = _wap_branch_name(logical_run_id)
    _write_launch_manifest(logical_run_id, dagster_run_id, branch)
    run = SimpleNamespace(
        run_id=dagster_run_id,
        status=dagster_status,
        tags={
            "phlo/run_id": logical_run_id,
            "phlo/wap_branch": branch,
            "phlo/ref": branch,
            "phlo/project_id": "project",
            "phlo/attempt": "1",
        },
    )
    instance = MagicMock()
    instance.get_runs.return_value = [run]
    catalog = MagicMock()
    query_catalog_manager = MagicMock()
    monkeypatch.setattr("phlo.orchestrators.wap.promotion._load_versioned_catalog", lambda: catalog)
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._load_ref_query_catalog_manager",
        lambda: query_catalog_manager,
    )
    context = MagicMock(instance=instance, cursor=None)

    wap_auto_promotion_sensor._raw_fn(context)

    report = json.loads((tmp_path / ".phlo" / "wap-reports" / f"{logical_run_id}.json").read_text())
    assert report["status"] == report_status
    assert report["failure_reason"] == failure_reason
    assert report["dagster_run_id"] == dagster_run_id
    catalog.merge_branch.assert_not_called()
    # The branch stays for audit; the run's query catalog goes with the run
    # (issue 1610), and can be recreated on demand.
    query_catalog_manager.drop_ref_query_catalog.assert_called_with(branch)
    catalog.delete_branch.assert_not_called()


def test_wap_quality_rejection_retains_branch_and_drops_query_catalog(monkeypatch, tmp_path):
    """A rejected quality decision retains the WAP ref for audit, not its catalogue."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    run_id = "run-rejected"
    branch = _wap_branch_name(run_id)
    _write_launch_manifest(run_id, run_id, branch, project_id="project-rejected")
    run = SimpleNamespace(
        run_id=run_id,
        tags={
            "phlo/wap_branch": branch,
            "phlo/run_id": run_id,
            "phlo/ref": branch,
            "phlo/project_id": "project-rejected",
            "phlo/attempt": "1",
        },
    )
    instance = MagicMock()
    instance.get_runs.return_value = [run]
    instance.get_records_for_run.return_value = SimpleNamespace(records=[_FakeRecord(passed=False)])
    catalog = MagicMock()
    query_catalog_manager = MagicMock()
    monkeypatch.setattr("phlo.orchestrators.wap.promotion._load_versioned_catalog", lambda: catalog)
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._load_ref_query_catalog_manager",
        lambda: query_catalog_manager,
    )
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._quality_evidence",
        lambda *_args, **_kwargs: ("quality-rejected", {}),
    )
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._emit_wap_observation", lambda **_kwargs: None
    )
    context = MagicMock(instance=instance, cursor=None)

    wap_auto_promotion_sensor._raw_fn(context)

    catalog.merge_branch.assert_not_called()
    query_catalog_manager.drop_ref_query_catalog.assert_called_once_with(branch)
    catalog.delete_branch.assert_not_called()
    payload = json.loads((tmp_path / ".phlo" / "wap-reports" / f"{run_id}.json").read_text())
    assert payload["status"] == "promotion_blocked"
    assert payload["failure_reason"] == "asset_checks_failed"


def test_wap_promotion_rejects_mutated_ref_tag(monkeypatch, tmp_path):
    """A run may promote only the exact branch recorded before GraphQL submission."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    logical_run_id = "logical-mutated"
    dagster_run_id = "run-mutated"
    branch = _wap_branch_name(logical_run_id)
    _write_launch_manifest(logical_run_id, dagster_run_id, branch)
    run = SimpleNamespace(
        run_id=dagster_run_id,
        tags={
            "phlo/run_id": logical_run_id,
            "phlo/wap_branch": branch,
            "phlo/ref": "pipeline-run-other",
        },
    )
    instance = MagicMock()
    instance.get_runs.return_value = [run]
    catalog = MagicMock()
    monkeypatch.setattr("phlo.orchestrators.wap.promotion._load_versioned_catalog", lambda: catalog)
    context = MagicMock(instance=instance, cursor=None)

    wap_auto_promotion_sensor._raw_fn(context)

    catalog.merge_branch.assert_not_called()
    report = json.loads((tmp_path / ".phlo" / "wap-reports" / f"{logical_run_id}.json").read_text())
    assert report["failure_reason"] == "launch_manifest_or_immutable_tags_invalid"


def test_wap_cleanup_keeps_branch_when_query_catalog_cleanup_fails(monkeypatch, tmp_path):
    """A manager failure does not report or perform completed branch cleanup."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    run_id = "run-catalog-failure"
    branch = _wap_branch_name(run_id)
    _write_launch_manifest(
        run_id,
        run_id,
        branch,
        project_id="project-catalog-failure",
        target_hash_before="target-before",
    )
    run = SimpleNamespace(
        run_id=run_id,
        tags={
            "phlo/wap_branch": branch,
            "phlo/run_id": run_id,
            "phlo/ref": branch,
            "phlo/project_id": "project-catalog-failure",
            "phlo/attempt": "1",
        },
    )
    check_record = SimpleNamespace(
        storage_id=1,
        event_log_entry=SimpleNamespace(asset_check_evaluation=SimpleNamespace(passed=True)),
    )
    instance = MagicMock()
    instance.get_runs.return_value = [run]
    instance.get_records_for_run.return_value = SimpleNamespace(records=[check_record])
    catalog = MagicMock()
    catalog.get_branch_hash.side_effect = lambda ref: "target-before" if ref == "main" else "source"
    catalog.merge_branch.return_value = True
    query_catalog_manager = MagicMock()
    query_catalog_manager.drop_ref_query_catalog.side_effect = RuntimeError("catalogue unavailable")
    monkeypatch.setattr("phlo.orchestrators.wap.promotion._load_versioned_catalog", lambda: catalog)
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._load_ref_query_catalog_manager",
        lambda: query_catalog_manager,
    )
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._quality_evidence",
        lambda *_args, **_kwargs: ("quality-passed", {}),
    )
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._reconcile_promoted_wap_run", lambda *_args, **_k: True
    )
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._emit_wap_observation", lambda **_kwargs: None
    )
    context = MagicMock(instance=instance, cursor=None)

    wap_auto_promotion_sensor._raw_fn(context)

    catalog.merge_branch.assert_called_once_with(
        source=branch,
        target="main",
        message=None,
        expected_target_hash="target-before",
        expected_source_hash="source",
        commit_meta=ANY,
    )
    catalog.delete_branch.assert_not_called()
    payload = json.loads((tmp_path / ".phlo" / "wap-reports" / f"{run_id}.json").read_text())
    assert payload["source_deleted"] is False


class _ViewRebindingCatalogManager:
    """Query catalogue manager whose engine names run catalogues in view definitions."""

    def __init__(self, failures: int = 0) -> None:
        self.failures = failures
        self.rebinds: list[tuple[str, str]] = []
        self.dropped: list[str] = []

    def provision_ref_query_catalog(self, ref: str) -> str:
        return f"iceberg_{ref}"

    def drop_ref_query_catalog(self, ref: str) -> None:
        self.dropped.append(ref)

    def rebind_published_views(self, ref: str, target_ref: str) -> list[str]:
        self.rebinds.append((ref, target_ref))
        if self.failures:
            self.failures -= 1
            raise RuntimeError("trino unavailable")
        return ["raw.stg_events"]


def test_published_views_are_rebound_to_main_before_the_run_catalog_is_dropped(
    monkeypatch, tmp_path
):
    """Views built in a run read main after publication, retried until they do."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    run_id = "run-views"
    branch = _wap_branch_name(run_id)
    _write_launch_manifest(
        run_id, run_id, branch, project_id="project-views", target_hash_before="target-before"
    )
    run = SimpleNamespace(
        run_id=run_id,
        tags={
            "phlo/wap_branch": branch,
            "phlo/run_id": run_id,
            "phlo/ref": branch,
            "phlo/project_id": "project-views",
            "phlo/attempt": "1",
        },
    )
    instance = MagicMock()
    instance.get_runs.return_value = [run]
    instance.get_records_for_run.return_value = SimpleNamespace(records=[_FakeRecord(passed=True)])
    merged = {"done": False}

    def branch_hash(ref: str) -> str:
        if ref == "main":
            return "source" if merged["done"] else "target-before"
        return "source"

    def merge_branch(**_kwargs) -> bool:
        merged["done"] = True
        return True

    catalog = MagicMock()
    catalog.get_branch_hash.side_effect = branch_hash
    catalog.merge_branch.side_effect = merge_branch
    catalog.delete_branch.return_value = True
    manager = _ViewRebindingCatalogManager(failures=1)
    monkeypatch.setattr("phlo.orchestrators.wap.promotion._load_versioned_catalog", lambda: catalog)
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._load_ref_query_catalog_manager", lambda: manager
    )
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._quality_evidence",
        lambda *_args, **_kwargs: ("quality-passed", {}),
    )
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._reconcile_promoted_wap_run", lambda *_args, **_k: True
    )
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._emit_wap_observation", lambda **_kwargs: None
    )
    report_path = tmp_path / ".phlo" / "wap-reports" / f"{run_id}.json"
    context = MagicMock(instance=instance, cursor=None)

    wap_auto_promotion_sensor._raw_fn(context)

    # The merge landed but the views still read the run catalog: keep it.
    catalog.merge_branch.assert_called_once()
    assert manager.dropped == []
    catalog.delete_branch.assert_not_called()
    payload = json.loads(report_path.read_text())
    assert payload["merge_state"] == "merged"
    assert "views_rebound" not in payload

    wap_auto_promotion_sensor._raw_fn(context)

    catalog.merge_branch.assert_called_once()
    assert manager.rebinds == [(branch, "main"), (branch, "main")]
    assert manager.dropped == [branch]
    catalog.delete_branch.assert_called_once_with(branch, expected_hash="source")
    payload = json.loads(report_path.read_text())
    assert payload["views_rebound"] == ["raw.stg_events"]
    assert payload["source_deleted"] is True
    assert payload["status"] == "promoted"


def test_wap_cleanup_rejects_unowned_ref_without_calling_either_provider():
    catalog = MagicMock()
    query_catalog_manager = MagicMock()

    assert _cleanup_owned_wap_branch(catalog, "pipeline-legacy", query_catalog_manager) is False

    query_catalog_manager.drop_ref_query_catalog.assert_not_called()
    catalog.delete_branch.assert_not_called()


def test_wap_cleanup_without_query_catalog_manager_keeps_nessie_only_behavior():
    catalog = MagicMock()
    catalog.delete_branch.return_value = True

    assert _cleanup_owned_wap_branch(catalog, "pipeline-run-compatibility", None) is True

    catalog.delete_branch.assert_called_once_with("pipeline-run-compatibility")


def test_wap_quality_evidence_ignores_forged_report_ids_when_checks_unavailable(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    run_id = "run-forged-quality"
    write_wap_report(
        run_id,
        status="branch_created",
        quality_result_id="not-a-quality-decision",
        quality_decision_id="also-forged",
        artifact_id="not-a-quality-decision",
    )
    instance = MagicMock()
    instance.get_records_for_run.side_effect = RuntimeError("event log unavailable")

    quality_id, metadata = _quality_evidence(
        run_id, DagsterWapRunStore(instance), project_id="project-quality", attempt=1
    )

    assert quality_id is None
    assert metadata["quality_evidence"]["status"] == "unavailable"
    assert metadata["quality_evidence"]["identifier_source"] is None


@pytest.mark.parametrize("report", ["[]", '"not-a-report"'])
def test_wap_quality_evidence_ignores_non_mapping_reports(monkeypatch, tmp_path, report):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    run_id = "run-non-mapping-quality"
    report_path = tmp_path / ".phlo" / "wap-reports" / f"{run_id}.json"
    report_path.parent.mkdir(parents=True)
    report_path.write_text(report)
    instance = SimpleNamespace(
        get_records_for_run=lambda *_args, **_kwargs: SimpleNamespace(
            records=[
                SimpleNamespace(
                    storage_id=1,
                    event_log_entry=SimpleNamespace(
                        asset_check_evaluation=SimpleNamespace(passed=False)
                    ),
                )
            ]
        )
    )
    store = SQLiteRunEvidenceStore(":memory:")
    bus = HookBus()
    bus.register_provider(CoreRunEvidenceHookProvider(store), plugin_name="test")
    monkeypatch.setattr("phlo.orchestrators.wap.promotion.get_hook_bus", lambda: bus)
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion.default_run_evidence_store", lambda: nullcontext(store)
    )

    quality_id, metadata = _quality_evidence(
        run_id, DagsterWapRunStore(instance), project_id="project-quality", attempt=1
    )

    results = store.list_quality_results("project-quality", run_id, attempt=1)
    assert quality_id == results[0]["quality_result_id"]
    assert metadata["quality_evidence"]["status"] == "observed"


def test_wap_quality_evidence_rejects_report_with_wrong_run_id(monkeypatch, tmp_path):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    run_id = "run-quality"
    report_path = tmp_path / ".phlo" / "wap-reports" / f"{run_id}.json"
    report_path.parent.mkdir(parents=True)
    report_path.write_text(json.dumps({"run_id": "different-run"}))
    instance = MagicMock()

    quality_id, metadata = _quality_evidence(
        run_id, DagsterWapRunStore(instance), project_id="project-quality", attempt=1
    )

    assert quality_id is None
    assert metadata["quality_evidence"]["status"] == "unavailable"
    instance.get_records_for_run.assert_not_called()


def test_wap_quality_evidence_persists_decision_without_a_preexisting_report(monkeypatch, tmp_path):
    """Launches have Dagster check records before the sensor writes its WAP report."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    dagster_run_id = "dagster-run"
    logical_run_id = "logical-run"
    instance = SimpleNamespace(
        get_records_for_run=lambda *_args, **_kwargs: SimpleNamespace(
            records=[
                SimpleNamespace(
                    storage_id=1,
                    event_log_entry=SimpleNamespace(
                        asset_check_evaluation=SimpleNamespace(passed=False)
                    ),
                )
            ]
        )
    )
    store = SQLiteRunEvidenceStore(":memory:")
    bus = HookBus()
    bus.register_provider(CoreRunEvidenceHookProvider(store), plugin_name="test")
    monkeypatch.setattr("phlo.orchestrators.wap.promotion.get_hook_bus", lambda: bus)
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion.default_run_evidence_store", lambda: nullcontext(store)
    )

    quality_id, metadata = _quality_evidence(
        dagster_run_id,
        DagsterWapRunStore(instance),
        project_id="project-quality",
        attempt=1,
        evidence_run_id=logical_run_id,
    )

    results = store.list_quality_results("project-quality", logical_run_id, attempt=1)
    assert quality_id == results[0]["quality_result_id"]
    assert results[0]["check_id"] == "wap.aggregate"
    assert results[0]["passed"] == 0
    assert metadata["quality_evidence"]["status"] == "observed"
    assert metadata["quality_evidence"]["uri"] is None
    assert metadata["quality_evidence"]["checksum"] is None


@pytest.mark.parametrize("retry_target", ["main-h1", "unrelated-main-h2"])
def test_wap_merge_failure_preserves_successful_dagster_run_status(
    monkeypatch, tmp_path, retry_target
):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    run_id = "run-merge-failure"
    branch = _wap_branch_name(run_id)
    _write_launch_manifest(
        run_id,
        run_id,
        branch,
        project_id="project-merge-failure",
        source_hash="launch-h0",
        target_hash_before="main-h1",
    )
    run = SimpleNamespace(
        run_id=run_id,
        tags={
            "phlo/wap_branch": branch,
            "phlo/run_id": run_id,
            "phlo/ref": branch,
            "phlo/project_id": "project-merge-failure",
            "phlo/attempt": "1",
        },
    )
    check_record = SimpleNamespace(
        storage_id=91,
        event_log_entry=SimpleNamespace(
            asset_check_evaluation=SimpleNamespace(passed=True),
        ),
    )
    instance = MagicMock()
    instance.get_runs.return_value = [run]
    instance.get_records_for_run.return_value = SimpleNamespace(records=[check_record])
    catalog = MagicMock()
    catalog.get_branch_hash.side_effect = [
        "branch-h1",
        "main-h1",
        "branch-h1",
        retry_target,
        "branch-h1",
        retry_target,
    ]
    catalog.merge_branch.return_value = False
    store = SQLiteRunEvidenceStore(":memory:")
    bus = HookBus()
    bus.register_provider(CoreRunEvidenceHookProvider(store), plugin_name="test")
    monkeypatch.setattr("phlo.orchestrators.wap.promotion.get_hook_bus", lambda: bus)
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion.default_run_evidence_store", lambda: nullcontext(store)
    )
    monkeypatch.setattr("phlo.run_evidence.emit.get_hook_bus", lambda: bus)
    monkeypatch.setattr("phlo.orchestrators.wap.promotion._load_versioned_catalog", lambda: catalog)
    context = MagicMock(instance=instance, cursor=None, evaluation_time=datetime.now(UTC))

    wap_auto_promotion_sensor._raw_fn(context)
    # It is tried again on the next pass, so nobody who waits is told it failed.
    assert WapEvidence(tmp_path).read_report(run_id)["status"] == "promotion_pending"
    wap_auto_promotion_sensor._raw_fn(context)
    wap_auto_promotion_sensor._raw_fn(context)

    run_row = store.get_run("project-merge-failure", run_id)
    assert run_row is not None
    assert run_row["status"] == "success"
    assert run_row["finished_at"] is not None
    assert (
        store.list_catalog_changes("project-merge-failure", run_id, attempt=1)[0]["merge_outcome"]
        == "failed"
    )
    assert catalog.merge_branch.call_count == (3 if retry_target == "main-h1" else 1)
    catalog.delete_branch.assert_not_called()
    report = json.loads((tmp_path / ".phlo" / "wap-reports" / f"{run_id}.json").read_text())
    assert report["status"] == (
        "promotion_failed" if retry_target == "main-h1" else "promotion_blocked"
    )
    assert report["merge_state"] == "merge_failed"
    assert report["source_hash"] == "branch-h1"
    assert report["launch_source_hash"] == "launch-h0"


@pytest.mark.parametrize(
    ("tags", "configured", "expected_project", "expected_error"),
    [
        ({}, "configured-project", "configured-project", None),
        (
            {"phlo/project_id": "configured-project"},
            "configured-project",
            "configured-project",
            None,
        ),
        ({"phlo/project_id": "tag-project"}, "configured-project", None, "project_conflict"),
        ({}, None, None, "project_missing"),
    ],
)
def test_wap_project_identity_requires_authoritative_agreement(
    monkeypatch, tags, configured, expected_project, expected_error
):
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion.configured_project_id",
        lambda: configured,
    )
    run = SimpleNamespace(run_id="run-project", tags=tags)

    identity = _project_identity_for_run(run)

    assert identity.project_id == expected_project
    assert identity.error == expected_error


def test_wap_cleanup_uses_authoritative_terminated_run_status(monkeypatch, tmp_path):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    logical_run_id = "logical-cleanup"
    branch_name = _wap_branch_name(logical_run_id)
    branch = SimpleNamespace(
        name=branch_name,
        created_at=datetime.now(UTC) - timedelta(hours=25),
        hash="branch-hash",
    )
    dagster_run = SimpleNamespace(
        run_id="run-cleanup",
        status=dg.DagsterRunStatus.SUCCESS,
        tags={
            "phlo/run_id": logical_run_id,
            "phlo/wap_branch": branch_name,
            "phlo/ref": branch_name,
            "phlo/project_id": "project-cleanup",
            "phlo/attempt": "2",
        },
    )
    _write_launch_manifest(
        logical_run_id, dagster_run.run_id, branch_name, project_id="project-cleanup", attempt=2
    )
    write_wap_report(
        logical_run_id, status="promotion_blocked", failure_reason="asset_checks_failed"
    )
    instance = MagicMock()
    instance.get_runs.return_value = [dagster_run]
    catalog = MagicMock()
    catalog.list_branches.return_value = [branch]
    catalog.delete_branch.return_value = True
    query_catalog_manager = MagicMock()
    observations: list[dict[str, Any]] = []
    monkeypatch.setattr("phlo.orchestrators.wap.promotion._load_versioned_catalog", lambda: catalog)
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._load_ref_query_catalog_manager",
        lambda: query_catalog_manager,
    )
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._emit_wap_observation",
        lambda **kwargs: observations.append(kwargs),
    )
    context = MagicMock(instance=instance)

    wap_branch_cleanup_sensor._raw_fn(context)

    instance.get_runs.assert_called_once_with(
        filters=dg.RunsFilter(tags={"phlo/run_id": logical_run_id})
    )
    query_catalog_manager.drop_ref_query_catalog.assert_called_once_with(branch_name)
    catalog.delete_branch.assert_called_once_with(branch_name)
    assert observations[0]["run_status"] == "success"
    assert observations[0]["run"].tags["phlo/project_id"] == "project-cleanup"


def test_wap_cleanup_records_uncorrelated_gap_without_authoritative_status(monkeypatch, tmp_path):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    branch_name = _wap_branch_name("run-cleanup-unknown")
    branch = SimpleNamespace(
        name=branch_name,
        created_at=datetime.now(UTC) - timedelta(hours=25),
        hash="branch-hash",
    )
    instance = MagicMock()
    instance.get_runs.return_value = []
    catalog = MagicMock()
    catalog.list_branches.return_value = [branch]
    catalog.delete_branch.return_value = True
    gaps: list[dict[str, object]] = []
    monkeypatch.setattr("phlo.orchestrators.wap.promotion._load_versioned_catalog", lambda: catalog)
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._record_uncorrelated_gap",
        lambda *args, **kwargs: gaps.append(kwargs),
    )
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._emit_wap_observation",
        lambda **kwargs: pytest.fail("unknown cleanup must not emit correlated evidence"),
    )
    context = MagicMock(instance=instance)

    wap_branch_cleanup_sensor._raw_fn(context)

    assert gaps[0]["missing"] == ["run_status"]
    assert gaps[0]["reason"] == "cleanup_no_exact_tagged_run"


# ---------------------------------------------------------------------------
# Logical-run-tag correlation cleanup sensor tests (issue #625)
# ---------------------------------------------------------------------------


def _cleanup_branch(logical_run_id: str, *, hours_old: int = 25) -> SimpleNamespace:
    return SimpleNamespace(
        name=_wap_branch_name(logical_run_id),
        created_at=datetime.now(UTC) - timedelta(hours=hours_old),
        hash="branch-hash",
    )


def _cleanup_run(
    logical_run_id: str,
    physical_run_id: str,
    branch_name: str,
    *,
    status: object = dg.DagsterRunStatus.SUCCESS,
    project_id: str = "project-cleanup",
    attempt: str = "1",
    extra_tags: dict[str, str] | None = None,
) -> SimpleNamespace:
    tags = {
        "phlo/run_id": logical_run_id,
        "phlo/wap_branch": branch_name,
        "phlo/ref": branch_name,
        "phlo/project_id": project_id,
        "phlo/attempt": attempt,
    }
    if extra_tags:
        tags.update(extra_tags)
    _write_launch_manifest(
        logical_run_id, physical_run_id, branch_name, project_id=project_id, attempt=int(attempt)
    )
    return SimpleNamespace(run_id=physical_run_id, status=status, tags=tags)


def _patch_cleanup_sensor(monkeypatch, catalog, query_catalog_manager, instance):
    monkeypatch.setattr("phlo.orchestrators.wap.promotion._load_versioned_catalog", lambda: catalog)
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._load_ref_query_catalog_manager",
        lambda: query_catalog_manager,
    )
    monkeypatch.setattr("phlo.orchestrators.wap.promotion._emit_wap_observation", lambda **_k: None)
    return MagicMock(instance=instance)


def test_wap_cleanup_deletes_branch_when_exact_tagged_run_is_terminal(monkeypatch, tmp_path):
    """AC 1: distinct logical/physical IDs, terminal run → branch deleted."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    logical_run_id = "logical-1"
    physical_run_id = "dagster-abc"
    branch_name = _wap_branch_name(logical_run_id)
    branch = _cleanup_branch(logical_run_id)
    run = _cleanup_run(logical_run_id, physical_run_id, branch_name)
    write_wap_report(
        logical_run_id, status="promotion_blocked", failure_reason="asset_checks_failed"
    )
    instance = MagicMock()
    instance.get_runs.return_value = [run]
    catalog = MagicMock()
    catalog.list_branches.return_value = [branch]
    catalog.delete_branch.return_value = True
    query_catalog_manager = MagicMock()
    context = _patch_cleanup_sensor(monkeypatch, catalog, query_catalog_manager, instance)

    wap_branch_cleanup_sensor._raw_fn(context)

    instance.get_runs.assert_called_once_with(
        filters=dg.RunsFilter(tags={"phlo/run_id": logical_run_id})
    )
    query_catalog_manager.drop_ref_query_catalog.assert_called_once_with(branch_name)
    catalog.delete_branch.assert_called_once_with(branch_name)


def test_wap_cleanup_retains_branch_while_exact_tagged_run_is_active(monkeypatch, tmp_path):
    """AC 2: the exact tagged run exists but is not terminal → retain + gap."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    logical_run_id = "logical-active"
    physical_run_id = "dagster-running"
    branch_name = _wap_branch_name(logical_run_id)
    branch = _cleanup_branch(logical_run_id)
    run = _cleanup_run(
        logical_run_id,
        physical_run_id,
        branch_name,
        status=dg.DagsterRunStatus.STARTED,
    )
    instance = MagicMock()
    instance.get_runs.return_value = [run]
    catalog = MagicMock()
    catalog.list_branches.return_value = [branch]
    query_catalog_manager = MagicMock()
    gaps: list[dict[str, object]] = []
    monkeypatch.setattr("phlo.orchestrators.wap.promotion._load_versioned_catalog", lambda: catalog)
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._load_ref_query_catalog_manager",
        lambda: query_catalog_manager,
    )
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._record_uncorrelated_gap",
        lambda *a, **kw: gaps.append(kw),
    )
    context = MagicMock(instance=instance)

    wap_branch_cleanup_sensor._raw_fn(context)

    query_catalog_manager.drop_ref_query_catalog.assert_not_called()
    catalog.delete_branch.assert_not_called()
    assert gaps[0]["reason"] == "cleanup_run_active"
    assert gaps[0]["missing"] == ["run_status"]


def test_wap_cleanup_retains_prefixed_branch_when_run_lacks_exact_wap_branch_tag(
    monkeypatch, tmp_path
):
    """AC 3: a terminal run's physical ID matches the suffix but the WAP branch
    tag does not match the candidate branch → no exact match → retain + gap."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    logical_run_id = "logical-mismatch"
    branch = _cleanup_branch(logical_run_id)
    # Run carries the logical ID tag but points at a *different* WAP branch.
    run = SimpleNamespace(
        run_id="dagster-physical",
        status=dg.DagsterRunStatus.SUCCESS,
        tags={
            "phlo/run_id": logical_run_id,
            "phlo/wap_branch": "pipeline-run-some-other-branch",
            "phlo/project_id": "project-cleanup",
            "phlo/attempt": "1",
        },
    )
    instance = MagicMock()
    instance.get_runs.return_value = [run]
    catalog = MagicMock()
    catalog.list_branches.return_value = [branch]
    query_catalog_manager = MagicMock()
    gaps: list[dict[str, object]] = []
    monkeypatch.setattr("phlo.orchestrators.wap.promotion._load_versioned_catalog", lambda: catalog)
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._load_ref_query_catalog_manager",
        lambda: query_catalog_manager,
    )
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._record_uncorrelated_gap",
        lambda *a, **kw: gaps.append(kw),
    )
    context = MagicMock(instance=instance)

    wap_branch_cleanup_sensor._raw_fn(context)

    query_catalog_manager.drop_ref_query_catalog.assert_not_called()
    catalog.delete_branch.assert_not_called()
    assert gaps[0]["reason"] == "cleanup_no_exact_tagged_run"


@pytest.mark.parametrize(
    ("project_a", "project_b", "expected_reason", "expected_missing"),
    [
        (None, None, "cleanup_ambiguous_tagged_runs", ["run_status"]),
        ("project-a", "project-b", "cleanup_correlation_conflict", ["project_id", "attempt"]),
    ],
    ids=["ambiguous-tagged-runs", "correlation-conflict"],
)
def test_wap_cleanup_retains_branch_and_records_gap(
    monkeypatch, tmp_path, project_a, project_b, expected_reason, expected_missing
):
    """Exact-tagged runs that cannot be resolved to one run retain the branch.

    AC 6 covers agreement on correlation but ambiguity over the run; AC 4 covers
    disagreement on project correlation. Both record a gap and delete nothing.
    """
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    logical_run_id = f"logical-{expected_reason}"
    branch_name = _wap_branch_name(logical_run_id)
    branch = _cleanup_branch(logical_run_id)

    def _project_args(project_id):
        return {} if project_id is None else {"project_id": project_id}

    run_a = _cleanup_run(logical_run_id, "dagster-a", branch_name, **_project_args(project_a))
    run_b = _cleanup_run(logical_run_id, "dagster-b", branch_name, **_project_args(project_b))
    # Neither is the run that the launch registered, which would decide.
    run_a.run_id = "dagster-c"
    instance = MagicMock()
    instance.get_runs.return_value = [run_a, run_b]
    catalog = MagicMock()
    catalog.list_branches.return_value = [branch]
    query_catalog_manager = MagicMock()
    gaps: list[dict[str, object]] = []
    monkeypatch.setattr("phlo.orchestrators.wap.promotion._load_versioned_catalog", lambda: catalog)
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._load_ref_query_catalog_manager",
        lambda: query_catalog_manager,
    )
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._record_uncorrelated_gap",
        lambda *a, **kw: gaps.append(kw),
    )
    context = MagicMock(instance=instance)

    wap_branch_cleanup_sensor._raw_fn(context)

    query_catalog_manager.drop_ref_query_catalog.assert_not_called()
    catalog.delete_branch.assert_not_called()
    assert gaps[0]["reason"] == expected_reason
    assert gaps[0]["missing"] == expected_missing


def test_wap_cleanup_deletes_query_catalog_before_branch(monkeypatch, tmp_path):
    """AC 5: query-catalog cleanup completes before branch deletion."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    logical_run_id = "logical-order"
    physical_run_id = "dagster-order"
    branch_name = _wap_branch_name(logical_run_id)
    branch = _cleanup_branch(logical_run_id)
    run = _cleanup_run(logical_run_id, physical_run_id, branch_name)
    write_wap_report(
        logical_run_id, status="promotion_blocked", failure_reason="asset_checks_failed"
    )
    instance = MagicMock()
    instance.get_runs.return_value = [run]
    catalog = MagicMock()
    catalog.list_branches.return_value = [branch]
    catalog.delete_branch.return_value = True
    query_catalog_manager = MagicMock()
    call_order: list[str] = []
    query_catalog_manager.drop_ref_query_catalog.side_effect = lambda *_a, **_k: call_order.append(
        "query_catalog"
    )
    catalog.delete_branch.side_effect = lambda *_a, **_k: call_order.append("branch")
    context = _patch_cleanup_sensor(monkeypatch, catalog, query_catalog_manager, instance)

    wap_branch_cleanup_sensor._raw_fn(context)

    query_catalog_manager.drop_ref_query_catalog.assert_called_once_with(branch_name)
    catalog.delete_branch.assert_called_once_with(branch_name)
    assert call_order == ["query_catalog", "branch"]


@pytest.mark.parametrize(
    ("passed", "expected_passed", "expected_failed"),
    [([True, False], 0, ["dagster-quality:2"]), ([True, True], 1, [])],
)
def test_quality_evidence_uses_decision_correct_aggregate(
    monkeypatch, tmp_path, passed, expected_passed, expected_failed
):
    """Mixed and all-pass checks bind to the aggregate decision, never a first check."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    run_id = "run-quality-aggregate"
    write_wap_report(run_id, status="branch_created")
    records = [
        SimpleNamespace(
            storage_id=index,
            event_log_entry=SimpleNamespace(
                asset_check_evaluation=SimpleNamespace(passed=check_passed)
            ),
        )
        for index, check_passed in enumerate(passed, start=1)
    ]
    instance = SimpleNamespace(
        get_records_for_run=lambda *_args, **_kwargs: SimpleNamespace(records=records)
    )
    store = SQLiteRunEvidenceStore(":memory:")
    bus = HookBus()
    bus.register_provider(CoreRunEvidenceHookProvider(store), plugin_name="test")
    monkeypatch.setattr("phlo.orchestrators.wap.promotion.get_hook_bus", lambda: bus)
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion.default_run_evidence_store", lambda: nullcontext(store)
    )

    quality_id, metadata = _quality_evidence(
        run_id,
        DagsterWapRunStore(instance),
        project_id="project-quality",
        attempt=2,
    )

    result = store.list_quality_results("project-quality", run_id, attempt=2)[0]
    assert quality_id == result["quality_result_id"]
    assert result["check_id"] == "wap.aggregate"
    assert result["passed"] == expected_passed
    assert metadata["quality_evidence"]["failed_check_ids"] == expected_failed


def test_persist_aggregate_quality_decision_allows_empty_checks(monkeypatch, tmp_path) -> None:
    """Check-free runs must still produce a durable decision via _quality_evidence.

    Exercises the full _quality_evidence path (report read + check records +
    aggregate persistence) against an empty check list, matching how Sling
    replications reach the promotion sensor.
    """
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    run_id = "run-empty-checks"
    write_wap_report(run_id, status="branch_created")

    instance = MagicMock()
    instance.get_records_for_run.return_value = MagicMock(records=[])

    store = SQLiteRunEvidenceStore(":memory:")
    bus = HookBus()
    bus.register_provider(CoreRunEvidenceHookProvider(store), plugin_name="test")
    monkeypatch.setattr("phlo.orchestrators.wap.promotion.get_hook_bus", lambda: bus)
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion.default_run_evidence_store", lambda: nullcontext(store)
    )

    quality_id, metadata = _quality_evidence(
        run_id,
        DagsterWapRunStore(instance),
        project_id="p",
        attempt=1,
        evidence_run_id=run_id,
    )

    assert quality_id is not None, "empty checks must produce durable evidence"
    row = store.list_quality_results("p", run_id, attempt=1)[0]
    assert quality_id == row["quality_result_id"]
    assert row["check_id"] == "wap.aggregate"
    assert row["passed"] is True
    assert metadata["quality_evidence"]["decision"] == "passed"
    assert metadata["quality_evidence"]["failed_check_ids"] == []


def test_persist_aggregate_quality_decision_reflects_failures(monkeypatch, tmp_path) -> None:
    """Failed checks produce a durable failed decision via _quality_evidence."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    run_id = "run-failed-checks"
    write_wap_report(run_id, status="branch_created")

    records = [
        SimpleNamespace(
            storage_id=storage_id,
            event_log_entry=SimpleNamespace(
                asset_check_evaluation=SimpleNamespace(
                    passed=check_passed,
                    severity="error",
                )
            ),
        )
        for storage_id, check_passed in [(1, True), (2, False)]
    ]

    instance = MagicMock()
    instance.get_records_for_run.return_value = MagicMock(records=records)

    from phlo.orchestrators.wap.promotion import (
        _quality_check_records,
        _quality_evidence,
    )

    checks = _quality_check_records(DagsterWapRunStore(instance), run_id)
    assert checks is not None
    assert len(checks) == 2

    store = SQLiteRunEvidenceStore(":memory:")
    bus = HookBus()
    bus.register_provider(CoreRunEvidenceHookProvider(store), plugin_name="test")
    monkeypatch.setattr("phlo.orchestrators.wap.promotion.get_hook_bus", lambda: bus)
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion.default_run_evidence_store", lambda: nullcontext(store)
    )

    quality_id, metadata = _quality_evidence(
        run_id,
        DagsterWapRunStore(instance),
        project_id="p",
        attempt=1,
        evidence_run_id=run_id,
    )

    assert quality_id is not None
    row = store.list_quality_results("p", run_id, attempt=1)[0]
    assert quality_id == row["quality_result_id"]
    assert row["passed"] is False
    assert row["severity"] == "error"
    assert metadata["quality_evidence"]["decision"] == "rejected"
    assert metadata["quality_evidence"]["failed_check_ids"]


def test_persist_aggregate_quality_decision_warn_only_passes_with_warnings(
    monkeypatch, tmp_path
) -> None:
    """WARN-only failures pass the aggregate as passed_with_warnings."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    run_id = "run-warn-only"
    write_wap_report(run_id, status="branch_created")

    records = [
        SimpleNamespace(
            storage_id=storage_id,
            event_log_entry=SimpleNamespace(
                asset_check_evaluation=SimpleNamespace(
                    passed=check_passed,
                    severity=severity,
                    blocking=False,
                )
            ),
        )
        for storage_id, check_passed, severity in [(1, True, "warn"), (2, False, "warn")]
    ]

    instance = MagicMock()
    instance.get_records_for_run.return_value = MagicMock(records=records)

    from phlo.orchestrators.wap.promotion import (
        _quality_check_records,
        _quality_evidence,
    )

    checks = _quality_check_records(DagsterWapRunStore(instance), run_id)
    assert checks is not None
    assert checks[1]["severity"] == "warn"
    assert checks[1]["blocking"] is False

    store = SQLiteRunEvidenceStore(":memory:")
    bus = HookBus()
    bus.register_provider(CoreRunEvidenceHookProvider(store), plugin_name="test")
    monkeypatch.setattr("phlo.orchestrators.wap.promotion.get_hook_bus", lambda: bus)
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion.default_run_evidence_store", lambda: nullcontext(store)
    )

    quality_id, metadata = _quality_evidence(
        run_id,
        DagsterWapRunStore(instance),
        project_id="p",
        attempt=1,
        evidence_run_id=run_id,
    )

    result = store.list_quality_results("p", run_id, attempt=1)[0]
    assert quality_id == result["quality_result_id"]
    assert result["passed"] is True
    assert result["severity"] == "warn"
    evidence = metadata["quality_evidence"]
    assert evidence["decision"] == "passed_with_warnings"
    assert evidence["failed_check_ids"] == []
    assert len(evidence["warned_check_ids"]) == 1


def test_persist_aggregate_quality_decision_mixed_severity_rejects(monkeypatch, tmp_path) -> None:
    """Any ERROR failure rejects the aggregate even alongside WARN failures."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    run_id = "run-mixed-severity"
    write_wap_report(run_id, status="branch_created")

    records = [
        SimpleNamespace(
            storage_id=storage_id,
            event_log_entry=SimpleNamespace(
                asset_check_evaluation=SimpleNamespace(
                    passed=check_passed,
                    severity=severity,
                    blocking=True,
                )
            ),
        )
        for storage_id, check_passed, severity in [
            (1, False, "error"),
            (2, False, "warn"),
            (3, True, "warn"),
        ]
    ]

    instance = MagicMock()
    instance.get_records_for_run.return_value = MagicMock(records=records)

    from phlo.orchestrators.wap.promotion import (
        _quality_evidence,
    )

    store = SQLiteRunEvidenceStore(":memory:")
    bus = HookBus()
    bus.register_provider(CoreRunEvidenceHookProvider(store), plugin_name="test")
    monkeypatch.setattr("phlo.orchestrators.wap.promotion.get_hook_bus", lambda: bus)
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion.default_run_evidence_store", lambda: nullcontext(store)
    )

    quality_id, metadata = _quality_evidence(
        run_id,
        DagsterWapRunStore(instance),
        project_id="p",
        attempt=1,
        evidence_run_id=run_id,
    )

    result = store.list_quality_results("p", run_id, attempt=1)[0]
    assert result["passed"] is False
    assert result["severity"] == "error"
    evidence = metadata["quality_evidence"]
    assert evidence["decision"] == "rejected"
    assert len(evidence["failed_check_ids"]) == 1
    assert len(evidence["warned_check_ids"]) == 1


def test_all_checks_passed_dagster_severity_enum_is_normalized():
    """Real Dagster severity enums normalize before the warn comparison.

    Regression: str(AssetCheckSeverity.WARN) is 'AssetCheckSeverity.WARN',
    which never equals 'warn' and silently re-gated WARN failures.
    """
    import dagster as dg

    instance = MagicMock()
    instance.get_records_for_run.return_value = MagicMock(
        records=[
            _FakeRecord(passed=True),
            _FakeRecord(passed=False, severity=dg.AssetCheckSeverity.WARN),
        ]
    )
    assert _all_checks_passed(DagsterWapRunStore(instance), "run-1") is True


def test_quality_check_records_normalizes_severity_enum():
    """_quality_check_records stores plain lowercase severity labels."""
    import dagster as dg

    instance = MagicMock()
    instance.get_records_for_run.return_value = MagicMock(
        records=[
            _FakeRecord(passed=False, severity=dg.AssetCheckSeverity.WARN),
        ]
    )
    checks = _quality_check_records(DagsterWapRunStore(instance), "run-1")
    assert checks[0]["severity"] == "warn"


@pytest.mark.parametrize("target_hash", ["main-after"])
def test_wap_unacknowledged_merge_retains_branch_without_replay(monkeypatch, tmp_path, target_hash):
    """Unrelated target commits do not prove an intent completed or failed."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    run_id = "run-ambiguous-merge"
    branch = _wap_branch_name(run_id)
    _write_launch_manifest(run_id, run_id, branch)
    write_wap_report(
        run_id,
        status="promotion_pending",
        merge_state="merge_started",
        source_hash="source-head",
        target_hash_before="main-before",
    )
    run = SimpleNamespace(
        run_id=run_id,
        tags={
            "phlo/wap_branch": branch,
            "phlo/run_id": run_id,
            "phlo/ref": branch,
            "phlo/project_id": "project",
            "phlo/attempt": "1",
        },
    )
    instance = MagicMock()
    instance.get_runs.return_value = [run]
    instance.get_records_for_run.return_value = SimpleNamespace(
        records=[
            SimpleNamespace(
                storage_id=42,
                event_log_entry=SimpleNamespace(
                    asset_check_evaluation=SimpleNamespace(passed=True),
                ),
            ),
        ]
    )
    catalog = MagicMock()
    catalog.get_branch_hash.side_effect = lambda ref: (
        target_hash if ref == "main" else "source-head"
    )
    manager = MagicMock()
    monkeypatch.setattr("phlo.orchestrators.wap.promotion._load_versioned_catalog", lambda: catalog)
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._load_ref_query_catalog_manager", lambda: manager
    )
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._quality_evidence", lambda *a, **k: ("quality-id", {})
    )
    context = MagicMock(instance=instance, cursor=None, evaluation_time=datetime.now(UTC))

    wap_auto_promotion_sensor._raw_fn(context)
    wap_auto_promotion_sensor._raw_fn(context)

    report = WapEvidence(tmp_path).read_report(run_id)
    assert report["status"] == "promotion_pending"
    assert report["merge_state"] == "merge_started"
    assert report["failure_reason"] == "merge_outcome_unknown"
    assert report["source_hash"] == "source-head"
    assert report["target_hash_before"] == "main-before"
    catalog.merge_branch.assert_not_called()
    catalog.delete_branch.assert_not_called()
    manager.drop_ref_query_catalog.assert_not_called()
    instance.add_run_tags.assert_not_called()


def test_wap_cleanup_retains_unacknowledged_merge_past_retention(monkeypatch, tmp_path):
    """A terminal Dagster run does not prove that catalogue publication completed."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    logical_run_id = "logical-ambiguous-cleanup"
    branch = _cleanup_branch(logical_run_id)
    run = _cleanup_run(logical_run_id, "physical-run", branch.name)
    write_wap_report(
        logical_run_id,
        status="promotion_pending",
        merge_state="merge_started",
        branch=branch.name,
        failure_reason="merge_outcome_unknown",
    )
    instance = MagicMock()
    instance.get_runs.return_value = [run]
    catalog = MagicMock()
    catalog.list_branches.return_value = [branch]
    manager = MagicMock()
    context = _patch_cleanup_sensor(monkeypatch, catalog, manager, instance)

    wap_branch_cleanup_sensor._raw_fn(context)

    catalog.delete_branch.assert_not_called()
    manager.drop_ref_query_catalog.assert_not_called()
    report = WapEvidence(tmp_path).read_report(logical_run_id)
    assert report["status"] == "promotion_pending"
    assert report["merge_state"] == "merge_started"


def _transform_contribution(contribution_id: str, provider: str):
    from phlo.run_evidence.profiles import EvidenceProfileContribution
    from phlo.run_evidence.reconciliation import RequiredEvidenceStage

    return EvidenceProfileContribution(
        contribution_id=contribution_id,
        provider=provider,
        profile_id="wap",
        profile_version="1",
        stages=(RequiredEvidenceStage(stage_type="transform", provider=provider),),
    )


def test_wap_transform_contribution_follows_the_engine_the_run_used() -> None:
    """dbt and phlo-transform projects each need only their own transform evidence."""
    from phlo.orchestrators.wap.promotion import wap_run_contributions

    contributions = [
        _transform_contribution("dbt.transform", "dbt"),
        _transform_contribution("phlo-transform.transform", "transform"),
    ]

    def required(*used: str) -> tuple[str, ...]:
        return wap_run_contributions(
            "dagster", catalog_provider=None, used_providers=used, contributions=contributions
        )

    assert "phlo-transform.transform" in required("transform")
    assert "dbt.transform" not in required("transform")
    assert "dbt.transform" in required("dbt")
    assert "phlo-transform.transform" not in required("dbt")
    assert not {"dbt.transform", "phlo-transform.transform"} & set(required("dlt"))


def test_discard_request_deletes_a_failed_runs_branch_on_the_next_tick(monkeypatch, tmp_path):
    """``phlo wap discard`` deletes an ended, unpublished run's branch without retention."""
    from phlo.wap_discard import DiscardError, WapDiscards, request_discard

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    logical_run_id = "logical-discard"
    branch = _wap_branch_name(logical_run_id)
    _write_launch_manifest(logical_run_id, "run-discard", branch)
    run = SimpleNamespace(
        run_id="run-discard",
        status=dg.DagsterRunStatus.FAILURE,
        tags={
            "phlo/run_id": logical_run_id,
            "phlo/wap_branch": branch,
            "phlo/ref": branch,
            "phlo/project_id": "project",
            "phlo/attempt": "1",
        },
    )
    instance = MagicMock()
    instance.get_runs.return_value = [run]
    catalog = MagicMock()
    catalog.delete_branch.return_value = True
    manager = MagicMock()
    monkeypatch.setattr("phlo.orchestrators.wap.promotion._load_versioned_catalog", lambda: catalog)
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._load_ref_query_catalog_manager", lambda: manager
    )
    context = MagicMock(instance=instance, cursor=None)

    with pytest.raises(DiscardError, match="No such WAP run"):
        request_discard(tmp_path, "logical-unknown", actor="local:me")
    wap_auto_promotion_sensor._raw_fn(context)
    catalog.delete_branch.assert_not_called()

    request_discard(tmp_path, logical_run_id, actor="local:me", reason="bad extract")
    wap_auto_promotion_sensor._raw_fn(context)

    catalog.delete_branch.assert_called_once_with(branch)
    manager.drop_ref_query_catalog.assert_called_with(branch)
    report = json.loads((tmp_path / ".phlo" / "wap-reports" / f"{logical_run_id}.json").read_text())
    assert report["status"] == "failed"
    assert report["cleanup_state"] == "cleanup_complete"
    assert report["discarded_by"] == "local:me"
    assert report["discard_reason"] == "bad extract"
    assert WapDiscards(tmp_path).requested() == []
    with pytest.raises(DiscardError, match="already gone"):
        request_discard(tmp_path, logical_run_id, actor="local:me")


def test_a_launch_that_never_staged_anything_cannot_be_discarded(monkeypatch, tmp_path):
    from phlo.wap_discard import DiscardError, WapDiscards, request_discard

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    write_wap_report("request-failed", status="launch_rejected", failure_reason="launch_failed")
    with pytest.raises(DiscardError, match="never wrote to a private copy"):
        request_discard(tmp_path, "request-failed", actor="local:me")
    # A request recorded before this refusal existed must not stop the tick.
    discards = WapDiscards(tmp_path)
    discards.record("request-failed", actor="local:me", reason=None)
    assert discards.requested() == ["request-failed"]
    instance = MagicMock()
    instance.get_runs.return_value = []
    _promotion_tick(monkeypatch, instance, MagicMock())
    assert discards.requested() == []


def test_discard_waits_for_a_run_still_going_and_refuses_published_runs(monkeypatch, tmp_path):
    """A re-execution still running keeps the branch; a published run is never discarded."""
    from phlo.wap_discard import DiscardError, WapDiscards, discard_refusal, request_discard

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    logical_run_id = "logical-busy"
    branch = _wap_branch_name(logical_run_id)
    _write_launch_manifest(logical_run_id, "run-busy", branch)
    write_wap_report(logical_run_id, status="failed", failure_reason="dagster_run_failure")
    request_discard(tmp_path, logical_run_id, actor="local:me")
    again = SimpleNamespace(
        run_id="run-busy-2",
        status=dg.DagsterRunStatus.STARTED,
        tags={"phlo/run_id": logical_run_id, "phlo/wap_branch": branch},
    )
    instance = MagicMock()
    instance.get_runs.return_value = [again]
    catalog = MagicMock()
    monkeypatch.setattr("phlo.orchestrators.wap.promotion._load_versioned_catalog", lambda: catalog)
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._load_ref_query_catalog_manager", lambda: MagicMock()
    )

    wap_auto_promotion_sensor._raw_fn(MagicMock(instance=instance, cursor=None))

    catalog.delete_branch.assert_not_called()
    assert WapDiscards(tmp_path).requested() == [logical_run_id]
    assert discard_refusal({"status": "promoted", "merge_state": "merged"}) is not None
    assert discard_refusal({"status": "failed", "merge_state": "merge_started"}) is not None
    assert discard_refusal(
        {"status": "promotion_blocked", "failure_reason": "catalog_hash_unavailable"}
    )
    # Held for good: the target moved on in the same tables, so it can never publish.
    assert (
        discard_refusal(
            {"status": "promotion_blocked", "failure_reason": "target_hash_drift", "branch": "b"}
        )
        is None
    )
    assert discard_refusal({"status": "launch_rejected", "branch": "b"}) is None
    assert (
        discard_refusal(
            {"status": "promotion_blocked", "failure_reason": "asset_checks_failed", "branch": "b"}
        )
        is None
    )
    with pytest.raises(DiscardError, match="still going"):
        write_wap_report("logical-held", status="launched")
        request_discard(tmp_path, "logical-held", actor="local:me")


def test_failure_reason_names_the_orchestrator_that_ran_the_run(monkeypatch, tmp_path):
    """An Airflow run that failed is not reported as a Dagster failure."""
    from phlo.orchestrators.wap import promotion

    class AirflowLikeStore(DagsterWapRunStore):
        orchestrator = "airflow"

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    logical_run_id = "logical-airflow"
    branch = _wap_branch_name(logical_run_id)
    _write_launch_manifest(logical_run_id, "run-airflow", branch)
    run = SimpleNamespace(
        run_id="run-airflow",
        status=dg.DagsterRunStatus.FAILURE,
        tags={
            "phlo/run_id": logical_run_id,
            "phlo/wap_branch": branch,
            "phlo/ref": branch,
            "phlo/project_id": "project",
            "phlo/attempt": "1",
        },
    )
    instance = MagicMock()
    instance.get_runs.return_value = [run]
    monkeypatch.setattr(promotion, "_load_versioned_catalog", MagicMock)
    monkeypatch.setattr(promotion, "_load_ref_query_catalog_manager", MagicMock)
    monkeypatch.setattr(promotion, "_check_wap_run_context", lambda *_args: True)

    promotion.promote_wap_runs(
        AirflowLikeStore(instance), cursor=None, approval_policy=promotion.approval_policy(None)
    )

    report = json.loads((tmp_path / ".phlo" / "wap-reports" / f"{logical_run_id}.json").read_text())
    assert report["failure_reason"] == "airflow_run_failed"


def test_a_published_run_whose_evidence_never_reconciles_still_settles(monkeypatch, tmp_path):
    """Reconciliation that keeps failing must not leave a published run pending for good."""
    from phlo.orchestrators.wap.promotion import RECONCILIATION_ATTEMPTS

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    run_id = "run-reconcile-failure"
    branch = _wap_branch_name(run_id)
    _write_launch_manifest(
        run_id, run_id, branch, project_id="project-reconcile", target_hash_before="target-before"
    )
    run = SimpleNamespace(
        run_id=run_id,
        tags={
            "phlo/wap_branch": branch,
            "phlo/run_id": run_id,
            "phlo/ref": branch,
            "phlo/project_id": "project-reconcile",
            "phlo/attempt": "1",
        },
    )
    check_record = SimpleNamespace(
        storage_id=1,
        event_log_entry=SimpleNamespace(asset_check_evaluation=SimpleNamespace(passed=True)),
    )
    instance = MagicMock()
    instance.get_runs.return_value = [run]
    instance.get_records_for_run.return_value = SimpleNamespace(records=[check_record])
    catalog = MagicMock()
    catalog.get_branch_hash.side_effect = lambda ref: "target-before" if ref == "main" else "source"
    catalog.merge_branch.return_value = True
    catalog.delete_branch.return_value = True
    monkeypatch.setattr("phlo.orchestrators.wap.promotion._load_versioned_catalog", lambda: catalog)
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._load_ref_query_catalog_manager", lambda: None
    )
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._quality_evidence",
        lambda *_args, **_kwargs: ("quality-passed", {}),
    )
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._reconcile_promoted_wap_run", lambda *_args, **_k: False
    )
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._emit_wap_observation", lambda **_kwargs: None
    )
    report_path = tmp_path / ".phlo" / "wap-reports" / f"{run_id}.json"

    for tick in range(1, RECONCILIATION_ATTEMPTS):
        wap_auto_promotion_sensor._raw_fn(MagicMock(instance=instance, cursor=None))
        report = json.loads(report_path.read_text())
        assert report["status"] == "promotion_pending"
        assert report["reconciliation_failures"] == tick

    wap_auto_promotion_sensor._raw_fn(MagicMock(instance=instance, cursor=None))

    report = json.loads(report_path.read_text())
    assert report["status"] == "promoted"
    assert report["reconciliation_failures"] == RECONCILIATION_ATTEMPTS
    catalog.merge_branch.assert_called_once()


def _age_report(tmp_path, logical_run_id: str, minutes: float) -> None:
    path = tmp_path / ".phlo" / "wap-reports" / f"{logical_run_id}.json"
    report = json.loads(path.read_text())
    report["created_at"] = (datetime.now(UTC) - timedelta(minutes=minutes)).isoformat()
    path.write_text(json.dumps(report))


def _promotion_tick(monkeypatch, instance, catalog, manager=None):
    monkeypatch.setattr("phlo.orchestrators.wap.promotion._load_versioned_catalog", lambda: catalog)
    monkeypatch.setattr(
        "phlo.orchestrators.wap.promotion._load_ref_query_catalog_manager",
        lambda: manager or MagicMock(),
    )
    wap_auto_promotion_sensor._raw_fn(MagicMock(instance=instance, cursor=None))


def test_a_launch_never_submitted_settles_and_its_empty_branch_is_deleted(monkeypatch, tmp_path):
    """A launcher killed between preparing and submitting must not block its assets."""
    from phlo.orchestrators.wap.serial import WapLaunchQueue
    from phlo.wap_discard import discard_refusal

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    branch = _wap_branch_name("logical-orphan")
    write_wap_report(
        "logical-orphan",
        status="branch_created",
        branch=branch,
        asset_selection=["orders"],
        launch_source_hash="hash-at-launch",
    )
    instance = MagicMock()
    instance.get_runs.return_value = []
    catalog = MagicMock()
    catalog.get_branch_hash.return_value = "hash-at-launch"
    catalog.delete_branch.return_value = True
    queue = WapLaunchQueue(tmp_path)
    queue.enqueue("cron-next", ["orders"])

    # Fresh: its launcher may still be submitting it.
    _age_report(tmp_path, "logical-orphan", 2)
    _promotion_tick(monkeypatch, instance, catalog)
    catalog.delete_branch.assert_not_called()
    assert queue.blockers("cron-next") == ["logical-orphan"]

    _age_report(tmp_path, "logical-orphan", 11)
    _promotion_tick(monkeypatch, instance, catalog)

    catalog.delete_branch.assert_called_once_with(branch, expected_hash="hash-at-launch")
    report = WapEvidence(tmp_path).read_report("logical-orphan")
    assert report["status"] == "launch_rejected"
    assert report["failure_reason"] == "launch_abandoned"
    assert report["cleanup_state"] == "cleanup_complete"
    assert queue.blockers("cron-next") == []
    assert discard_refusal(report) == "The private copy of this run is already gone."


def test_an_abandoned_launch_cleanup_is_retried_after_a_failure(monkeypatch, tmp_path):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    branch = _wap_branch_name("logical-retry")
    write_wap_report(
        "logical-retry",
        status="branch_created",
        branch=branch,
        asset_selection=["orders"],
        launch_source_hash="hash-at-launch",
    )
    _age_report(tmp_path, "logical-retry", 11)
    instance = MagicMock()
    instance.get_runs.return_value = []
    catalog = MagicMock()
    catalog.get_branch_hash.return_value = "hash-at-launch"
    catalog.delete_branch.side_effect = [RuntimeError("nessie restarting"), True]

    _promotion_tick(monkeypatch, instance, catalog)
    report = WapEvidence(tmp_path).read_report("logical-retry")
    assert report["status"] == "launch_rejected"
    assert report.get("cleanup_state") != "cleanup_complete"

    _promotion_tick(monkeypatch, instance, catalog)
    assert catalog.delete_branch.call_count == 2
    report = WapEvidence(tmp_path).read_report("logical-retry")
    assert report["cleanup_state"] == "cleanup_complete"
    _promotion_tick(monkeypatch, instance, catalog)
    assert catalog.delete_branch.call_count == 2


def test_an_abandoned_launch_whose_branch_is_already_gone_completes_cleanup(monkeypatch, tmp_path):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    write_wap_report(
        "logical-gone",
        status="branch_created",
        branch=_wap_branch_name("logical-gone"),
        asset_selection=["orders"],
        launch_source_hash="hash-at-launch",
    )
    _age_report(tmp_path, "logical-gone", 11)
    instance = MagicMock()
    instance.get_runs.return_value = []
    catalog = MagicMock()
    catalog.get_branch_hash.return_value = None

    _promotion_tick(monkeypatch, instance, catalog)

    catalog.delete_branch.assert_not_called()
    report = WapEvidence(tmp_path).read_report("logical-gone")
    assert report["cleanup_state"] == "cleanup_complete"


def test_a_request_that_failed_after_creating_its_branch_has_the_branch_removed(
    monkeypatch, tmp_path
):
    from phlo.orchestrators.wap.serial import record_failed_request

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    branch = _wap_branch_name("request-half")
    created = RuntimeError("report write failed")
    created.wap_created_branch = (branch, "hash-at-launch")
    record_failed_request("request-half", created)
    record_failed_request("request-refused", RuntimeError("branch already exists"))
    refused = WapEvidence(tmp_path).read_report("request-refused")
    assert "branch" not in refused and "strategy" not in refused
    instance = MagicMock()
    instance.get_runs.return_value = []
    catalog = MagicMock()
    catalog.get_branch_hash.return_value = "hash-at-launch"
    catalog.delete_branch.return_value = True

    _promotion_tick(monkeypatch, instance, catalog)

    # Only the branch this attempt created, and only at the commit it made.
    catalog.delete_branch.assert_called_once_with(branch, expected_hash="hash-at-launch")
    report = WapEvidence(tmp_path).read_report("request-half")
    assert (report["status"], report["cleanup_state"]) == ("launch_rejected", "cleanup_complete")
    # Nothing was staged for the refused one, so no later tick tries to clean it.
    _promotion_tick(monkeypatch, instance, catalog)
    assert catalog.delete_branch.call_count == 1
    from phlo.wap_discard import discard_refusal

    assert "never wrote to a private copy" in discard_refusal(refused)


def test_an_abandoned_snapshot_launch_aborts_its_candidates(monkeypatch, tmp_path):
    from phlo.orchestrators.wap.promotion import _settle_abandoned_launches

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    namespace = _wap_branch_name("logical-snap")
    write_wap_report(
        "logical-snap",
        status="branch_created",
        branch=namespace,
        strategy="snapshot",
        asset_selection=["orders"],
    )
    _age_report(tmp_path, "logical-snap", 11)
    instance = MagicMock()
    instance.get_runs.return_value = []
    catalog = MagicMock()
    catalog.abort_candidates.return_value = True

    _settle_abandoned_launches(instance, "snapshot", catalog, None, datetime.now(UTC))

    catalog.abort_candidates.assert_called_once_with(namespace=namespace)
    report = WapEvidence(tmp_path).read_report("logical-snap")
    assert report["failure_reason"] == "launch_abandoned"
    assert report["cleanup_state"] == "cleanup_complete"


def test_an_unsubmitted_launch_the_orchestrator_did_take_is_left_alone(monkeypatch, tmp_path):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    branch = _wap_branch_name("logical-taken")
    write_wap_report(
        "logical-taken", status="launch_submitting", branch=branch, launch_source_hash="h"
    )
    _age_report(tmp_path, "logical-taken", 30)
    taken = SimpleNamespace(
        run_id="run-taken",
        status=dg.DagsterRunStatus.STARTED,
        tags={"phlo/run_id": "logical-taken", "phlo/wap_branch": branch},
    )
    instance = MagicMock()
    instance.get_runs.return_value = [taken]
    catalog = MagicMock()
    instance.get_runs.side_effect = lambda filters=None, **_: (
        [taken] if filters is not None and getattr(filters, "tags", None) else []
    )
    _promotion_tick(monkeypatch, instance, catalog)
    catalog.delete_branch.assert_not_called()
    report = WapEvidence(tmp_path).read_report("logical-taken")
    assert report["status"] == "launch_submitting"
    assert "failure_reason" not in report


def test_a_rejected_then_discarded_run_stays_ended(monkeypatch, tmp_path):
    """Promotion must not re-judge a run whose staging data was discarded."""
    from phlo.orchestrators.wap.promotion import _promote_terminal_run

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    logical_run_id = "logical-rejected"
    branch = _wap_branch_name(logical_run_id)
    _write_launch_manifest(logical_run_id, "run-rejected", branch)
    write_wap_report(
        logical_run_id,
        status="promotion_blocked",
        failure_reason="approval_rejected",
    )
    write_wap_report(logical_run_id, status="cleanup_complete", cleanup_complete=True)
    run = SimpleNamespace(
        run_id="run-rejected",
        status=dg.DagsterRunStatus.SUCCESS,
        tags={
            "phlo/run_id": logical_run_id,
            "phlo/wap_branch": branch,
            "phlo/ref": branch,
            "phlo/project_id": "project",
            "phlo/attempt": "1",
        },
    )
    catalog = MagicMock()
    catalog.get_branch_hash.return_value = None

    assert _promote_terminal_run(run, MagicMock(), "branch", catalog, None) == (0, 0)

    report = WapEvidence(tmp_path).read_report(logical_run_id)
    assert report["status"] == "promotion_blocked"
    assert report["failure_reason"] == "approval_rejected"
    catalog.merge_branch.assert_not_called()


def test_a_run_no_phlo_launch_prepared_is_refused_plainly(monkeypatch, tmp_path):
    """Started from the Dagster UI under WAP: refused once, with a message saying why."""
    from phlo.exceptions import PhloConfigError
    from phlo.orchestrators.wap.launch import verify_wap_execution

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    run = SimpleNamespace(run_id="ui-run", tags={})
    with pytest.raises(PhloConfigError, match="was not started by phlo"):
        verify_wap_execution(run)
