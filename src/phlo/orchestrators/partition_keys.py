"""Keys of phlo's default daily partition, shared by every orchestrator adapter.

``phlo materialize`` runs on the host and only needs the newest partition key
to pass to the container. Building Dagster's ``DailyPartitionsDefinition`` for
that imports Dagster, about 0.5 s of every command. ``partitions.py`` builds
the definition from the same start date and timezone, and a test checks that
both give the same key.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

DAILY_START_DATE = "2025-01-01"
DAILY_TIMEZONE = "Europe/London"


def last_daily_partition_key(now: datetime | None = None) -> str | None:
    """The newest complete day of the default daily partition, as Dagster names it.

    A day's partition exists once that day has ended in the partition's
    timezone, so the newest key is yesterday there. Before the first day has
    ended there is no partition and the result is ``None``.
    """
    moment = now if now is not None else datetime.now(tz=ZoneInfo(DAILY_TIMEZONE))
    if moment.tzinfo is None:
        raise ValueError("now must carry a timezone")
    newest = moment.astimezone(ZoneInfo(DAILY_TIMEZONE)).date() - timedelta(days=1)
    if newest < date.fromisoformat(DAILY_START_DATE):
        return None
    return newest.isoformat()
