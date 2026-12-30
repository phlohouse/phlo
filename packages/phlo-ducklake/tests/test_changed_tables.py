"""Tables whose columns, rows or names changed: what a write, rollback or copy does with them."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime, time
from pathlib import Path
from typing import TYPE_CHECKING, Any

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from phlo.capabilities.change_merge import ChangeMergePolicy
from phlo.capabilities.refs import new_try_ref
from phlo.exceptions import PhloConfigError

from phlo_ducklake import connection
from phlo_ducklake import resource as resource_module
from phlo_ducklake.copies import copy_settings
from phlo_ducklake.names import TableName
from phlo_ducklake.resource import DuckLakeResource

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from phlo_ducklake.settings import DuckLakeSettings

CUTOFF = datetime(2026, 1, 1, tzinfo=UTC)
ORDERS = pa.schema([("id", pa.int64()), ("qty", pa.int64()), ("discount", pa.int64())])


def _file(tmp_path: Path, table: pa.Table | dict[str, Any]) -> Path:
    path = tmp_path / f"{len(list(tmp_path.glob('*.parquet')))}.parquet"
    pq.write_table(table if isinstance(table, pa.Table) else pa.table(table), path)
    return path


def _sql(store: DuckLakeResource, *statements: str) -> list[tuple[Any, ...]]:
    rows: list[tuple[Any, ...]] = []
    with store.connect() as conn:
        for statement in statements:
            rows = conn.execute(statement).fetchall()
    return rows


def _now(store: DuckLakeResource) -> str:
    return str(_sql(store, "SELECT max(snapshot_id) FROM lake.snapshots()")[0][0])


def _columns(store: DuckLakeResource, table: str) -> list[tuple[str, str]]:
    return [(row[0], row[1]) for row in _sql(store, f"DESCRIBE {table}")]


@pytest.fixture
def orders(store: DuckLakeResource, tmp_path: Path) -> DuckLakeResource:
    store.ensure_table(table_name="raw.orders", schema=ORDERS)
    store.append_parquet(
        table_name="raw.orders",
        data_path=_file(tmp_path, {"id": [1], "qty": [5], "discount": [7]}),
    )
    return store


# -- Rollback ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("changes", "columns", "row"),
    [
        (["ADD COLUMN price BIGINT"], "id, qty, discount, price", (1, 5, 7, None)),
        (
            ["DROP COLUMN discount", "ADD COLUMN price BIGINT"],
            "id, qty, price, discount",
            (1, 5, None, 7),
        ),
        (["RENAME COLUMN qty TO amount"], "id, amount, discount", (1, 5, 7)),
        (
            ["RENAME COLUMN qty TO old_qty", "ADD COLUMN qty BIGINT"],
            "id, old_qty, discount, qty",
            (1, 5, 7, None),
        ),
        (["DROP COLUMN discount", "ADD COLUMN discount BIGINT"], "id, qty, discount", (1, 5, 7)),
    ],
)
def test_a_rollback_puts_each_value_in_its_own_column(
    orders: DuckLakeResource, changes: list[str], columns: str, row: tuple[Any, ...]
) -> None:
    before = _now(orders)
    _sql(orders, *(f"ALTER TABLE lake.raw.orders {change}" for change in changes))
    _sql(orders, "DELETE FROM lake.raw.orders")

    orders.rollback_to_snapshot(table_name="raw.orders", snapshot_id=before)

    assert _sql(orders, "FROM lake.raw.orders") == [row]
    assert [name for name, _type in _columns(orders, "lake.raw.orders")] == columns.split(", ")


def test_a_rollback_refuses_a_column_that_is_another_type_now(orders: DuckLakeResource) -> None:
    before = _now(orders)
    _sql(
        orders,
        "ALTER TABLE lake.raw.orders DROP COLUMN qty",
        "ALTER TABLE lake.raw.orders ADD COLUMN qty VARCHAR",
        "UPDATE lake.raw.orders SET qty = 'many'",
    )
    with pytest.raises(PhloConfigError, match="'qty' was BIGINT .* is VARCHAR now"):
        orders.rollback_to_snapshot(table_name="raw.orders", snapshot_id=before)
    assert _sql(orders, "SELECT id, discount, qty FROM lake.raw.orders") == [(1, 7, "many")]


def test_a_rollback_refuses_a_column_whose_name_another_one_has_now(
    orders: DuckLakeResource,
) -> None:
    before = _now(orders)
    _sql(
        orders,
        "ALTER TABLE lake.raw.orders DROP COLUMN qty",
        "ALTER TABLE lake.raw.orders RENAME COLUMN discount TO qty",
    )
    with pytest.raises(PhloConfigError, match="'qty' was dropped .* 'discount' has its name now"):
        orders.rollback_to_snapshot(table_name="raw.orders", snapshot_id=before)
    assert _sql(orders, "SELECT id, qty FROM lake.raw.orders") == [(1, 7)]


def test_a_rollback_goes_past_a_drop_that_was_undone(orders: DuckLakeResource) -> None:
    before = _now(orders)
    _sql(
        orders,
        "ALTER TABLE lake.raw.orders DROP COLUMN qty",
        "UPDATE lake.raw.orders SET discount = 8",
        "DROP TABLE lake.raw.orders",
    )
    orders.restore_dropped_table(dropped=next(orders.dropped_tables(table_name="raw.orders")))
    orders.rollback_to_snapshot(table_name="raw.orders", snapshot_id=before)
    assert _sql(orders, "SELECT id, qty, discount FROM lake.raw.orders") == [(1, 5, 7)]


def test_a_rollback_to_before_the_table_is_refused(orders: DuckLakeResource) -> None:
    with pytest.raises(LookupError, match="did not exist at snapshot 0"):
        orders.rollback_to_snapshot(table_name="raw.orders", snapshot_id="0")
    assert _sql(orders, "SELECT count(*) FROM lake.raw.orders") == [(1,)]


# -- Retention --------------------------------------------------------------


def _people(store: DuckLakeResource, tmp_path: Path, rows: int) -> None:
    schema = pa.schema([("id", pa.int64()), ("ts", pa.timestamp("us", tz="UTC"))])
    store.ensure_table(table_name="raw.people", schema=schema)
    old, new = datetime(2020, 1, 1, tzinfo=UTC), datetime(2026, 12, 1, tzinfo=UTC)
    store.append_parquet(
        table_name="raw.people",
        data_path=_file(
            tmp_path,
            pa.table({"id": range(rows), "ts": [old, *[new] * (rows - 1)]}, schema=schema),
        ),
    )


def _old_rows_on_disk(store: DuckLakeResource) -> int:
    found = 0
    for path in Path(store.settings.data_path()).rglob("raw/people/**/*.parquet"):
        if "ts" in pq.read_schema(path).names:
            found += sum(
                value < CUTOFF for value in pq.read_table(path).column("ts").to_pylist() if value
            )
    return found


def test_expired_rows_leave_the_files_that_the_table_still_reads(
    store: DuckLakeResource, tmp_path: Path
) -> None:
    _people(store, tmp_path, 5000)
    store.delete_rows_older_than(table_name="raw.people", column="ts", cutoff=CUTOFF)
    assert _old_rows_on_disk(store) == 1

    store.expire_history(table_name="raw.people", older_than_hours=0, dry_run=True)
    assert _old_rows_on_disk(store) == 1
    store.expire_history(table_name="raw.people", older_than_hours=0, dry_run=False)
    store.vacuum(table_name="raw.people", retain_hours=0)

    assert _old_rows_on_disk(store) == 0
    assert _sql(store, "SELECT count(*), min(id) FROM lake.raw.people") == [(4999, 1)]
    # Nothing is left to write out, so the next run adds no version.
    before = _now(store)
    store.expire_history(table_name="raw.people", older_than_hours=0, dry_run=False)
    assert _now(store) == before


def test_a_few_rows_kept_in_the_catalogue_leave_it_too(
    store: DuckLakeResource, tmp_path: Path
) -> None:
    _people(store, tmp_path, 3)
    store.delete_rows_older_than(table_name="raw.people", column="ts", cutoff=CUTOFF)
    store.expire_history(table_name="raw.people", older_than_hours=0, dry_run=False)
    store.vacuum(table_name="raw.people", retain_hours=0)
    assert _old_rows_on_disk(store) == 0
    metadata = store.settings.metadata_database()
    held = _sql(store, f"SELECT table_name FROM {metadata}.ducklake_inlined_data_tables")
    for (table,) in held:
        assert _sql(store, f"SELECT count(*) FROM {metadata}.{table} WHERE id = 0") == [(0,)]
    assert _sql(store, "SELECT count(*) FROM lake.raw.people") == [(2,)]


def test_a_private_copy_still_reads_the_rows_that_live_data_let_go(
    store: DuckLakeResource, tmp_path: Path
) -> None:
    _people(store, tmp_path, 5000)
    ref = new_try_ref("people", datetime.now(UTC))
    store.create_lake_copy(ref, source="main")
    copy = DuckLakeResource(copy_settings(store.settings, ref))
    store.delete_rows_older_than(table_name="raw.people", column="ts", cutoff=CUTOFF)
    store.expire_history(table_name="raw.people", older_than_hours=0, dry_run=False)
    store.vacuum(table_name="raw.people", retain_hours=0)
    assert _sql(copy, "SELECT count(ts) FROM lake.raw.people") == [(5000,)]
    assert _sql(store, "SELECT count(ts) FROM lake.raw.people") == [(4999,)]


def test_text_that_is_not_an_iso_date_deletes_nothing(
    store: DuckLakeResource, tmp_path: Path
) -> None:
    store.ensure_table(table_name="raw.t", schema=pa.schema([("day", pa.string())]))
    store.append_parquet(
        table_name="raw.t",
        data_path=_file(tmp_path, {"day": ["2020-01-01", None, "2026-12-01T10:00:00"]}),
    )
    assert store.count_rows_older_than(table_name="raw.t", column="day", cutoff=CUTOFF) == 1
    store.append_parquet(table_name="raw.t", data_path=_file(tmp_path, {"day": ["25/12/2026"]}))
    for run in (store.count_rows_older_than, store.delete_rows_older_than):
        with pytest.raises(PhloConfigError, match=r"raw\.t\.day has 1 value\(s\)"):
            run(table_name="raw.t", column="day", cutoff=CUTOFF)
    assert _sql(store, "SELECT count(*) FROM lake.raw.t") == [(4,)]


# -- Writers at the same time -----------------------------------------------


@pytest.mark.parametrize(
    "write",
    [
        lambda store: store.delete_rows(table_name="raw.orders", predicate="id = 1"),
        lambda store: store.rollback_to_snapshot(table_name="raw.orders", snapshot_id="3"),
        lambda store: store.delete_rows_older_than(
            table_name="raw.orders", column="day", cutoff=CUTOFF
        ),
    ],
)
def test_a_change_that_lost_a_race_is_made_again(
    orders: DuckLakeResource,
    monkeypatch: pytest.MonkeyPatch,
    write: Callable[[DuckLakeResource], Any],
) -> None:
    _sql(orders, "ALTER TABLE lake.raw.orders ADD COLUMN day DATE")
    monkeypatch.setattr(connection, "_backoff_sleep", lambda _: None)
    real = resource_module._labelled_transaction
    tries: list[str] = []

    @contextmanager
    def loses_once(conn: Any, catalog: str, name: TableName, operation: str) -> Iterator[None]:
        with real(conn, catalog, name, operation):
            yield
            tries.append(operation)
            if len(tries) == 1:
                raise duckdb.TransactionException("Failed to commit DuckLake transaction.")

    monkeypatch.setattr(resource_module, "_labelled_transaction", loses_once)
    write(orders)
    assert len(tries) == 2


# -- Loads ------------------------------------------------------------------


def test_a_null_merge_key_is_refused(orders: DuckLakeResource, tmp_path: Path) -> None:
    staged = _file(
        tmp_path,
        pa.table({"id": [1, None, None], "qty": [1, 2, 3], "discount": [0, 0, 0]}, schema=ORDERS),
    )
    with pytest.raises(PhloConfigError, match=r"'id' is null in 2 staged row"):
        orders.merge_parquet(table_name="raw.orders", data_path=staged, unique_key="id")
    with pytest.raises(PhloConfigError, match=r"'id' is null in 2 staged row"):
        orders.change_merge_parquet(
            table_name="raw.orders",
            data_path=staged,
            unique_key="id",
            policy=ChangeMergePolicy(),
        )
    assert _sql(orders, "FROM lake.raw.orders") == [(1, 5, 7)]


def test_a_column_without_a_value_yet_gets_its_type_from_the_first_one(
    orders: DuckLakeResource, tmp_path: Path
) -> None:
    def load(**extra: Any) -> None:
        orders.merge_parquet(
            table_name="raw.orders",
            data_path=_file(tmp_path, {"id": [1], "qty": [5], "discount": [7], **extra}),
            unique_key="id",
            schema_policy="additive",
        )

    load(note=pa.nulls(1), tags=pa.array([[None]], pa.list_(pa.null())))
    assert len(_columns(orders, "lake.raw.orders")) == 3
    load(note=[42], tags=[["a"]])
    assert _columns(orders, "lake.raw.orders")[3:] == [("note", "BIGINT"), ("tags", "VARCHAR[]")]
    load(note=pa.nulls(1), tags=pa.nulls(1))
    assert _sql(orders, "SELECT note, tags FROM lake.raw.orders") == [(None, None)]


def test_a_new_table_leaves_out_columns_without_a_type(store: DuckLakeResource) -> None:
    store.ensure_table(
        table_name="raw.new", schema=pa.schema([("id", pa.int64()), ("note", pa.null())])
    )
    assert _columns(store, "lake.raw.new") == [("id", "BIGINT")]


@pytest.mark.parametrize(
    ("kind", "value"),
    [
        (pa.time32("s"), time(1)),
        (pa.binary_view(), b"abcd"),
        (pa.binary(4), b"abcd"),
        (pa.timestamp("us", tz="Europe/London"), datetime(2026, 6, 1, tzinfo=UTC)),
    ],
)
def test_a_type_that_a_table_was_made_with_can_be_loaded(
    store: DuckLakeResource, tmp_path: Path, kind: pa.DataType, value: Any
) -> None:
    schema = pa.schema([("c", kind)])
    path = _file(tmp_path, pa.table({"c": pa.array([value], kind)}, schema=schema))
    for _ in range(2):
        store.ensure_table(table_name="raw.kinds", schema=schema)
        store.append_parquet(table_name="raw.kinds", data_path=path)
    assert _sql(store, "SELECT DISTINCT c FROM lake.raw.kinds") == [(value,)]


def test_a_type_that_could_never_be_loaded_makes_no_table(store: DuckLakeResource) -> None:
    with pytest.raises(ValueError, match="cannot store column 'took' of type duration"):
        store.ensure_table(table_name="raw.kinds", schema=pa.schema([("took", pa.duration("us"))]))
    assert not store.table_exists("raw.kinds")


@pytest.mark.parametrize("policy", ["strict", "additive", "drop_extra"])
def test_a_column_in_other_capitals_is_refused(
    orders: DuckLakeResource, tmp_path: Path, policy: Any
) -> None:
    with pytest.raises(ValueError, match="'ID' is called 'id'"):
        orders.append_parquet(
            table_name="raw.orders",
            data_path=_file(tmp_path, {"ID": [2], "qty": [5], "discount": [7]}),
            schema_policy=policy,
        )
    assert _sql(orders, "SELECT count(*) FROM lake.raw.orders") == [(1,)]


# -- Partitions -------------------------------------------------------------


def test_another_partition_spec_is_warned_about(
    store: DuckLakeResource, monkeypatch: pytest.MonkeyPatch
) -> None:
    said: list[str] = []
    monkeypatch.setattr(
        resource_module.logger, "warning", lambda message, **_context: said.append(message)
    )
    schema = pa.schema([("id", pa.int64()), ("ts", pa.timestamp("us", tz="UTC"))])
    for spec in ([("ts", "day")], [("ts", "day")], None):
        store.ensure_table(table_name="raw.p", schema=schema, partition_spec=spec)
    assert said == []
    store.ensure_table(table_name="raw.p", schema=schema, partition_spec=[("ts", "month")])
    assert len(said) == 1
    assert "raw.p is partitioned by (day" in said[0]


# -- Copying between stores, and names --------------------------------------


@pytest.fixture
def source(tmp_path: Path, lake_settings: DuckLakeSettings) -> DuckLakeResource:
    settings = lake_settings.model_copy()
    settings._lake_root = tmp_path / "source"
    settings._lake_root.mkdir()
    return DuckLakeResource(settings)


def _copy(source: DuckLakeResource, target: DuckLakeResource, table: str, to: Path) -> None:
    export = source.export_table(table_name=table, directory=to)
    target.import_table(export=export, replace=True)


def test_a_second_copy_takes_the_columns_of_the_source(
    source: DuckLakeResource, store: DuckLakeResource, tmp_path: Path
) -> None:
    _sql(source, "CREATE SCHEMA lake.raw", "CREATE TABLE lake.raw.x AS SELECT 1 AS id, 'a' AS v")
    _copy(source, store, "raw.x", tmp_path / "one")
    _sql(source, "ALTER TABLE lake.raw.x ADD COLUMN extra INT", "UPDATE lake.raw.x SET extra = 3")
    _copy(source, store, "raw.x", tmp_path / "two")
    assert _sql(store, "SELECT id, v, extra FROM lake.raw.x") == [(1, "a", 3)]
    _sql(source, "ALTER TABLE lake.raw.x DROP COLUMN v")
    _copy(source, store, "raw.x", tmp_path / "three")
    assert [name for name, _type in _columns(store, "lake.raw.x")] == ["id", "extra"]
    assert _sql(store, "FROM lake.raw.x") == [(1, 3)]


def test_a_copy_that_fails_keeps_the_table_it_would_replace(
    source: DuckLakeResource, store: DuckLakeResource, tmp_path: Path
) -> None:
    _sql(source, "CREATE SCHEMA lake.raw", "CREATE TABLE lake.raw.x AS SELECT 1 AS id, 'a' AS v")
    _sql(store, "CREATE SCHEMA lake.raw", "CREATE TABLE lake.raw.x AS SELECT 9 AS id")
    export = source.export_table(table_name="raw.x", directory=tmp_path / "one")
    for path in export.files:
        Path(path).write_bytes(b"not parquet")
    with pytest.raises(duckdb.Error):
        store.import_table(export=export, replace=True)
    assert _sql(store, "FROM lake.raw.x") == [(9,)]


@pytest.mark.parametrize("table", ['raw."dot.ted"', '"a.b"."say ""hi"""'])
def test_a_table_with_a_dot_in_its_name_moves_and_comes_back(
    source: DuckLakeResource, store: DuckLakeResource, tmp_path: Path, table: str
) -> None:
    qualified = TableName.parse(table, "raw").qualified("lake")
    schema = 'lake."raw"' if table.startswith("raw") else 'lake."a.b"'
    _sql(source, f"CREATE SCHEMA {schema}", f"CREATE TABLE {qualified} AS SELECT 1 AS id")
    assert source.list_table_names() == [table]
    _copy(source, store, table, tmp_path / "moved")
    assert store.list_table_names() == [table]

    _sql(store, f"DROP TABLE {qualified}")
    dropped = next(store.dropped_tables(table_name=table))
    assert dropped.table == table
    assert store.restore_dropped_table(dropped=dropped) == table
    assert _sql(store, f"FROM {qualified}") == [(1,)]


@pytest.mark.parametrize("name", ['raw."x', 'raw."x"y', 'raw."x".', 'raw.x"y'])
def test_a_name_with_a_stray_quote_is_refused(name: str) -> None:
    with pytest.raises(PhloConfigError, match="Invalid table name"):
        TableName.parse(name, "raw")
