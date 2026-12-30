"""A dropped table comes back as it was, for as long as the lakehouse's history holds it."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import pytest
from phlo.capabilities import DroppedTableStore, TableNameTaken
from phlo.exceptions import PhloConfigError

from phlo_ducklake.connection import by_a_person

if TYPE_CHECKING:
    from phlo_ducklake.resource import DuckLakeResource


@pytest.fixture
def lake(store: DuckLakeResource) -> DuckLakeResource:
    _sql(
        store,
        "CREATE SCHEMA lake.shop",
        "CREATE TABLE lake.shop.orders (id INT NOT NULL, state VARCHAR DEFAULT 'new', "
        "made TIMESTAMP DEFAULT now(), lines STRUCT(sku VARCHAR, n INT)[], day DATE)",
        "ALTER TABLE lake.shop.orders SET PARTITIONED BY (year(day), bucket(4, id))",
        "ALTER TABLE lake.shop.orders SET SORTED BY (id DESC, lower(state))",
        "COMMENT ON TABLE lake.shop.orders IS 'What people''s orders hold'",
        "COMMENT ON COLUMN lake.shop.orders.id IS 'The number'",
        "INSERT INTO lake.shop.orders SELECT range, 'paid', now(), [{'sku': 'a', 'n': 1}], "
        "DATE '2026-01-01' FROM range(50)",
        "INSERT INTO lake.shop.orders (id) VALUES (50)",
        "DELETE FROM lake.shop.orders WHERE id = 0",
    )
    return store


def _sql(store: DuckLakeResource, *statements: str) -> list[tuple[Any, ...]]:
    rows: list[tuple[Any, ...]] = []
    with store.connect() as conn:
        for statement in statements:
            rows = conn.execute(statement).fetchall()
    return rows


def _names(store: DuckLakeResource, **options: Any) -> list[str]:
    return [dropped.table for dropped in store.dropped_tables(**options)]


def _undrop(store: DuckLakeResource, table: str, **options: Any) -> str:
    return store.restore_dropped_table(
        dropped=next(store.dropped_tables(table_name=table)), **options
    )


def _about(store: DuckLakeResource) -> list[Any]:
    meta = store.settings.metadata_database()
    return [
        _sql(store, "DESCRIBE lake.shop.orders"),
        _sql(store, "SELECT * FROM lake.shop.orders ORDER BY id"),
        _sql(
            store,
            f"SELECT transform FROM {meta}.ducklake_partition_column JOIN "
            f"{meta}.ducklake_partition_info i USING (partition_id) "
            "WHERE i.end_snapshot IS NULL ORDER BY partition_key_index",
        ),
        _sql(
            store,
            f"SELECT expression, sort_direction FROM {meta}.ducklake_sort_expression JOIN "
            f"{meta}.ducklake_sort_info i USING (sort_id) "
            "WHERE i.end_snapshot IS NULL ORDER BY sort_key_index",
        ),
        _sql(store, "SELECT comment FROM duckdb_tables() WHERE table_name = 'orders'"),
        _sql(
            store,
            "SELECT comment FROM duckdb_columns() WHERE table_name = 'orders' "
            "AND comment IS NOT NULL",
        ),
    ]


def test_a_dropped_table_comes_back_as_it_was(lake: DuckLakeResource) -> None:
    before = _about(lake)
    assert before[2] == [("year",), ("bucket(4)",)]
    assert len(before[3]) == 2
    assert before[5] == [("The number",)]
    _sql(lake, "DROP TABLE lake.shop.orders", "DROP SCHEMA lake.shop")
    [dropped] = lake.dropped_tables()
    assert isinstance(lake, DroppedTableStore)
    assert dropped.table == "shop.orders"
    assert datetime.now(UTC) - dropped.dropped_at < timedelta(minutes=1)

    assert lake.restore_dropped_table(dropped=dropped) == "shop.orders"

    assert _about(lake) == before
    assert _names(lake) == []


def test_its_history_goes_on_before_the_drop(lake: DuckLakeResource) -> None:
    _sql(lake, "ALTER TABLE lake.shop.orders RENAME TO sold")
    older = lake.get_catalog().load_table("shop.sold").snapshots()
    # Some of these are from before it was renamed.
    assert [s.summary.additional_properties["total-records"] for s in older][-4:] == [
        "50",
        "51",
        "50",
        "50",
    ]
    lake.drop_table(table_name="shop.sold")
    _undrop(lake, "shop.sold", as_name="shop.back", by="ann@x.org")

    table = lake.get_catalog().load_table("shop.back")

    assert [s.snapshot_id for s in table.snapshots()][:-1] == [s.snapshot_id for s in older]
    assert table.current_snapshot().summary.additional_properties["phlo.changed_by"] == "ann@x.org"
    assert [field.name for field in table.schema().fields][:2] == ["id", "state"]
    # Forty-nine rows and one more, from before one was deleted.
    lake.rollback_table(table_name="shop.back", snapshot_id=older[-3].snapshot_id, ref="main")
    assert lake.count_rows(table_name="shop.back") == 51


def test_the_history_of_a_table_that_is_built_again_goes_on(lake: DuckLakeResource) -> None:
    _sql(
        lake,
        "CREATE TABLE lake.shop.sales AS SELECT 'York' AS city, 5 AS sold, 1 AS old",
        "ALTER TABLE lake.shop.sales RENAME COLUMN sold TO pieces",
        "CREATE OR REPLACE TABLE lake.shop.sales AS "
        "SELECT 1 AS id, 'York' AS city, 5::BIGINT AS pieces",
        "CREATE OR REPLACE TABLE lake.shop.sales AS "
        "SELECT 7::BIGINT AS pieces, 'Leeds' AS city, 2 AS id",
    )

    table = lake.get_catalog().load_table("shop.sales")
    schemas = table.schemas()
    versions = [
        {field.name: field.field_id for field in schemas[snapshot.schema_id].fields}
        for snapshot in table.snapshots()
    ]
    # A column that stays has one number, whatever its place or type is.
    assert versions == [
        {"city": 1, "sold": 2, "old": 3},
        {"city": 1, "pieces": 2, "old": 3},
        {"id": 4, "city": 1, "pieces": 2},
        {"pieces": 2, "city": 1, "id": 4},
    ]
    lake.rollback_table(
        table_name="shop.sales", snapshot_id=table.snapshots()[2].snapshot_id, ref="main"
    )
    assert _sql(lake, "SELECT id, city, pieces FROM lake.shop.sales") == [(1, "York", 5)]
    # In the version before it, a column had another type.
    with pytest.raises(PhloConfigError, match="'pieces' was INTEGER at snapshot"):
        lake.rollback_table(
            table_name="shop.sales", snapshot_id=table.snapshots()[1].snapshot_id, ref="main"
        )
    assert lake.count_rows(table_name="shop.sales") == 1


def test_a_name_that_is_taken_is_never_overwritten(lake: DuckLakeResource) -> None:
    lake.drop_table(table_name="shop.orders")
    _sql(lake, "CREATE VIEW lake.shop.orders AS SELECT 1 AS one")

    assert lake.names_in_use(["shop.Orders", "shop.never"]) == {"shop.Orders"}
    with pytest.raises(TableNameTaken, match="shop.orders already"):
        _undrop(lake, "shop.orders")
    assert _undrop(lake, "shop.orders", as_name="shop.old_orders") == "shop.old_orders"
    assert lake.count_rows(table_name="shop.old_orders") == 50
    assert _sql(lake, "SELECT * FROM lake.shop.orders") == [(1,)]


def test_only_a_drop_counts_and_only_once(lake: DuckLakeResource) -> None:
    first = lake.count_rows(table_name="shop.orders")
    _sql(
        lake,
        "ALTER TABLE lake.shop.orders RENAME TO sold",
        "CREATE OR REPLACE TABLE lake.shop.sold AS SELECT * FROM lake.shop.sold LIMIT 5",
        "CREATE VIEW lake.shop.seen AS SELECT 1 AS one",
        "DROP VIEW lake.shop.seen",
    )
    assert first == 50
    assert _names(lake) == []

    lake.drop_table(table_name="shop.sold")
    _sql(lake, "CREATE TABLE lake.shop.sold AS SELECT 7 AS seven", "DROP TABLE lake.shop.sold")
    assert _names(lake) == ["shop.sold"]
    _undrop(lake, "shop.sold")
    assert _sql(lake, "SELECT * FROM lake.shop.sold") == [(7,)]
    # The one that was dropped before it is next.
    _undrop(lake, "shop.sold", as_name="shop.sold_before")
    assert lake.count_rows(table_name="shop.sold_before") == 5
    assert _names(lake) == []


def test_the_list_can_be_narrowed(lake: DuckLakeResource) -> None:
    _sql(lake, "CREATE TABLE lake.shop.tmp AS SELECT 1 AS one", "DROP TABLE lake.shop.tmp")
    lake.drop_table(table_name="shop.orders")

    assert _names(lake) == ["shop.orders", "shop.tmp"]
    assert _names(lake, table_name="shop.tmp") == ["shop.tmp"]
    assert _names(lake, ignored=lambda name: name.endswith(".tmp")) == ["shop.orders"]
    assert _names(lake, since=datetime.now(UTC) + timedelta(hours=1)) == []


def test_a_table_is_gone_once_the_history_is(lake: DuckLakeResource) -> None:
    lake.drop_table(table_name="shop.orders")
    [dropped] = lake.dropped_tables()
    _sql(lake, "CREATE TABLE lake.shop.other AS SELECT 1 AS one")
    lake.vacuum(table_name="shop.other", retain_hours=0)

    assert _names(lake) == []
    with pytest.raises(LookupError):
        lake.restore_dropped_table(dropped=dropped)


def test_the_rows_outlive_the_history_they_came_from(lake: DuckLakeResource) -> None:
    lake.drop_table(table_name="shop.orders")
    _undrop(lake, "shop.orders")

    lake.vacuum(table_name="shop.orders", retain_hours=0)

    assert lake.count_rows(table_name="shop.orders") == 50


def test_a_protected_lake_refuses(lake: DuckLakeResource, monkeypatch) -> None:
    from phlo.plugins import observatory_settings

    lake.drop_table(table_name="shop.orders")
    settings = observatory_settings.get_operational_settings().model_copy(
        update={"protect_main": True}
    )
    monkeypatch.setattr(observatory_settings, "get_operational_settings", lambda: settings)

    with pytest.raises(PermissionError):
        _undrop(lake, "shop.orders")


def test_a_note_of_another_tool_is_read_whatever_is_in_it() -> None:
    assert by_a_person('{"changed_with": "sql", "tags": ["a"], "more": {}}')
    assert not by_a_person('{"tags": ["a"], "more": {}}')
    assert not by_a_person('["changed_with"]')
