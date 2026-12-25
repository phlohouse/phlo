"""Retention on ClickHouse tables: type-aware cutoff, synchronous delete, no history."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from phlo.exceptions import PhloConfigError

from phlo_clickhouse.resource import ClickHouseResource

CUTOFF = datetime(2026, 11, 1, 12, 30, tzinfo=UTC)
COLUMNS = [
    ["id", "Int32"],
    ["ts", "DateTime64(6, 'UTC')"],
    ["day", "Nullable(Date)"],
    ["iso", "LowCardinality(String)"],
    ["amount", "Float64"],
]


class FakeClickHouse(ClickHouseResource):
    """Records statements instead of talking to a server."""

    def __init__(self, columns: list[list[str]], matched: int = 3, other: int = 0) -> None:
        super().__init__()
        self.other = other
        self.columns = columns
        self.matched = matched
        self.statements: list[str] = []

    def _settings(self):  # type: ignore[override]  # reason: test double skips the server
        return SimpleNamespace(clickhouse_db="default")

    def execute(self, sql, params=None, schema=None):  # type: ignore[override]  # reason: test double skips the server
        self.statements.append(sql)
        if "system.columns" in sql:
            assert list(params or []) == ["raw", "events"]
            return self.columns
        if "NOT match(" in sql:
            return [[self.other, "25/12/2026"]]
        return [[self.matched]]

    def command(self, sql):  # type: ignore[override]  # reason: test double skips the server
        self.statements.append(sql)


@pytest.mark.parametrize(
    ("column", "literal"),
    [
        ("ts", "toDateTime64('2026-11-01 12:30:00', 6, 'UTC')"),
        ("day", "toDate('2026-11-01')"),
        ("iso", "'2026-11-01'"),
    ],
)
def test_counts_with_a_cutoff_for_the_columns_type(column: str, literal: str) -> None:
    store = FakeClickHouse(COLUMNS)
    assert store.count_rows_older_than(table_name="raw.events", column=column, cutoff=CUTOFF) == 3
    assert store.statements[-1] == (
        f"SELECT count() FROM `raw`.`events` WHERE `{column}` < {literal}"
    )


def test_delete_is_a_synchronous_mutation() -> None:
    store = FakeClickHouse(COLUMNS)
    assert store.delete_rows_older_than(table_name="raw.events", column="ts", cutoff=CUTOFF) == {
        "rows_deleted": 3
    }
    assert store.statements[-1].startswith("ALTER TABLE `raw`.`events` DELETE WHERE `ts` <")
    assert store.statements[-1].endswith("SETTINGS mutations_sync = 2")


def test_nothing_matched_runs_no_mutation() -> None:
    store = FakeClickHouse(COLUMNS, matched=0)
    assert store.delete_rows_older_than(table_name="raw.events", column="ts", cutoff=CUTOFF) == {
        "rows_deleted": 0
    }
    assert not any(sql.startswith("ALTER") for sql in store.statements)


def test_missing_table_column_or_wrong_type_is_refused() -> None:
    with pytest.raises(LookupError):
        FakeClickHouse([]).count_rows_older_than(
            table_name="raw.events", column="ts", cutoff=CUTOFF
        )
    with pytest.raises(PhloConfigError, match="not in the table"):
        FakeClickHouse(COLUMNS).count_rows_older_than(
            table_name="raw.events", column="nope", cutoff=CUTOFF
        )
    with pytest.raises(PhloConfigError, match="not a date or timestamp"):
        FakeClickHouse(COLUMNS).count_rows_older_than(
            table_name="raw.events", column="amount", cutoff=CUTOFF
        )
    with pytest.raises(ValueError, match="timezone-aware"):
        FakeClickHouse(COLUMNS).count_rows_older_than(
            table_name="raw.events", column="ts", cutoff=CUTOFF.replace(tzinfo=None)
        )
    with pytest.raises(PhloConfigError, match="does not support refs"):
        FakeClickHouse(COLUMNS).count_rows_older_than(
            table_name="raw.events", column="ts", cutoff=CUTOFF, override_ref="dev"
        )


def test_history_expiry_is_a_noop_because_none_is_kept() -> None:
    result = FakeClickHouse(COLUMNS).expire_history(
        table_name="raw.events", older_than_hours=24, dry_run=False
    )
    assert result["status"] == "noop"
    assert result["snapshots_expired"] == 0
    assert "no table history" in result["detail"]


def test_cutoff_is_converted_to_utc() -> None:
    store = FakeClickHouse(COLUMNS)
    local = CUTOFF.astimezone(timezone(timedelta(hours=2)))
    store.count_rows_older_than(table_name="raw.events", column="ts", cutoff=local)
    assert "2026-11-01 12:30:00" in store.statements[-1]


def test_text_that_does_not_sort_by_time_deletes_nothing() -> None:
    store = FakeClickHouse(COLUMNS, other=2)
    with pytest.raises(PhloConfigError, match="25/12/2026"):
        store.delete_rows_older_than(table_name="raw.events", column="iso", cutoff=CUTOFF)
    assert not any(sql.startswith("ALTER") for sql in store.statements)
