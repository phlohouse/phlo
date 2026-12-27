"""Property-based invariants for core ref naming, cron schedules, and backup pruning."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from phlo.backup.cron import parse as parse_cron
from phlo.backup.prune import plan as plan_prune
from phlo.capabilities.refs import (
    engine_on_ref,
    is_owned_ref,
    is_try_ref,
    is_wap_ref,
    new_try_ref,
    try_ref_created_at,
)
from phlo.config_schema import BackupRetentionConfig
from phlo.exceptions import PhloConfigError

# -- capabilities.refs --------------------------------------------------------


@given(
    name=st.text(min_size=0, max_size=120),
    created_at=st.datetimes(
        min_value=datetime.fromisoformat("2000-01-01T00:00:00"),
        max_value=datetime.fromisoformat("2099-12-31T23:59:59"),
        timezones=st.sampled_from([UTC, ZoneInfo("America/New_York"), ZoneInfo("Asia/Tokyo")]),
    ),
)
def test_new_try_ref_respects_postgres_limit_and_roundtrips_utc_timestamp(
    name: str, created_at: datetime
) -> None:
    ref = new_try_ref(name, created_at)
    assert len(ref) <= 63
    assert ref.startswith("try-")
    assert is_try_ref(ref)
    assert is_owned_ref(ref)
    assert not is_wap_ref(ref)
    assert try_ref_created_at(ref) == created_at.astimezone(UTC).replace(microsecond=0)


@given(ref=st.one_of(st.none(), st.text(max_size=60)))
def test_ref_predicates_follow_documented_prefix_contract(ref: str | None) -> None:
    # Expected outcomes derive from the documented prefix contract, not helper calls.
    expected_wap = isinstance(ref, str) and ref.startswith("pipeline-run-")
    expected_try = isinstance(ref, str) and ref.startswith("try-")
    assert is_wap_ref(ref) is expected_wap
    assert is_try_ref(ref) is expected_try
    assert is_owned_ref(ref) is (expected_wap or expected_try)


@given(suffix=st.text(min_size=1, max_size=30))
def test_engine_on_ref_refuses_try_prefix_and_passes_other_refs_through(suffix: str) -> None:
    engine = object()
    with pytest.raises(PhloConfigError, match="cannot read the private copy"):
        engine_on_ref(engine, "trino", f"try-{suffix}")
    non_try = f"main-{suffix}"
    assert engine_on_ref(engine, "trino", non_try) is engine


# -- backup.cron --------------------------------------------------------------


@settings(max_examples=60)
@given(
    minute=st.integers(min_value=0, max_value=59),
    hour=st.integers(min_value=0, max_value=23),
    moment=st.datetimes(
        min_value=datetime.fromisoformat("2024-01-01T00:00:00"),
        max_value=datetime.fromisoformat("2027-12-31T23:59:00"),
    ),
)
def test_daily_cron_next_and_previous_hit_exact_clock_time_one_day_apart(
    minute: int, hour: int, moment: datetime
) -> None:
    schedule = parse_cron(f"{minute} {hour} * * *")
    whole = moment.replace(second=0, microsecond=0)
    nxt = schedule.next_after(moment)
    prev = schedule.previous_at_or_before(moment)

    assert (nxt.hour, nxt.minute, nxt.second) == (hour, minute, 0)
    assert (prev.hour, prev.minute, prev.second) == (hour, minute, 0)
    assert prev <= whole < nxt
    assert nxt - prev == timedelta(days=1)

    exact = whole.replace(hour=hour, minute=minute)
    assert schedule.previous_at_or_before(exact) == exact
    assert schedule.next_after(exact) == exact + timedelta(days=1)


def test_cron_zoned_instants_handle_spring_forward_and_fall_back_dst() -> None:
    ny = ZoneInfo("America/New_York")
    # 2026-03-08 02:30 does not exist in America/New_York (spring forward 02:00 -> 03:00 EDT).
    skipped = parse_cron("30 2 * * *")
    before_gap = datetime(2026, 3, 8, 6, 30, tzinfo=UTC)  # 01:30 EST
    after_gap = skipped.next_instant(before_gap, ny)
    assert after_gap == datetime(2026, 3, 8, 7, 0, tzinfo=UTC)  # 03:00 EDT

    # 2026-11-01 01:30 happens twice in America/New_York (fall back 02:00 EDT -> 01:00 EST).
    repeated = parse_cron("30 1 * * *")
    before_fold = datetime(2026, 11, 1, 5, 0, tzinfo=UTC)  # 01:00 EDT
    second_occurrence = repeated.next_instant(before_fold, ny)
    assert second_occurrence == datetime(2026, 11, 1, 6, 30, tzinfo=UTC)  # 01:30 EST


# -- backup.prune -------------------------------------------------------------


def _backup_rows_strategy() -> st.SearchStrategy[list[dict[str, object]]]:
    base = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)
    row = st.fixed_dictionaries(
        {
            "age_hours": st.integers(min_value=0, max_value=24 * 60),
            "readable": st.booleans(),
            "damaged": st.booleans(),
        }
    )

    def build(items: list[dict[str, object]]) -> list[dict[str, object]]:
        rows: list[dict[str, object]] = []
        for idx, item in enumerate(items):
            created = base - timedelta(hours=int(item["age_hours"]))
            rows.append(
                {
                    "backup_id": f"{created:%Y%m%dT%H%M%SZ}-{idx:03d}",
                    "created_at": created.isoformat(),
                    "readable": item["readable"],
                    "damaged": item["damaged"],
                }
            )
        return rows

    return st.lists(row, min_size=0, max_size=15).map(build)


@given(
    rows=_backup_rows_strategy(),
    limits=st.one_of(
        st.tuples(st.integers(min_value=1, max_value=10), st.none()),
        st.tuples(st.none(), st.integers(min_value=1, max_value=45)),
        st.tuples(st.integers(min_value=1, max_value=10), st.integers(min_value=1, max_value=45)),
    ),
    protected_indices=st.sets(st.integers(min_value=0, max_value=14), max_size=3),
)
def test_backup_prune_is_monotonic_in_keep_last_and_keep_days(
    rows: list[dict[str, object]],
    limits: tuple[int | None, int | None],
    protected_indices: set[int],
) -> None:
    keep_last, keep_days = limits
    now = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)
    protected = {
        str(rows[i]["backup_id"]): f"upgrade u-{i}" for i in protected_indices if i < len(rows)
    }
    base_plan = plan_prune(
        rows,
        BackupRetentionConfig(keep_last=keep_last, keep_days=keep_days),
        now=now,
        protected=protected,
    )
    kept = set(base_plan.keep)

    if keep_last is not None:
        more_last = plan_prune(
            rows,
            BackupRetentionConfig(keep_last=keep_last + 2, keep_days=keep_days),
            now=now,
            protected=protected,
        )
        assert set(more_last.keep) >= kept
    if keep_days is not None:
        more_days = plan_prune(
            rows,
            BackupRetentionConfig(keep_last=keep_last, keep_days=keep_days + 7),
            now=now,
            protected=protected,
        )
        assert set(more_days.keep) >= kept
