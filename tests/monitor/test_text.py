"""Reading runtime timestamps and writing lengths of time."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from phlo.monitor.text import parse_time, span


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2026-12-17T14:00:00.123456789Z", datetime(2026, 12, 17, 14, 0, 0, 123456, tzinfo=UTC)),
        ("2026-12-17T14:00:00", datetime(2026, 12, 17, 14, 0, tzinfo=UTC)),
        (
            datetime(2026, 12, 17, 14, 0, tzinfo=UTC).replace(tzinfo=None),
            datetime(2026, 12, 17, 14, 0, tzinfo=UTC),
        ),
        ("0001-01-01T00:00:00Z", None),
        ("", None),
        ("not a time", None),
        (12, None),
    ],
)
def test_parse_time(value: object, expected: datetime | None) -> None:
    assert parse_time(value) == expected


@pytest.mark.parametrize(
    ("seconds", "text"),
    [
        (None, "-"),
        (-3, "0s"),
        (45, "45s"),
        (720, "12m"),
        (3 * 3600 + 300, "3h 05m"),
        (3 * 86400, "3d"),
    ],
)
def test_span(seconds: float | None, text: str) -> None:
    assert span(seconds) == text
