"""Property-based tests for short-lived ref naming and scoping."""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest
from hypothesis import given
from hypothesis import strategies as st

from phlo.capabilities.refs import (
    engine_on_ref,
    is_owned_ref,
    is_try_ref,
    is_wap_ref,
    new_try_ref,
    try_ref_created_at,
)
from phlo.exceptions import PhloConfigError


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


@given(
    shared_prefix=st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=45, max_size=80),
    tail_a=st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=1, max_size=12),
    tail_b=st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=1, max_size=12),
)
def test_new_try_ref_keeps_distinguishing_end_of_long_names(
    shared_prefix: str, tail_a: str, tail_b: str
) -> None:
    moment = datetime(2026, 12, 27, 12, 0, 0, tzinfo=UTC)
    ref_a = new_try_ref(f"{shared_prefix}_{tail_a}", moment)
    ref_b = new_try_ref(f"{shared_prefix}_{tail_b}", moment)
    assert (ref_a == ref_b) is (tail_a == tail_b)


@given(suffix=st.text(min_size=1, max_size=30))
def test_engine_on_ref_refuses_try_prefix_and_passes_other_refs_through(suffix: str) -> None:
    engine = object()
    with pytest.raises(PhloConfigError, match="cannot read the private copy"):
        engine_on_ref(engine, "trino", f"try-{suffix}")
    assert engine_on_ref(engine, "trino", f"main-{suffix}") is engine
