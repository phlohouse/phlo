"""Alerts that wait in the project for Observatory."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from phlo.alerts import inbox
from phlo.capabilities.alerts import AlertEvent

if TYPE_CHECKING:
    from pathlib import Path

NOW = datetime.now(UTC)


def _event(key: str, ago: timedelta = timedelta()) -> AlertEvent:
    return AlertEvent(
        kind="check_failed",
        key=key,
        title=key,
        message="m",
        occurred_at=NOW - ago,
        details={"n": 1},
    )


def test_an_alert_is_kept_once_and_comes_back_whole(tmp_path: Path) -> None:
    old, new = _event("old", timedelta(hours=1)), _event("new")
    for event in (new, old, new):
        inbox.keep(event, tmp_path)
    assert inbox.kept(tmp_path) == [old, new]


def test_alerts_go_after_a_week_and_never_pile_up(tmp_path: Path, monkeypatch) -> None:
    inbox.keep(_event("last month", timedelta(days=30)), tmp_path)
    monkeypatch.setattr(inbox, "_MOST", 2)
    for hours in (3, 2, 1):
        inbox.keep(_event(f"{hours}", timedelta(hours=hours)), tmp_path)
    assert [event.key for event in inbox.kept(tmp_path)] == ["2", "1"]
    assert len(list((tmp_path / inbox.NOTICES).iterdir())) == 2


def test_a_broken_file_does_not_hide_the_others(tmp_path: Path) -> None:
    assert inbox.kept(tmp_path) == []
    inbox.keep(_event("fine"), tmp_path)
    (tmp_path / inbox.NOTICES / "99990101T000000000000-x.json").write_text("{")
    assert [event.key for event in inbox.kept(tmp_path)] == ["fine"]
