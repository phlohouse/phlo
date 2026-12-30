"""Keys of phlo's default daily partition, shared by every orchestrator adapter.

``phlo run`` runs on the host and only needs the newest partition key
to pass to the container. Building an orchestrator's own partition definition
for that imports the orchestrator, about 0.5 s of every command. The adapters
build theirs from the same start date and time zone, and tests check that both
give the same key.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

if TYPE_CHECKING:
    from phlo.capabilities.specs import PartitionSpec

DAILY_START_DATE = "2025-01-01"


def partition_timezone(partitions: PartitionSpec | None = None) -> ZoneInfo:
    """Whose midnight starts a day: the asset's own time zone, or else the project's."""
    if partitions is not None and partitions.timezone:
        return ZoneInfo(partitions.timezone)
    from phlo.config.project import project_timezone

    return project_timezone()


def last_daily_partition_key(now: datetime | None = None) -> str | None:
    """The newest complete day of the default daily partition.

    A day's partition exists once that day has ended in the project's time
    zone, so the newest key is yesterday there. Before the first day has
    ended there is no partition and the result is ``None``.
    """
    moment = now if now is not None else datetime.now(UTC)
    if moment.tzinfo is None:
        raise ValueError("now must carry a timezone")
    newest = moment.astimezone(partition_timezone()).date() - timedelta(days=1)
    if newest < date.fromisoformat(DAILY_START_DATE):
        return None
    return newest.isoformat()
