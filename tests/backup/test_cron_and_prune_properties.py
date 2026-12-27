"""Property-based tests for backup cron schedules and retention pruning."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from hypothesis import given, settings
from hypothesis import strategies as st

from phlo.backup.cron import parse as parse_cron
from phlo.backup.prune import plan as plan_prune
from phlo.config_schema import BackupRetentionConfig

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
    assert skipped.next_instant(before_gap, ny) == datetime(2026, 3, 8, 7, 0, tzinfo=UTC)

    # 2026-11-01 01:30 happens twice in America/New_York (fall back 02:00 EDT -> 01:00 EST).
    repeated = parse_cron("30 1 * * *")
    before_fold = datetime(2026, 11, 1, 5, 0, tzinfo=UTC)  # 01:00 EDT
    assert repeated.next_instant(before_fold, ny) == datetime(2026, 11, 1, 6, 30, tzinfo=UTC)


# -- backup.prune -------------------------------------------------------------


def _backup_rows_strategy() -> st.SearchStrategy[list[dict[str, object]]]:
    base = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)
    row = st.fixed_dictionaries(
        {
            # Include exact day boundaries (0, 24*d) as well as +/- 1 second offsets.
            "age_seconds": st.one_of(
                st.integers(min_value=0, max_value=45 * 86_400),
                st.sampled_from([0, 86_399, 86_400, 86_401, 7 * 86_400 - 1, 7 * 86_400]),
            ),
            "readable": st.booleans(),
            "damaged": st.booleans(),
        }
    )

    def build(items: list[dict[str, object]]) -> list[dict[str, object]]:
        rows: list[dict[str, object]] = []
        for idx, item in enumerate(items):
            created = base - timedelta(seconds=int(item["age_seconds"]))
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


def _reference_kept(
    rows: list[dict[str, object]],
    *,
    keep_last: int | None,
    keep_days: int | None,
    now: datetime,
    protected: dict[str, str],
) -> set[str]:
    """Independent model of the documented retention rules in ``phlo.backup.prune``."""
    ordered = sorted(rows, key=lambda r: str(r["backup_id"]), reverse=True)
    whole_ids = [str(r["backup_id"]) for r in ordered if r.get("readable") and not r.get("damaged")]
    newest_whole = whole_ids[0] if whole_ids else None
    keep_last_ids = set(whole_ids[:keep_last]) if keep_last is not None else set()

    kept: set[str] = set()
    for row in ordered:
        bid = str(row["backup_id"])
        created = datetime.fromisoformat(str(row["created_at"]))
        if not row.get("readable"):
            kept.add(bid)
            continue
        young = keep_days is not None and (now - created) < timedelta(days=keep_days)
        only_damaged = bool(row.get("damaged")) and newest_whole is None
        if bid in keep_last_ids or young or bid == newest_whole or only_damaged or bid in protected:
            kept.add(bid)
    return kept


@given(
    rows=_backup_rows_strategy(),
    limits=st.one_of(
        st.tuples(st.integers(min_value=1, max_value=10), st.none()),
        st.tuples(st.none(), st.integers(min_value=1, max_value=45)),
        st.tuples(st.integers(min_value=1, max_value=10), st.integers(min_value=1, max_value=45)),
    ),
    protected_indices=st.sets(st.integers(min_value=0, max_value=14), max_size=3),
)
def test_backup_prune_matches_documented_rules_and_is_monotonic(
    rows: list[dict[str, object]],
    limits: tuple[int | None, int | None],
    protected_indices: set[int],
) -> None:
    keep_last, keep_days = limits
    now = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)
    protected = {
        str(rows[i]["backup_id"]): f"upgrade u-{i}" for i in protected_indices if i < len(rows)
    }
    policy = BackupRetentionConfig(keep_last=keep_last, keep_days=keep_days)
    result = plan_prune(rows, policy, now=now, protected=protected)

    expected_kept = _reference_kept(
        rows, keep_last=keep_last, keep_days=keep_days, now=now, protected=protected
    )
    all_ids = {str(row["backup_id"]) for row in rows}
    assert set(result.keep) == expected_kept
    assert set(result.delete) == all_ids - expected_kept

    if keep_last is not None:
        more_last = plan_prune(
            rows,
            BackupRetentionConfig(keep_last=keep_last + 2, keep_days=keep_days),
            now=now,
            protected=protected,
        )
        assert set(more_last.keep) >= expected_kept
    if keep_days is not None:
        more_days = plan_prune(
            rows,
            BackupRetentionConfig(keep_last=keep_last, keep_days=keep_days + 7),
            now=now,
            protected=protected,
        )
        assert set(more_days.keep) >= expected_kept
