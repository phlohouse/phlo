"""When a cron schedule runs on the clock of a time zone, also when the clocks change."""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from phlo.backup import cron

NEW_YORK = ZoneInfo("America/New_York")


def _utc(day: str) -> datetime:
    return datetime.fromisoformat(day).replace(tzinfo=UTC)


def _next(expression: str, after: str, count: int, zone: ZoneInfo = NEW_YORK) -> list[str]:
    schedule, moment, found = cron.parse(expression), _utc(after), []
    for _ in range(count):
        moment = schedule.next_instant(moment, zone)
        found.append(f"{moment:%m-%d %H:%M}")
    return found


@pytest.mark.parametrize(
    ("expression", "after", "expected"),
    [
        # 06:00 stays 06:00 there: 11:00 UTC in winter and 10:00 in summer.
        ("0 6 * * *", "2026-03-07T00:00", ["03-07 11:00", "03-08 10:00", "03-09 10:00"]),
        ("0 6 * * *", "2026-10-31T00:00", ["10-31 10:00", "11-01 11:00", "11-02 11:00"]),
        # The clock skips from 02:00 to 03:00, which is 07:00 UTC.
        ("30 2 * * *", "2026-03-07T08:00", ["03-08 07:00", "03-09 06:30"]),
        # 01:30 comes twice; a daily run happens once, the second time.
        ("30 1 * * *", "2026-10-31T08:00", ["11-01 06:30", "11-02 06:30"]),
        # Every hour is every real hour, also in the night with 25.
        (
            "0 * * * *",
            "2026-11-01T04:00",
            ["11-01 05:00", "11-01 06:00", "11-01 07:00", "11-01 08:00"],
        ),
        ("0 * * * *", "2026-03-08T05:00", ["03-08 06:00", "03-08 07:00", "03-08 08:00"]),
    ],
)
def test_runs_keep_to_the_local_clock(expression: str, after: str, expected: list[str]) -> None:
    assert _next(expression, after, len(expected)) == expected


@pytest.mark.parametrize("expression", ["30 1 * * *", "30 2 * * *", "*/20 * * * *", "0 6 * * 0"])
@pytest.mark.parametrize("day", ["2026-03-08", "2026-11-01", "2026-06-01"])
def test_the_latest_run_is_the_last_one_that_came(expression: str, day: str) -> None:
    schedule = cron.parse(expression)
    for hour in range(24):
        at = _utc(f"{day}T{hour:02d}:10")
        latest = schedule.latest_instant(at, NEW_YORK)
        assert latest <= at < schedule.next_instant(latest, NEW_YORK)


def test_a_zone_that_is_not_a_whole_hour_from_utc() -> None:
    assert _next("0 0 * * *", "2026-06-01T00:00", 2, ZoneInfo("Asia/Kolkata")) == [
        "06-01 18:30",
        "06-02 18:30",
    ]
