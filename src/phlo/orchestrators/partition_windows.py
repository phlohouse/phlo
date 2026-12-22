"""Which partition a scheduled run builds, and the calendar window a key covers.

Shared by the orchestrator adapters without partitions of their own.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from phlo.capabilities.runtime import DataInterval
from phlo.capabilities.specs import PartitionSpec
from phlo.orchestrators.partition_keys import DAILY_START_DATE, DAILY_TIMEZONE


def _timezone(partitions: PartitionSpec | None) -> ZoneInfo:
    return ZoneInfo((partitions.timezone if partitions else None) or DAILY_TIMEZONE)


def scheduled_partition_key(
    partitions: PartitionSpec | None, moment: datetime | None
) -> str | None:
    """The newest complete day at ``moment``, as a scheduled daily run takes it.

    Matches what Dagster's cron automation picks for a daily-partitioned asset:
    a day's partition exists once that day has ended in the partition's timezone.
    """
    if partitions is None or partitions.kind != "daily" or moment is None:
        return None
    if moment.tzinfo is None:
        raise ValueError("moment must carry a timezone")
    newest = moment.astimezone(_timezone(partitions)).date() - timedelta(days=1)
    start = partitions.start_date or datetime.fromisoformat(DAILY_START_DATE).date()
    return newest.isoformat() if newest >= start else None


def partition_interval(partitions: PartitionSpec | None, key: str | None) -> DataInterval | None:
    """The calendar window a daily partition key covers, in its timezone."""
    if partitions is None or partitions.kind != "daily" or not key:
        return None
    zone = _timezone(partitions)
    day = datetime.fromisoformat(key).date()
    start = datetime(day.year, day.month, day.day, tzinfo=zone)
    end = start + timedelta(days=1)
    # Rebuild the end from the calendar so a DST change keeps the day whole.
    end = datetime(end.year, end.month, end.day, tzinfo=zone)
    return DataInterval(start=start, end=end)
