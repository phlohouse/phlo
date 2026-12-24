"""Verify apply_partition_scope SQL rewriting: WHERE injection, AND
composition with existing filters, and rolling-window date bounds."""

from __future__ import annotations

import importlib
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from phlo_pandera.partitioning import PartitionScope, apply_partition_scope


@pytest.mark.parametrize(
    ("sql", "expected"),
    [
        (
            "SELECT * FROM some_table",
            "SELECT * FROM some_table\nWHERE _phlo_partition_date = '2024-01-02'",
        ),
        (
            "SELECT * FROM some_table\nWHERE x = 1",
            "SELECT * FROM some_table\nWHERE x = 1\nAND _phlo_partition_date = '2024-01-02'",
        ),
    ],
    ids=["adds-where", "appends-and"],
)
def test_apply_partition_scope_predicates(sql: str, expected: str) -> None:
    """Partition key scope adds WHERE, or AND when the query already filters."""

    scope = PartitionScope(
        partition_key="2024-01-02",
        partition_column="_phlo_partition_date",
        rolling_window_days=7,
        full_table=False,
    )
    assert apply_partition_scope(sql, scope=scope) == expected


def test_apply_partition_scope_compares_other_columns_as_dates() -> None:
    """Only phlo's own partition column is stored as text."""

    scope = PartitionScope(
        partition_key="2024-01-02",
        partition_column="event_date",
        rolling_window_days=None,
        full_table=False,
    )
    assert (
        apply_partition_scope("SELECT * FROM t", scope=scope)
        == "SELECT * FROM t\nWHERE event_date = DATE '2024-01-02'"
    )


def test_apply_partition_scope_rolling_window(monkeypatch) -> None:
    """Verify rolling window scope uses today's date minus window days."""

    requested_zones: list[object] = []

    class _DateTime(datetime):
        """Deterministic datetime replacement for rolling window tests."""

        @classmethod
        def now(cls, tz=None):  # type: ignore[override]  # reason: test double narrows the now() signature
            """Return a fixed instant for reproducible assertions."""

            requested_zones.append(tz)
            return cls(2024, 1, 10, 12, tzinfo=tz)

    module = importlib.import_module("phlo.helpers.partitions")
    monkeypatch.setattr(module, "datetime", _DateTime)

    scope = PartitionScope(
        partition_key=None,
        partition_column="_phlo_partition_date",
        rolling_window_days=7,
        full_table=False,
    )
    assert (
        apply_partition_scope("SELECT * FROM some_table", scope=scope)
        == "SELECT * FROM some_table\nWHERE _phlo_partition_date >= '2024-01-03'"
    )
    assert requested_zones == [ZoneInfo("UTC")]


def test_apply_partition_scope_full_table_noop() -> None:
    """Verify full-table scope leaves SQL unchanged."""

    scope = PartitionScope(
        partition_key="2024-01-02",
        partition_column="_phlo_partition_date",
        rolling_window_days=7,
        full_table=True,
    )
    assert (
        apply_partition_scope("SELECT * FROM some_table", scope=scope) == "SELECT * FROM some_table"
    )


def test_own_partition_column_is_compared_as_text() -> None:
    """Phlo's column holds ISO text in every store; other columns stay dates."""

    def scoped(column: str) -> str:
        scope = PartitionScope(
            partition_key="2024-01-02",
            partition_column=column,
            rolling_window_days=None,
            full_table=False,
        )
        return apply_partition_scope("SELECT 1", scope=scope).splitlines()[1]

    assert scoped("_phlo_partition_date") == "WHERE _phlo_partition_date = '2024-01-02'"
    assert scoped("event_date") == "WHERE event_date = DATE '2024-01-02'"


def test_rolling_window_keeps_rows_of_an_unpartitioned_load() -> None:
    """The default window of a quality rule covers a table loaded without partitions."""

    import duckdb

    scope = PartitionScope(
        partition_key=None,
        partition_column="_phlo_partition_date",
        rolling_window_days=7,
        full_table=False,
    )
    with duckdb.connect() as conn:
        conn.execute("CREATE TABLE t AS SELECT 'unpartitioned' AS _phlo_partition_date")
        sql = apply_partition_scope("SELECT count(*) FROM t", scope=scope)
        assert conn.execute(sql).fetchone() == (1,)
