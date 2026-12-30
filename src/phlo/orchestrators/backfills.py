"""How the runs of one backfill say that they belong together.

A backfill builds many days, or other partitions, with a run for each. The runs
carry the same tags, so a reader of the orchestrator's runs can show them as the
one job someone asked for, with how much of it is done. The tags say how many
partitions there are, since some orchestrators are given one run after the other
and know nothing of those to come.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping

BACKFILL_TAG = "phlo/backfill"
BACKFILL_SIZE_TAG = "phlo/backfill_size"
BACKFILL_FIRST_TAG = "phlo/backfill_first"
BACKFILL_LAST_TAG = "phlo/backfill_last"
BACKFILL_STARTED_TAG = "phlo/backfill_started_at"
# Said of runs that an orchestrator can only cancel all at once.
BACKFILL_ENDS_TOGETHER_TAG = "phlo/backfill_ends_together"
BACKFILL_TAGS = (
    BACKFILL_TAG,
    BACKFILL_SIZE_TAG,
    BACKFILL_FIRST_TAG,
    BACKFILL_LAST_TAG,
    BACKFILL_STARTED_TAG,
    BACKFILL_ENDS_TOGETHER_TAG,
)


@dataclass(frozen=True, slots=True)
class BackfillIdentity:
    """The backfill a run belongs to, as its tags say."""

    id: str
    # How many partitions it builds, the first and last of them, and when it was asked for.
    size: int | None = None
    first: str | None = None
    last: str | None = None
    started_at: datetime | None = None
    # Cancelling one of its runs cancels all of them.
    ends_together: bool = False


def backfill_tags(
    partitions: Collection[str],
    *,
    backfill_id: str | None = None,
    started_at: datetime | None = None,
) -> dict[str, str]:
    """The tags for every run of a backfill of ``partitions``; none when it is one partition."""
    asked = set(partitions)
    if len(asked) < 2:
        return {}
    return {
        BACKFILL_TAG: backfill_id or uuid.uuid4().hex,
        BACKFILL_SIZE_TAG: str(len(asked)),
        BACKFILL_FIRST_TAG: min(asked),
        BACKFILL_LAST_TAG: max(asked),
        BACKFILL_STARTED_TAG: (started_at or datetime.now(UTC)).isoformat(timespec="seconds"),
    }


def backfill_of(tags: Mapping[str, str]) -> BackfillIdentity | None:
    """The backfill that a run with these tags belongs to, if it belongs to one."""
    found = tags.get(BACKFILL_TAG)
    if not found:
        return None
    size = tags.get(BACKFILL_SIZE_TAG, "")
    try:
        started = datetime.fromisoformat(tags.get(BACKFILL_STARTED_TAG, ""))
    except ValueError:
        started = None
    return BackfillIdentity(
        id=found,
        size=int(size) if size.isdecimal() else None,
        first=tags.get(BACKFILL_FIRST_TAG) or None,
        last=tags.get(BACKFILL_LAST_TAG) or None,
        started_at=started if started is not None and started.tzinfo is not None else None,
        ends_together=tags.get(BACKFILL_ENDS_TOGETHER_TAG) == "true",
    )
