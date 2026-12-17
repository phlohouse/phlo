"""Waiting on a WAP run ends when it is published, blocked, failed or out of time."""

from __future__ import annotations

import pytest

from phlo_dagster import wap_wait


def _wait(monkeypatch, tmp_path, reports, statuses, *, timeout=60.0):
    reports, statuses = iter(reports), iter(statuses)
    monkeypatch.setattr(
        "phlo_dagster.wap_wait.WapEvidence.read_report",
        lambda _self, _logical: next(reports),
    )

    async def status(**_kwargs):
        value = next(statuses)
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setattr(wap_wait, "get_run_status", status)
    return wap_wait.wait_for_wap_outcome(
        logical_run_id="logical",
        run_id="run-1",
        dagster_url="http://dagster:3000/graphql",
        access_token=None,
        timeout_seconds=timeout,
        project_root=tmp_path,
        sleep=lambda _seconds: None,
    )


def test_a_published_run_reports_its_commit(monkeypatch, tmp_path):
    outcome = _wait(
        monkeypatch,
        tmp_path,
        [
            {"status": "launched"},
            {"status": "promotion_pending"},
            {"status": "promotion_pending"},
            {
                "status": "promoted",
                "target_branch": "main",
                "target_hash_after": "abc123",
            },
        ],
        ["STARTED", "SUCCESS", RuntimeError("blip"), "SUCCESS"],
    )
    assert outcome.published
    assert outcome.reason_code == "published"
    assert (outcome.target_ref, outcome.commit_hash) == ("main", "abc123")


@pytest.mark.parametrize(
    ("report", "reason"),
    [
        (
            {"status": "promotion_blocked", "failure_reason": "approval_required"},
            "approval_required",
        ),
        (
            {"status": "promotion_blocked", "failure_reason": "asset_checks_failed"},
            "asset_checks_failed",
        ),
        (
            {"status": "promotion_blocked", "failure_reason": "target_hash_drift"},
            "target_hash_drift",
        ),
        ({"status": "launch_rejected"}, "launch_rejected"),
    ],
)
def test_a_blocked_or_rejected_run_says_why(monkeypatch, tmp_path, report, reason):
    outcome = _wait(monkeypatch, tmp_path, [report], ["SUCCESS"])
    assert not outcome.published
    assert outcome.reason_code == reason


def test_a_failed_run_ends_the_wait_before_promotion_records_it(monkeypatch, tmp_path):
    outcome = _wait(monkeypatch, tmp_path, [{"status": "launched"}], ["FAILURE"])
    assert not outcome.published
    assert outcome.reason_code == "dagster_run_failure"


def test_running_out_of_time_is_reported_not_raised(monkeypatch, tmp_path):
    outcome = _wait(monkeypatch, tmp_path, [{"status": "launched"}], ["STARTED"], timeout=0)
    assert outcome.reason_code == "wait_timeout"
    assert not outcome.published


def test_persistent_polling_failure_raises(monkeypatch, tmp_path):
    with pytest.raises(RuntimeError, match="down"):
        _wait(monkeypatch, tmp_path, [{}] * 5, [RuntimeError("down")] * 5)
