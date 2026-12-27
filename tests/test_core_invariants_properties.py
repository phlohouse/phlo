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
    TRY_REF_PREFIX,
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
    assert ref.startswith(TRY_REF_PREFIX)
    assert is_try_ref(ref)
    assert is_owned_ref(ref)
    assert not is_wap_ref(ref)
    assert try_ref_created_at(ref) == created_at.astimezone(UTC).replace(microsecond=0)


@given(ref=st.one_of(st.none(), st.text(max_size=60)))
def test_is_owned_ref_matches_wap_or_try(ref: str | None) -> None:
    assert is_owned_ref(ref) is (is_wap_ref(ref) or is_try_ref(ref))


@given(ref=st.text(min_size=1, max_size=40))
def test_engine_on_ref_refuses_try_refs_when_engine_cannot_scope(ref: str) -> None:
    engine = object()
    if is_try_ref(ref):
        with pytest.raises(PhloConfigError, match="cannot read the private copy"):
            engine_on_ref(engine, "trino", ref)
    else:
        assert engine_on_ref(engine, "trino", ref) is engine


# -- backup.cron --------------------------------------------------------------


_CRON_EXPR = st.one_of(
    st.sampled_from(["@hourly", "@daily", "@midnight", "@weekly", "@monthly"]),
    st.builds(
        lambda m, h, d, mo, w: f"{m} {h} {d} {mo} {w}",
        st.one_of(
            st.just("*"), st.integers(0, 59).map(str), st.sampled_from(["*/5", "*/15", "0,30"])
        ),
        st.one_of(st.just("*"), st.integers(0, 23).map(str), st.sampled_from(["*/6", "0,12"])),
        st.one_of(st.just("*"), st.integers(1, 28).map(str)),
        st.one_of(st.just("*"), st.integers(1, 12).map(str)),
        st.one_of(st.just("*"), st.integers(0, 6).map(str)),
    ),
)


@settings(max_examples=60)
@given(
    expr=_CRON_EXPR,
    moment=st.datetimes(
        min_value=datetime.fromisoformat("2024-01-01T00:00:00"),
        max_value=datetime.fromisoformat("2027-12-31T23:59:00"),
    ),
)
def test_cron_next_and_previous_satisfy_ordering_and_matches(expr: str, moment: datetime) -> None:
    schedule = parse_cron(expr)
    nxt = schedule.next_after(moment)
    prev = schedule.previous_at_or_before(moment)

    assert nxt > moment.replace(second=0, microsecond=0)
    assert schedule.matches(nxt)
    assert prev <= moment.replace(second=0, microsecond=0)
    assert schedule.matches(prev)
    whole = moment.replace(second=0, microsecond=0)
    if schedule.matches(whole):
        assert prev == whole


@settings(max_examples=30)
@given(
    expr=st.sampled_from(["0 * * * *", "30 2 * * *", "0 1 * * *", "*/30 * * * *"]),
    zone_name=st.sampled_from(["UTC", "America/New_York", "Europe/London"]),
    at=st.datetimes(
        min_value=datetime.fromisoformat("2026-03-01T00:00:00"),
        max_value=datetime.fromisoformat("2026-11-15T00:00:00"),
        timezones=st.just(UTC),
    ),
)
def test_cron_zoned_instants_bracket_utc_moment_across_dst(
    expr: str, zone_name: str, at: datetime
) -> None:
    schedule = parse_cron(expr)
    zone = ZoneInfo(zone_name)
    nxt = schedule.next_instant(at, zone)
    prev = schedule.latest_instant(at, zone)

    assert nxt.tzinfo == UTC and nxt > at
    assert prev.tzinfo == UTC and prev <= at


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
def test_backup_prune_invariants_and_monotonicity(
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

    all_ids = {str(row["backup_id"]) for row in rows}
    kept = set(result.keep)
    deleted = set(result.delete)

    # Exact partition of all backups.
    assert kept | deleted == all_ids
    assert kept & deleted == set()

    # Protected and unreadable backups are never deleted.
    assert set(protected) <= kept
    unreadable = {str(row["backup_id"]) for row in rows if not row["readable"]}
    assert unreadable <= kept

    # The newest whole readable backup is never deleted.
    whole = sorted(
        (str(row["backup_id"]) for row in rows if row["readable"] and not row["damaged"]),
        reverse=True,
    )
    if whole:
        assert whole[0] in kept

    # Monotonicity: a more generous keep_last or keep_days never deletes more.
    if keep_last is not None:
        generous = plan_prune(
            rows,
            BackupRetentionConfig(keep_last=keep_last + 2, keep_days=keep_days),
            now=now,
            protected=protected,
        )
        assert set(generous.keep) >= kept
    if keep_days is not None:
        generous = plan_prune(
            rows,
            BackupRetentionConfig(keep_last=keep_last, keep_days=keep_days + 7),
            now=now,
            protected=protected,
        )
        assert set(generous.keep) >= kept
