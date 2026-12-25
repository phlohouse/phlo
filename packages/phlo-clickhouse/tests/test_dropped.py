"""Bringing back a table while ClickHouse still has its files."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from phlo.capabilities.interfaces import DroppedTableStore, TableNameTaken
from phlo.exceptions import PhloConfigError

from phlo_clickhouse.resource import ClickHouseResource

DROPPED = datetime(2026, 12, 25, 14, 33, tzinfo=UTC)
UNTIL = int((DROPPED + timedelta(minutes=8)).timestamp())


class FakeClickHouse(ClickHouseResource):
    """Answers what a server says about its tables, and keeps what it was told to do."""

    def __init__(self) -> None:
        super().__init__()
        self.there: set[tuple[str, ...]] = set()
        self.did: list[str] = []

    def execute(self, sql, params=None, schema=None):  # type: ignore[override]  # reason: test double skips the server
        if "system.dropped_tables" in sql:
            assert "FROM system.databases" in sql
            return [
                ["raw", "_tmp_replace_1", "u3", UNTIL, 480],
                ["raw", ".inner_id.0b1c", "u4", UNTIL, 480],
                ["raw", "orders", "u2", UNTIL, 480],
                ["raw", "orders", "u1", UNTIL - 60, 480],
                ["raw", "items", "u0", UNTIL - 120, 480],
            ]
        return [[1]] if tuple(params or ()) in self.there else []

    def command(self, sql):  # type: ignore[override]  # reason: test double skips the server
        self.did.append(sql)


def test_the_latest_drop_of_each_name_says_when_it_goes_for_good() -> None:
    store = FakeClickHouse()
    assert isinstance(store, DroppedTableStore)
    orders, items = store.dropped_tables()
    assert (orders.table, orders.drop_id, orders.dropped_at) == ("raw.orders", "u2", DROPPED)
    assert orders.kept_until == DROPPED + timedelta(minutes=8)
    assert items.table == "raw.items"
    assert [one.table for one in store.dropped_tables(since=DROPPED)] == ["raw.orders"]
    assert [one.table for one in store.dropped_tables(ignored="raw.orders".__eq__)] == ["raw.items"]
    with pytest.raises(PhloConfigError, match="does not support refs"):
        store.dropped_tables(override_ref="dev")


def test_it_comes_back_under_its_own_name_or_another() -> None:
    store = FakeClickHouse()
    [orders] = store.dropped_tables(table_name="raw.orders")
    assert store.restore_dropped_table(dropped=orders) == "raw.orders"
    assert store.did == ["UNDROP TABLE `raw`.`orders` UUID 'u2'"]
    store.did.clear()
    assert store.restore_dropped_table(dropped=orders, as_name="old.orders") == "old.orders"
    assert store.did[1:] == [
        "CREATE DATABASE IF NOT EXISTS `old`",
        "RENAME TABLE `raw`.`orders` TO `old`.`orders`",
    ]


def test_a_name_in_use_or_a_table_that_is_gone_changes_nothing() -> None:
    store = FakeClickHouse()
    newest, _ = store.dropped_tables()
    older = next(store.dropped_tables(table_name="raw.items"))
    store.there = {("raw", "orders")}
    assert store.names_in_use(["raw.orders", "raw.items"]) == {"raw.orders"}
    # ClickHouse needs the old name for a moment, also when the table gets another.
    for name, said in ((None, "already.$"), ("raw.other", "rename it")):
        with pytest.raises(TableNameTaken, match=f"raw.orders .*{said}"):
            store.restore_dropped_table(dropped=newest, as_name=name)
    gone = type(older)("raw.items", "u9", DROPPED)
    with pytest.raises(LookupError, match="few minutes"):
        store.restore_dropped_table(dropped=gone)
    assert store.did == []
