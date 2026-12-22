"""Alerts for what went wrong in a run."""

from __future__ import annotations

from phlo_dbos.reporting import failure_events


def _row(asset: str, state: str, error: str | None = None, checks: list | None = None) -> dict:
    return {
        "run_id": "r1",
        "asset": asset,
        "state": state,
        "error": error,
        "result": {"checks": checks or []},
    }


def test_one_alert_per_failed_asset_or_check():
    run = {"run_id": "r1", "job": "materialize"}
    events = failure_events(
        run,
        [
            _row("ok", "success"),
            _row("broken", "failed", "ValueError: no"),
            _row("blocked", "failed", "check", [{"check": "c", "passed": False, "blocked": True}]),
            _row("warned", "success", None, [{"check": "w", "passed": False, "blocked": False}]),
            _row("skipped", "skipped"),
        ],
    )
    assert [(e.kind, e.subject, e.severity) for e in events] == [
        ("run_failed", "broken", "error"),
        ("check_failed", "blocked", "error"),
        ("check_failed", "warned", "warning"),
    ]
    assert events[0].message.startswith("ValueError: no")
