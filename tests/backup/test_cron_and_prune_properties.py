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


_CRON_EXPR = st.one_of(
    st.builds(
        lambda m, h: f"{m} {h} * * *",
        st.integers(min_value=0, max_value=59),
        st.integers(min_value=0, max_value=23),
    ),
    st.builds(
        lambda step, h: f"*/{step} {h} * * *",
        st.sampled_from([5, 10, 15, 20, 30]),
        st.one_of(st.just("*"), st.integers(min_value=0, max_value=23).map(str)),
    ),
    st.builds(
        lambda m, h, dow: f"{m} {h} * * {dow}",
        st.integers(min_value=0, max_value=59),
        st.integers(min_value=0, max_value=23),
        st.sampled_from(["0", "1-5", "0,6", "1,3,5"]),
    ),
)


@settings(max_examples=60)
@given(
    expression=_CRON_EXPR,
    moment=st.datetimes(
        min_value=datetime.fromisoformat("2025-01-01T00:00:00"),
        max_value=datetime.fromisoformat("2027-12-31T23:59:00"),
    ),
)
def test_cron_next_and_previous_agree_with_brute_force_minute_scan(
    expression: str, moment: datetime
) -> None:
    """Brute-force minute scan oracle for arbitrary 5-field cron expressions."""
    schedule = parse_cron(expression)
    whole = moment.replace(second=0, microsecond=0)

    expected_next = whole + timedelta(minutes=1)
    while not schedule.matches(expected_next):
        expected_next += timedelta(minutes=1)
    assert schedule.next_after(moment) == expected_next

    expected_prev = whole
    while not schedule.matches(expected_prev):
        expected_prev -= timedelta(minutes=1)
    assert schedule.previous_at_or_before(moment) == expected_prev


@settings(max_examples=40)
@given(
    zone_name=st.sampled_from(["America/New_York", "Europe/London"]),
    anchor=st.sampled_from(
        [
            datetime(2026, 3, 8, 5, 0, tzinfo=UTC),  # US spring forward
            datetime(2026, 3, 29, 0, 0, tzinfo=UTC),  # UK spring forward
            datetime(2026, 10, 25, 0, 0, tzinfo=UTC),  # UK fall back
            datetime(2026, 11, 1, 4, 0, tzinfo=UTC),  # US fall back
        ]
    ),
    offset_minutes=st.integers(min_value=0, max_value=240),
    minute=st.sampled_from([0, 15, 30, 45]),
    hour=st.sampled_from([0, 1, 2, 3]),
)
def test_cron_zoned_instants_are_consistent_across_dst_transitions(
    zone_name: str, anchor: datetime, offset_minutes: int, minute: int, hour: int
) -> None:
    """next_instant and latest_instant bracket the instant cleanly across DST gaps and folds."""
    zone = ZoneInfo(zone_name)
    schedule = parse_cron(f"{minute} {hour} * * *")
    instant = anchor + timedelta(minutes=offset_minutes)

    nxt = schedule.next_instant(instant, zone)
    prev = schedule.latest_instant(instant, zone)

    assert prev <= instant < nxt
    assert schedule.latest_instant(nxt, zone) == nxt
    assert schedule.next_instant(prev, zone) == nxt
    # Between consecutive daily runs in DST zones, elapsed UTC time is 23h, 24h, or 25h.
    assert timedelta(hours=23) <= (nxt - prev) <= timedelta(hours=25)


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
