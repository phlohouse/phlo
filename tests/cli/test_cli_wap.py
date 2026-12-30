"""CLI tests for `phlo wap list|approve|reject` against real WAP reports."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from click.testing import CliRunner

from phlo.cli.commands.wap import wap_group
from phlo.wap_approval import WapApprovals

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture()
def project(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PHLO_PROJECT_PATH", raising=False)
    monkeypatch.setenv("PHLO_AUTH_SUBJECT", "alice@example.com")
    reports = tmp_path / ".phlo" / "wap-reports"
    reports.mkdir(parents=True)
    (reports / "run-1.json").write_text(
        json.dumps(
            {
                "run_id": "run-1",
                "branch": "pipeline-run-run-1",
                "target_branch": "main",
                "status": "promotion_blocked",
                "failure_reason": "approval_required",
                "updated_at": "2026-12-08T06:00:00+00:00",
                "approval": {
                    "required": True,
                    "required_by": ["asset:dlt_orders"],
                    "state": "awaiting",
                    "candidate": "abc123",
                },
            }
        )
    )
    return tmp_path


def test_pending_lists_held_runs(project: Path) -> None:
    result = CliRunner().invoke(wap_group, ["list"])
    assert result.exit_code == 0, result.output
    assert "run-1" in result.output
    assert "copy:        abc123" in result.output
    assert "asset:dlt_orders" in result.output
    data = json.loads(CliRunner().invoke(wap_group, ["list", "--json"]).output)
    assert [item["run_id"] for item in data["data"]["items"]] == ["run-1"]


def test_approve_records_who_approved_which_candidate(project: Path) -> None:
    result = CliRunner().invoke(
        wap_group, ["approve", "run-1", "--copy", "abc123", "--reason", "checked totals"]
    )
    assert result.exit_code == 0, result.output
    assert "Approved run-1 (private copy abc123) as alice@example.com" in result.output
    decision = WapApprovals(project).read("run-1", "abc123")
    assert decision is not None
    assert (decision.decision, decision.actor, decision.reason) == (
        "approved",
        "alice@example.com",
        "checked totals",
    )
    again = CliRunner().invoke(wap_group, ["reject", "run-1", "--reason", "too late"])
    assert again.exit_code == 1
    assert "already approved by alice@example.com" in again.output


def test_reject_needs_a_reason_and_the_reviewed_candidate(project: Path) -> None:
    missing = CliRunner().invoke(wap_group, ["reject", "run-1"])
    assert missing.exit_code == 2
    stale = CliRunner().invoke(wap_group, ["reject", "run-1", "--copy", "old", "--reason", "bad"])
    assert stale.exit_code == 1
    assert "changed since it was reviewed" in stale.output
    assert WapApprovals(project).read("run-1", "abc123") is None


def test_local_user_is_recorded_without_a_configured_principal(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PHLO_AUTH_SUBJECT")
    monkeypatch.delenv("PHLO_DEV_MODE", raising=False)
    monkeypatch.setattr("getpass.getuser", lambda: "gareth")
    result = CliRunner().invoke(wap_group, ["approve", "run-1", "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["data"]["actor"] == "local:gareth"


def _held(project: Path, run_id: str, **fields: object) -> None:
    report = {
        "run_id": run_id,
        "branch": f"pipeline-run-{run_id}",
        "target_branch": "main",
        "status": "promotion_blocked",
        "updated_at": "2026-12-08T07:00:00+00:00",
        "asset_selection": ["dlt_orders"],
        **fields,
    }
    (project / ".phlo" / "wap-reports" / f"{run_id}.json").write_text(json.dumps(report))


def test_list_shows_every_run_that_was_not_published_and_why(project: Path) -> None:
    _held(project, "checks", failure_reason="asset_checks_failed")
    _held(project, "crashed", status="failed", failure_reason="dagster_run_failed")
    _held(project, "stuck", status="promotion_pending", failure_reason="merge_outcome_unknown")
    _held(project, "done", status="promoted")
    _held(project, "going", status="launched")
    _held(project, "gone", failure_reason="target_hash_drift", cleanup_state="cleanup_complete")
    _held(project, "refused-long-ago", status="launch_rejected")

    data = json.loads(CliRunner().invoke(wap_group, ["list", "--json"]).output)
    reasons = {item["run_id"]: item["reason"] for item in data["data"]["items"]}
    assert reasons == {
        "checks": "asset_checks_failed",
        "crashed": "dagster_run_failed",
        "stuck": "merge_outcome_unknown",
        "run-1": "approval_required",
    }
    output = CliRunner().invoke(wap_group, ["list"]).output
    assert "reason:      asset_checks_failed" in output
    # Only the run that waits for a decision has something to approve.
    assert output.count("copy:") == 1


@pytest.mark.parametrize(
    "reason",
    [
        "audit_candidate_binding_missing",
        "audit_candidate_changed",
        "quality_evidence_unavailable",
        "independent_gold_review_required",
    ],
)
def test_a_held_run_can_be_discarded_whatever_holds_it(project: Path, reason: str) -> None:
    _held(project, "held", failure_reason=reason)
    result = CliRunner().invoke(wap_group, ["discard", "held", "--yes"])
    assert result.exit_code == 0, result.output


def test_a_run_that_waits_for_approval_is_rejected_not_discarded(project: Path) -> None:
    result = CliRunner().invoke(wap_group, ["discard", "run-1", "--yes"])
    assert result.exit_code == 1
    assert "phlo wap reject" in result.output


def test_settle_records_what_a_person_found_out(project: Path) -> None:
    _held(project, "stuck", status="promotion_pending", failure_reason="merge_outcome_unknown")
    runner = CliRunner()
    unsaid = runner.invoke(wap_group, ["settle", "stuck", "--reason", "looked", "--yes"])
    assert unsaid.exit_code == 2
    assert "--live or --not-live" in unsaid.output

    unsure = runner.invoke(wap_group, ["settle", "stuck", "--live", "--reason", "looked"])
    assert unsure.exit_code != 0
    folder = project / ".phlo" / "state" / "wap-settlements"
    assert not folder.exists()

    settled = runner.invoke(
        wap_group, ["settle", "stuck", "--live", "--reason", "looked", "--yes", "--json"]
    )
    assert settled.exit_code == 0, settled.output
    assert json.loads(settled.output)["data"]["outcome"] == "published"
    assert json.loads((folder / "stuck.json").read_text())["reason"] == "looked"


def test_settle_refuses_a_run_that_waits_for_nothing(project: Path) -> None:
    result = CliRunner().invoke(
        wap_group, ["settle", "run-1", "--not-live", "--reason", "looked", "--yes"]
    )
    assert result.exit_code == 1
    assert "phlo knows how this run stands" in result.output
