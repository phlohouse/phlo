"""An alert when the computer runs short, one when it gets worse, one when it is fine again."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import pytest

from phlo.alerts import computer
from phlo.alerts.computer import computer_events
from phlo.hostjobs.health import Disk, Health, HealthMark, Machine, Memory, Processor, keep_health

if TYPE_CHECKING:
    from pathlib import Path

GB = 1024**3
NOW = datetime.now(UTC)


class Clock(datetime):
    """Says that it is as late as the last reading."""

    at = NOW

    @classmethod
    def now(cls, tz=None):
        return cls.at


@pytest.fixture()
def seen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Leave a reading some minutes later, and say which alerts that gives."""
    monkeypatch.setattr(computer, "datetime", Clock)
    state: dict[str, Any] = {}

    def look(
        minutes: int, *, memory: HealthMark = "ok", disk: HealthMark = "ok"
    ) -> list[tuple[str, str, str]]:
        nonlocal state
        Clock.at = NOW + timedelta(minutes=minutes)
        machine = Machine(
            id="containers",
            memory=Memory(total_bytes=8 * GB, used_bytes=7 * GB, mark=memory),
            processor=Processor(percent=100.0, mark="warn"),
            disks=[Disk(id="containers", total_bytes=60 * GB, free_bytes=GB, mark=disk)],
        )
        keep_health(tmp_path, Health(seen_at=Clock.at, machines=[machine]))
        events, state = computer_events(tmp_path, state)
        return [(event.kind, event.severity, event.title) for event in events]

    return look


def test_a_disk_is_reported_once_and_again_when_it_is_worse(seen) -> None:
    title = "The containers' disk is nearly full"
    assert seen(0) == []
    assert seen(5, disk="warn") == [("computer_low", "warning", title)]
    assert seen(10, disk="warn") == []
    assert seen(15, disk="bad") == [("computer_low", "critical", title)]
    # It goes back and forth on the edge, which is one problem and not five.
    assert seen(20) == seen(25, disk="warn") == seen(30, disk="bad") == seen(50) == []
    [(kind, severity, _)] = seen(61)
    assert (kind, severity) == ("computer_recovered", "info")
    assert seen(65) == []


def test_memory_is_reported_only_when_it_stays_short(seen) -> None:
    assert seen(0, memory="bad") == []
    assert seen(5) == []
    assert seen(10, memory="warn") == []
    assert seen(15, memory="warn") == [
        ("computer_low", "warning", "Little memory is left on the containers' machine")
    ]


def test_an_old_reading_or_none_says_nothing(seen, tmp_path: Path) -> None:
    assert computer_events(tmp_path, {}) == ([], {"short": {}})
    seen(0, disk="bad")
    Clock.at = NOW + timedelta(hours=1)
    assert computer_events(tmp_path, {}) == ([], {"short": {}})
