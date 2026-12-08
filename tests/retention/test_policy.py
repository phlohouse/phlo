"""The retention policy argument: validation, defaults and recorded metadata."""

from __future__ import annotations

from datetime import timedelta

import pytest

from phlo.exceptions import PhloConfigError
from phlo.retention import (
    RETENTION_METADATA_KEY,
    format_duration,
    normalize_retention,
    parse_duration,
    retention_metadata,
)


def test_default_is_off() -> None:
    assert normalize_retention(None) is None
    assert retention_metadata(None, ["raw.events"]) == {}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("400d", timedelta(days=400)),
        ("36h", timedelta(hours=36)),
        ("2w", timedelta(weeks=2)),
        ("90m", timedelta(minutes=90)),
        (" 7d ", timedelta(days=7)),
    ],
)
def test_parse_duration(text: str, expected: timedelta) -> None:
    assert parse_duration(text) == expected


@pytest.mark.parametrize("bad", ["", "d", "1.5d", "-3d", "0d", "ten days", 30, None])
def test_parse_duration_rejects_malformed(bad: object) -> None:
    with pytest.raises(PhloConfigError):
        parse_duration(bad)


def test_format_duration_round_trips() -> None:
    assert format_duration(timedelta(days=400)) == "400d"
    assert format_duration(timedelta(days=14)) == "14d"
    assert format_duration(timedelta(hours=36)) == "36h"


def test_policy_with_snapshots() -> None:
    policy = normalize_retention({"column": "event_ts", "keep": "400d", "snapshots": "30d"})
    assert policy is not None
    assert policy.keep == timedelta(days=400)
    assert policy.snapshots == timedelta(days=30)
    assert retention_metadata(policy, ["raw.events"]) == {
        RETENTION_METADATA_KEY: {
            "column": "event_ts",
            "keep": "400d",
            "snapshots": "30d",
            "tables": ["raw.events"],
        }
    }


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ({"keep": "30d"}, "column"),
        ({"column": "ts"}, "keep"),
        ({"column": "ts; drop", "keep": "30d"}, "column"),
        ({"column": "ts", "keep": "30d", "extra": 1}, "unknown"),
        ("event_ts", "mapping"),
        ({"column": "ts", "keep": "30d", "store": "ice berg"}, "store"),
        ({"column": "ts", "keep": "30d", "store": 3}, "store"),
    ],
)
def test_invalid_policies_fail_at_declaration(value: object, message: str) -> None:
    with pytest.raises(PhloConfigError, match=message):
        normalize_retention(value)  # type: ignore[arg-type] # reason: deliberately malformed policy


def test_snapshots_below_the_recommended_floor_is_kept_with_a_warning(caplog) -> None:
    # An explicit choice is the user's to make: warn, never refuse.
    policy = normalize_retention({"column": "ts", "keep": "30d", "snapshots": "1d"})
    assert policy is not None
    assert policy.snapshots == timedelta(days=1)
    assert "retention_snapshots_below_recommended_floor" in caplog.text


def test_store_is_kept_and_recorded() -> None:
    policy = normalize_retention({"column": "ts", "keep": "30d", "store": "clickhouse"})
    assert policy is not None and policy.store == "clickhouse"
    assert policy.to_metadata() == {"column": "ts", "keep": "30d", "store": "clickhouse"}
