"""CLI tests for `phlo wap pending|approve|reject` against real WAP reports."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from phlo.cli.commands.wap import wap_group
from phlo.wap_approval import WapApprovals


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
    result = CliRunner().invoke(wap_group, ["pending"])
    assert result.exit_code == 0, result.output
    assert "run-1" in result.output
    assert "candidate:   abc123" in result.output
    assert "asset:dlt_orders" in result.output
    data = json.loads(CliRunner().invoke(wap_group, ["pending", "--json"]).output)
    assert [item["run_id"] for item in data["data"]["items"]] == ["run-1"]


def test_approve_records_who_approved_which_candidate(project: Path) -> None:
    result = CliRunner().invoke(
        wap_group, ["approve", "run-1", "--candidate", "abc123", "--reason", "checked totals"]
    )
    assert result.exit_code == 0, result.output
    assert "Approved run-1 (candidate abc123) as alice@example.com" in result.output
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
    stale = CliRunner().invoke(
        wap_group, ["reject", "run-1", "--candidate", "old", "--reason", "bad"]
    )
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
