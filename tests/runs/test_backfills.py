"""The tags that say which runs belong to one backfill."""

from __future__ import annotations

from datetime import UTC, datetime

from phlo.orchestrators.backfills import (
    BACKFILL_ENDS_TOGETHER_TAG,
    BACKFILL_TAGS,
    backfill_of,
    backfill_tags,
)

ASKED = datetime(2026, 1, 5, 12, tzinfo=UTC)


def test_the_tags_say_what_was_asked_for() -> None:
    tags = backfill_tags(["2026-01-02", "2026-01-01", "2026-01-02"], started_at=ASKED)
    assert set(tags) == set(BACKFILL_TAGS) - {BACKFILL_ENDS_TOGETHER_TAG}
    found = backfill_of(tags)
    assert found is not None and found.id
    assert (found.size, found.first, found.last) == (2, "2026-01-01", "2026-01-02")
    assert found.started_at == ASKED
    assert not found.ends_together
    together = backfill_of({**tags, BACKFILL_ENDS_TOGETHER_TAG: "true"})
    assert together is not None and together.ends_together


def test_one_partition_is_no_backfill() -> None:
    assert backfill_tags(["2026-01-01"]) == backfill_tags([]) == {}
    assert backfill_of({"phlo/partition": "2026-01-01"}) is None


def test_two_backfills_of_the_same_days_are_two() -> None:
    days = ["2026-01-01", "2026-01-02"]
    assert backfill_tags(days)["phlo/backfill"] != backfill_tags(days)["phlo/backfill"]


def test_tags_that_someone_wrote_by_hand_are_read_as_far_as_they_go() -> None:
    found = backfill_of(
        {"phlo/backfill": "mine", "phlo/backfill_size": "many", "phlo/backfill_started_at": "2026"}
    )
    assert found is not None
    assert (found.id, found.size, found.first, found.started_at) == ("mine", None, None, None)
