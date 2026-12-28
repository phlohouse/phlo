"""When a cron schedule runs, in words that people use."""

from __future__ import annotations

import pytest

from phlo.backup.cron import in_words


@pytest.mark.parametrize(
    ("expression", "words"),
    [
        ("0 6 * * *", "every day at 06:00"),
        ("30 6,18 * * *", "every day at 06:30 and 18:30"),
        ("0 6,12,18 * * *", "every day at 06:00, 12:00 and 18:00"),
        ("0 6 * * 0-6", "every day at 06:00"),
        ("0 6 * * 1-5", "on weekdays at 06:00"),
        ("0 6 * * 0,1", "every Monday and Sunday at 06:00"),
        ("0 6 1 * *", "on day 1 of every month at 06:00"),
        ("* * * * *", "every minute"),
        ("*/5 * * * *", "every 5 minutes"),
        ("0 * * * *", "every hour"),
        ("15 * * * *", "every hour, 15 min past"),
        ("0 */4 * * *", "every 4 hours"),
        # The five fields say these better.
        ("0 6 1 1 *", None),
        ("0 6 1 * 1", None),
        ("0 6 1,15 * *", None),
        ("*/7 * * * *", None),
        ("0,30 6 * * *", None),
        ("0 1,2,3,5 * * *", None),
    ],
)
def test_when_a_schedule_runs(expression: str, words: str | None) -> None:
    assert in_words(expression) == words
