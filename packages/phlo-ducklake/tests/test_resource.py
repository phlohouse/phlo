"""DuckLake table store: writes are single snapshots under the shared schema policies."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from pandera.engines import pandas_engine
from pandera.pandas import DataFrameModel, Field
from phlo.capabilities import TableStoreSpec, register_capability
from phlo.capabilities.interfaces import (
    ArrowSchemaTableStore,
    ColumnBoundTableStore,
    EngineAttachableTableStore,
    RetentionTableStore,
    SchemaPolicyTableStore,
    TableRemovalStore,
    TableSchemaObserver,
    TableSizeStore,
    TableStateObserver,
)
from phlo.capabilities.registry import get_capability_registry
from phlo.exceptions import PhloConfigError
from phlo.storage.lake import tidy_report

from phlo_ducklake import resource as resource_module
from phlo_ducklake.connection import (
    attach,
    lake_attachment,
    load_extensions,
    new_connection,
    quote_literal,
)
from phlo_ducklake.names import TableName
from phlo_ducklake.resource import DuckLakeResource, _table_snapshots
from phlo_ducklake.schema import pandera_to_arrow

NOW = datetime(2026, 12, 1, tzinfo=UTC)
SCHEMA = pa.schema(
    [
        pa.field("id", pa.int64(), nullable=False),
        pa.field("name", pa.string()),
        pa.field("ts", pa.timestamp("us", tz="UTC")),
    ]
)


def _parquet(tmp_path: Path, file_stem: str, /, **columns: list) -> Path:
    path = tmp_path / f"{file_stem}.parquet"
    pq.write_table(pa.table(columns), path)
    return path


def _rows(store: DuckLakeResource, sql: str) -> list[tuple]:
    with store.connect(read_only=True) as conn:
        return conn.execute(sql).fetchall()


def test_store_implements_the_optional_capabilities(store: DuckLakeResource) -> None:
    for protocol in (
        ArrowSchemaTableStore,
        ColumnBoundTableStore,
        EngineAttachableTableStore,
        RetentionTableStore,
        SchemaPolicyTableStore,
        TableSchemaObserver,
        TableStateObserver,
    ):
        assert isinstance(store, protocol)
    assert store.support.supports_refs is False
    assert store.support.schema_policies == frozenset({"strict", "additive", "drop_extra"})


def test_ensure_table_keeps_nullability_and_partitions(store: DuckLakeResource) -> None:
    store.ensure_table(table_name="raw.events", schema=SCHEMA, partition_spec=[("ts", "day")])
    observed = store.observe_table_schema(table_name="raw.events")
    assert observed.field("id").nullable is False
    assert observed.field("name").nullable is True
    # Declaring the same table again is a no-op.
    store.ensure_table(table_name="raw.events", schema=SCHEMA)


def test_merge_replaces_matching_keys_in_one_snapshot(
    store: DuckLakeResource, tmp_path: Path
) -> None:
    store.ensure_table(table_name="raw.events", schema=SCHEMA)
    first = _parquet(tmp_path, "a", id=[1, 2], name=["a", "b"], ts=[NOW, NOW])
    assert store.merge_parquet(table_name="raw.events", data_path=first, unique_key="id") == {
        "rows_inserted": 2,
        "rows_deleted": 0,
    }
    before = store.observe_table_state(table_name="raw.events").revision
    second = _parquet(tmp_path, "b", id=[2, 3], name=["B", "c"], ts=[NOW, NOW])
    assert store.merge_parquet(table_name="raw.events", data_path=second, unique_key="id") == {
        "rows_inserted": 2,
        "rows_deleted": 1,
    }
    after = store.observe_table_state(table_name="raw.events")
    assert after.state == "present" and after.revision != before
    assert _rows(store, "SELECT id, name FROM lake.raw.events ORDER BY id") == [
        (1, "a"),
        (2, "B"),
        (3, "c"),
    ]
    # Time travel reads the earlier snapshot.
    assert _rows(store, f"SELECT count(*) FROM lake.raw.events AT (VERSION => {before})") == [(2,)]


def test_merge_accepts_dictionary_encoded_strings(store: DuckLakeResource, tmp_path: Path) -> None:
    # DLT stages its load id dictionary-encoded for Arrow sources.
    store.ensure_table(table_name="raw.events", schema=SCHEMA)
    path = tmp_path / "dictionary.parquet"
    pq.write_table(
        pa.table(
            {
                "id": pa.array([1, 2], type=SCHEMA.field("id").type),
                "name": pa.array(["a", "a"]).dictionary_encode(),
                "ts": pa.array([NOW, NOW], type=SCHEMA.field("ts").type),
            }
        ),
        path,
    )
    store.merge_parquet(table_name="raw.events", data_path=str(path), unique_key="id")
    assert _rows(store, "SELECT id, name FROM lake.raw.events ORDER BY id") == [(1, "a"), (2, "a")]


def test_merge_refuses_duplicate_keys_unless_deduplication_is_asked_for(
    store: DuckLakeResource, tmp_path: Path
) -> None:
    store.ensure_table(table_name="raw.events", schema=SCHEMA)
    batch = _parquet(tmp_path, "d", id=[1, 1], name=["old", "new"], ts=[NOW, NOW])
    with pytest.raises(PhloConfigError, match="duplicate"):
        store.merge_parquet(table_name="raw.events", data_path=batch, unique_key="id")
    store.merge_parquet(
        table_name="raw.events", data_path=batch, unique_key="id", deduplication_method="last"
    )
    assert _rows(store, "SELECT name FROM lake.raw.events") == [("new",)]


def test_schema_policies(store: DuckLakeResource, tmp_path: Path) -> None:
    store.ensure_table(table_name="raw.events", schema=SCHEMA)
    extra = _parquet(tmp_path, "e", id=[1], name=["a"], ts=[NOW], colour=["red"])
    with pytest.raises(ValueError, match="Unexpected columns"):
        store.append_parquet(table_name="raw.events", data_path=extra)
    store.append_parquet(table_name="raw.events", data_path=extra, schema_policy="drop_extra")
    assert "colour" not in store.observe_table_schema(table_name="raw.events").names
    store.append_parquet(table_name="raw.events", data_path=extra, schema_policy="additive")
    assert _rows(store, "SELECT colour FROM lake.raw.events ORDER BY colour NULLS FIRST") == [
        (None,),
        ("red",),
    ]
    narrowing = _parquet(tmp_path, "n", id=["x"], name=["a"], ts=[NOW])
    with pytest.raises(ValueError, match="Incompatible type"):
        store.append_parquet(table_name="raw.events", data_path=narrowing)
    missing_required = _parquet(tmp_path, "m", name=["a"])
    with pytest.raises(ValueError, match="Required target column"):
        store.append_parquet(table_name="raw.events", data_path=missing_required)


def test_branches_are_refused(store: DuckLakeResource, tmp_path: Path) -> None:
    store.ensure_table(table_name="raw.events", schema=SCHEMA, override_ref="main")
    batch = _parquet(tmp_path, "a", id=[1], name=["a"], ts=[NOW])
    with pytest.raises(PhloConfigError, match="no branches"):
        store.append_parquet(table_name="raw.events", data_path=batch, override_ref="dev")


def test_overwrite_delete_and_rollback(store: DuckLakeResource, tmp_path: Path) -> None:
    store.ensure_table(table_name="raw.events", schema=SCHEMA)
    store.append_parquet(
        table_name="raw.events",
        data_path=_parquet(tmp_path, "a", id=[1, 2], name=["a", "b"], ts=[NOW, NOW]),
    )
    kept = store.list_snapshots(table_name="raw.events")[0]["snapshot_id"]
    assert store.overwrite_parquet(
        table_name="raw.events", data_path=_parquet(tmp_path, "b", id=[9], name=["z"], ts=[NOW])
    ) == {"rows_inserted": 1, "rows_deleted": 2}
    assert store.delete_rows(table_name="raw.events", predicate="id = 9") == {"rows_deleted": 1}
    store.rollback_to_snapshot(table_name="raw.events", snapshot_id=kept)
    assert _rows(store, "SELECT id FROM lake.raw.events ORDER BY id") == [(1,), (2,)]
    assert store.max_column_value(table_name="raw.events", column="id") == 2
    assert store.max_column_value(table_name="raw.missing", column="id") is None


def test_retention_counts_and_deletes_by_age(store: DuckLakeResource, tmp_path: Path) -> None:
    store.ensure_table(table_name="raw.events", schema=SCHEMA)
    store.append_parquet(
        table_name="raw.events",
        data_path=_parquet(
            tmp_path, "a", id=[1, 2], name=["old", "new"], ts=[NOW - timedelta(days=40), NOW]
        ),
    )
    cutoff = NOW - timedelta(days=30)
    assert store.count_rows_older_than(table_name="raw.events", column="ts", cutoff=cutoff) == 1
    assert store.delete_rows_older_than(table_name="raw.events", column="ts", cutoff=cutoff) == {
        "rows_deleted": 1
    }
    planned = store.expire_history(table_name="raw.events", older_than_hours=0, dry_run=True)
    assert planned["status"] == "planned" and planned["snapshots_expired"] > 0
    assert (
        store.expire_history(table_name="raw.events", older_than_hours=0, dry_run=False)["status"]
        == "succeeded"
    )
    assert _rows(store, "SELECT name FROM lake.raw.events") == [("new",)]


def test_compaction_merges_small_files(store: DuckLakeResource, tmp_path: Path) -> None:
    store.ensure_table(table_name="raw.events", schema=SCHEMA)
    for index in range(3):
        ids = list(range(index * 1000, (index + 1) * 1000))
        store.append_parquet(
            table_name="raw.events",
            data_path=_parquet(tmp_path, f"c{index}", id=ids, name=["x"] * 1000, ts=[NOW] * 1000),
        )
    result = store.compact(table_name="raw.events")
    assert result["compaction"]["files_merged"] >= 2
    assert _rows(store, "SELECT count(*) FROM lake.raw.events") == [(3000,)]


def test_engine_attachment_only_for_duckdb(store: DuckLakeResource) -> None:
    attachment = store.engine_attachment("duckdb", read_only=True)
    assert attachment is not None
    assert attachment.alias == "lake"
    assert attachment.path.startswith("ducklake:sqlite:")
    assert attachment.options["read_only"] is True
    assert attachment.extensions == ("ducklake", "sqlite")
    assert store.engine_attachment("trino") is None


@pytest.mark.parametrize("half_made", [False, True])
def test_an_engine_can_attach_a_lake_that_nothing_was_loaded_into(
    store: DuckLakeResource, half_made: bool
) -> None:
    catalogue = Path(store.settings.catalog()[1])
    if half_made:
        # Another process has made the file, and not yet the lakehouse in it.
        catalogue.parent.mkdir(parents=True)
        catalogue.touch()
    attachment = store.engine_attachment("duckdb", read_only=True)
    assert attachment is not None and attachment.prepare is not None
    attachment.prepare()
    attachment.prepare()
    conn = new_connection(store.settings.extension_directory())
    load_extensions(conn, attachment.extensions)
    attach(conn, attachment)
    assert conn.execute("SELECT count(*) FROM lake.snapshots()").fetchone() == (1,)
    conn.close()


def test_a_second_process_reads_while_the_lake_is_open(
    store: DuckLakeResource, tmp_path: Path
) -> None:
    """The default SQLite catalogue lets another connection read during a session."""
    store.ensure_table(table_name="raw.events", schema=SCHEMA)
    with store.connect() as writer:
        writer.execute("INSERT INTO lake.raw.events VALUES (1, 'a', now())")
        assert _rows(store, "SELECT count(*) FROM lake.raw.events") == [(1,)]


def test_table_revisions_for_observatory(store: DuckLakeResource, tmp_path: Path) -> None:
    from phlo.capabilities.interfaces import StaleTableRevision, TableRevisionStore

    assert isinstance(store, TableRevisionStore)
    store.ensure_table(table_name="raw.events", schema=SCHEMA)
    store.append_parquet(
        table_name="raw.events",
        data_path=_parquet(tmp_path, "a", id=[1, 2], name=["a", "b"], ts=[NOW, NOW]),
    )
    first = store.get_catalog("main").load_table("raw.events")
    store.append_parquet(
        table_name="raw.events",
        data_path=_parquet(tmp_path, "b", id=[3], name=["c"], ts=[NOW]),
    )
    table = store.get_catalog().load_table(("raw", "events"))
    snapshots = table.snapshots()
    said = [s.summary.additional_properties for s in snapshots]
    assert [one["total-records"] for one in said] == ["0", "2", "3"]
    # Rows that are too few for a file of their own do not take "0 bytes".
    assert [one.get("total-files-size") for one in said] == ["0", None, None]
    assert snapshots[-1].parent_snapshot_id == snapshots[-2].snapshot_id
    assert table.current_snapshot().summary.operation.value == "append"
    assert table.metadata.current_snapshot_id == snapshots[-1].snapshot_id
    fields = table.schema().fields
    assert [(f.name, f.required) for f in fields] == [("id", True), ("name", False), ("ts", False)]
    assert table.schemas()[table.current_snapshot().schema_id].fields == fields

    with pytest.raises(StaleTableRevision):
        store.rollback_table(
            table_name="raw.events",
            snapshot_id=snapshots[1].snapshot_id,
            ref="main",
            expected_metadata_location=first.metadata_location,
        )
    with pytest.raises(ValueError):
        store.rollback_table(table_name="raw.events", snapshot_id=999, ref="main")
    store.rollback_table(
        table_name="raw.events",
        snapshot_id=snapshots[1].snapshot_id,
        ref="main",
        expected_metadata_location=table.metadata_location,
    )
    assert _rows(store, "SELECT id FROM lake.raw.events ORDER BY id") == [(1,), (2,)]
    with pytest.raises(PhloConfigError):
        store.get_catalog("feature")


def test_tables_copy_between_lakes(store: DuckLakeResource, tmp_path: Path) -> None:
    from phlo.capabilities.interfaces import TableTransferStore

    from phlo_ducklake.settings import DuckLakeSettings

    assert isinstance(store, TableTransferStore)
    store.ensure_table(table_name="raw.events", schema=SCHEMA, partition_spec=[("ts", "day")])
    store.append_parquet(
        table_name="raw.events",
        data_path=_parquet(tmp_path, "a", id=[1, 2, 3], name=["a", None, "c"], ts=[NOW] * 3),
    )
    assert store.list_table_names() == ["raw.events"]
    export = store.export_table(table_name="raw.events", directory=tmp_path / "out")
    assert export.rows == 3 and export.files
    assert export.partition_spec == (("ts", "day"),)
    assert export.schema.field("id").nullable is False

    other_root = tmp_path / "other"
    other_root.mkdir()
    settings = DuckLakeSettings(_project_root=other_root)
    settings._lake_root = other_root
    settings.ducklake_extension_directory = store.settings.ducklake_extension_directory
    other = DuckLakeResource(settings)
    assert other.import_table(export=export) == {"rows_inserted": 3, "rows_deleted": 0}
    assert other.count_rows(table_name="raw.events") == 3
    assert other.observe_table_schema(table_name="raw.events") == store.observe_table_schema(
        table_name="raw.events"
    )
    with pytest.raises(PhloConfigError, match="already has 3 rows"):
        other.import_table(export=export)
    assert other.import_table(export=export, replace=True) == {
        "rows_inserted": 3,
        "rows_deleted": 3,
    }

    # Another engine may have typed a column differently since: replacing takes its columns too.
    wider = export.schema.set(1, pa.field("name", pa.int64()))
    pq.write_table(
        pa.table({"id": [9], "name": [5], "ts": [NOW]}).cast(wider), tmp_path / "wider.parquet"
    )
    retyped = dataclasses.replace(export, schema=wider, files=(tmp_path / "wider.parquet",), rows=1)
    assert other.import_table(export=retyped, replace=True) == {
        "rows_inserted": 1,
        "rows_deleted": 3,
    }
    assert other.observe_table_schema(table_name="raw.events").field("name").type == pa.int64()


def test_deduplication_runs_in_utc_whatever_the_host_timezone(
    store: DuckLakeResource, monkeypatch
) -> None:
    configs: list[dict] = []
    real_connect = resource_module.duckdb.connect

    def connect(*args, **kwargs):
        configs.append(kwargs.get("config", {}))
        return real_connect(*args, **kwargs)

    monkeypatch.setattr(resource_module.duckdb, "connect", connect)
    table = pa.table({"id": [1, 1], "name": ["old", "new"]})
    deduplicated = resource_module._deduplicate(
        table, "id", "last", None, store.settings.extension_directory()
    )
    assert deduplicated.column("name").to_pylist() == ["new"]
    assert [config["TimeZone"] for config in configs] == ["UTC"]


def test_writes_keep_duckdb_extensions_in_the_project(
    store: DuckLakeResource, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A folder with the extensions already in it is all that a load without internet has."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    store.ensure_table(table_name="raw.events", schema=SCHEMA, partition_spec=None)
    staged = _parquet(tmp_path, "staged", id=[1, 1], name=["old", "new"], ts=[NOW, NOW])
    store.merge_parquet(
        table_name="raw.events",
        data_path=str(staged),
        unique_key="id",
        deduplication_method="last",
    )
    assert _rows(store, "SELECT name FROM lake.raw.events") == [("new",)]
    assert not (home / ".duckdb").exists()


def test_writes_are_recorded_with_their_rows_and_size(
    store: DuckLakeResource, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorded: list[dict] = []
    monkeypatch.setattr(resource_module.telemetry, "enabled", lambda: True)
    monkeypatch.setattr(
        resource_module.telemetry,
        "emit",
        lambda name, **event: recorded.append({"name": name, **event["attributes"]}),
    )
    store.ensure_table(table_name="raw.events", schema=SCHEMA)
    ids = list(range(5000))
    path = _parquet(tmp_path, "many", id=ids, name=[str(i) for i in ids], ts=[NOW] * len(ids))
    store.append_parquet(table_name="raw.events", data_path=path)
    store.merge_parquet(table_name="raw.events", data_path=path, unique_key="id")

    # Threads of other tests can emit events meanwhile.
    appended, merged = [event for event in recorded if event["name"] == "table.commit"]
    assert (appended["operation"], appended["rows_added"]) == ("append", 5000)
    assert appended["bytes_written"] == appended["table_bytes"] > 0
    assert (merged["operation"], merged["rows_removed"]) == ("merge", 5000)
    # The first file was replaced, so the table is what the merge wrote.
    assert merged["bytes_written"] == merged["table_bytes"] > 0
    assert int(merged["snapshot_id_after"]) > int(appended["snapshot_id_after"])


def test_a_table_can_be_removed_and_made_again(store: DuckLakeResource) -> None:
    assert isinstance(store, TableRemovalStore)
    store.ensure_table(table_name="raw.events", schema=SCHEMA)
    assert store.drop_table(table_name="raw.events") is True
    assert store.observe_table_state(table_name="raw.events").state == "absent"
    assert store.drop_table(table_name="raw.events") is False
    store.ensure_table(table_name="raw.events", schema=SCHEMA)
    assert store.observe_table_state(table_name="raw.events").state != "absent"


def test_an_engine_locked_away_from_files_still_reads_the_lake(
    store: DuckLakeResource, tmp_path: Path
) -> None:
    store.ensure_table(table_name="raw.events", schema=SCHEMA)
    # More rows than the catalog keeps itself, so that they are in a file.
    ids = list(range(5000))
    path = _parquet(tmp_path, "many", id=ids, name=[str(i) for i in ids], ts=[NOW] * len(ids))
    store.append_parquet(table_name="raw.events", data_path=path)

    attachment = lake_attachment(store.settings, read_only=True)
    with store.connect(read_only=True) as conn:
        allowed = ", ".join(quote_literal(location) for location in attachment.locations)
        conn.execute(f"SET allowed_directories = [{allowed}]")
        conn.execute("SET enable_external_access = false")
        table = f"{attachment.alias}.raw.events"
        assert conn.execute(f"SELECT count(name) FROM {table}").fetchall() == [(5000,)]
        with pytest.raises(duckdb.PermissionException):
            conn.execute(f"SELECT * FROM {quote_literal(str(path))}")


def test_snapshots_of_a_table_are_told_apart_from_its_neighbours(store: DuckLakeResource) -> None:
    """Ids that contain each other, and names that need quoting, do not match by accident."""
    with store.connect() as conn:
        conn.execute("CREATE SCHEMA lake.raw")
        for index in range(12):
            conn.execute(f"CREATE TABLE lake.raw.t{index} (n INTEGER)")
        conn.execute('CREATE TABLE lake.raw."odd "" name.x" (n INTEGER)')
        odd = _table_snapshots(conn, store.settings, TableName("raw", 'odd " name.x'))
        assert len(odd) == 1
        conn.execute("INSERT INTO lake.raw.t1 SELECT * FROM range(1000)")
        conn.execute("INSERT INTO lake.raw.t11 SELECT * FROM range(1000)")
        expected = {
            name: [
                row[0]
                for row in conn.execute(
                    "SELECT snapshot_id FROM lake.snapshots() WHERE list_has_any("
                    "flatten(map_values(changes)), [?, (SELECT table_id::VARCHAR FROM "
                    f"{store.settings.metadata_database()}.ducklake_table WHERE table_name = ?)]) "
                    "ORDER BY snapshot_id DESC",
                    [f"raw.{name}", name],
                ).fetchall()
            ]
            for name in ("t0", "t1", "t11")
        }
    for name, wanted in expected.items():
        found = store.list_snapshots(table_name=f"raw.{name}")
        assert [entry["snapshot_id"] for entry in found] == wanted
        observed = store.observe_table_state(table_name=f"raw.{name}")
        assert observed.revision == str(wanted[0])
        assert len(store.list_snapshots(table_name=f"raw.{name}", limit=1)) == 1
    assert [len(expected[name]) for name in ("t0", "t1", "t11")] == [1, 2, 2]


def test_the_size_of_tables_and_what_their_old_versions_take(
    store: DuckLakeResource, tmp_path: Path
) -> None:
    assert isinstance(store, TableSizeStore)
    rows = pa.table({"id": list(range(5000))})
    path = tmp_path / "rows.parquet"
    pq.write_table(rows, path)
    for name in ("raw.orders", "raw.stock"):
        store.ensure_table(table_name=name, schema=rows.schema)
    for _ in range(3):
        store.append_parquet(table_name="raw.orders", data_path=str(path))
    for _ in range(2):
        store.overwrite_parquet(table_name="raw.stock", data_path=str(path))

    size = store.lake_size(older_than_hours=1)
    orders, stock = size.tables
    assert (orders.table, orders.files, orders.old_bytes) == ("raw.orders", 3, 0)
    assert (stock.files, stock.old_bytes, stock.freeable_bytes) == (1, stock.bytes, 0)
    assert size.one_history is True

    store.join_small_files(table_name="raw.orders")
    store.expire_history(table_name="raw.stock", older_than_hours=0, dry_run=False)
    [orders] = store.lake_size(older_than_hours=0, table_names=["raw.orders"]).tables
    assert (orders.files, orders.old_bytes) == (1, 0)

    registry = get_capability_registry()
    registry.clear("table_store")
    register_capability("table_store", TableStoreSpec(name="shelf", provider=store))
    try:
        [found] = tidy_report(["orders"], keep_days=7, check=True)["tables"]
    finally:
        registry.clear("table_store")
    assert (found["table"], found["status"]) == ("raw.orders", "planned")

    store.drop_table(table_name="raw.stock")
    left = store.lake_size(older_than_hours=0)
    assert [table.table for table in left.tables] == ["raw.orders"]
    assert left.loose_bytes and left.loose_files == 1


def test_a_table_is_described_as_the_lake_keeps_it(store: DuckLakeResource) -> None:
    schema = pa.schema([pa.field("id", pa.int64(), nullable=False), pa.field("day", pa.date32())])
    store.ensure_table(table_name="raw.days", schema=schema, partition_spec=[("day", "month")])

    details = store.describe_table(table_name="raw.days")

    assert [(c.name, c.type, c.required) for c in details.columns] == [
        ("id", "BIGINT", True),
        ("day", "DATE", False),
    ]
    assert details.partitioning == (("day", "month"),)
    assert details.snapshot_id is not None


def test_a_decimal_field_keeps_every_digit(store: DuckLakeResource, tmp_path: Path) -> None:
    class Prices(DataFrameModel):
        id: int
        price: Decimal
        fee: pandas_engine.Decimal = Field(
            nullable=True, dtype_kwargs={"precision": 10, "scale": 2}
        )

    schema = pandera_to_arrow(Prices, add_metadata=False)
    assert schema.types == [pa.int64(), pa.decimal128(38, 9), pa.decimal128(10, 2)]
    store.ensure_table(table_name="raw.prices", schema=schema)
    exact = Decimal("12345678901234567890.123456789")
    store.append_parquet(
        table_name="raw.prices",
        data_path=_parquet(
            tmp_path,
            "ok",
            id=[1, 2],
            price=pa.array([exact, Decimal(3)], pa.decimal128(38, 9)),
            fee=[0.1 + 0.2, None],
        ),
    )
    assert _rows(store, "SELECT price, fee FROM lake.raw.prices ORDER BY id") == [
        (exact, Decimal("0.30")),
        (Decimal(3), None),
    ]
    lossy = _parquet(tmp_path, "lossy", id=[3], price=[1], fee=[1.005])
    with pytest.raises(ValueError, match=r"Unsafe cast for raw\.prices\.fee"):
        store.append_parquet(table_name="raw.prices", data_path=lossy)


class _Counted:
    """A connection that keeps the statements that go through it."""

    def __init__(self, conn: Any) -> None:
        self._conn = conn
        self.statements: list[str] = []

    def execute(self, statement: str, *args: Any) -> Any:
        self.statements.append(statement)
        return self._conn.execute(statement, *args)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._conn, name)


def test_reading_a_history_takes_as_many_queries_however_long_it_is(
    store: DuckLakeResource,
) -> None:
    """Observatory's lists read the history of every table, so each query counts."""
    from phlo_ducklake.revisions import read_table_revision

    def read() -> tuple[int, int, list[str]]:
        with store.connect(read_only=True) as conn:
            counted = _Counted(conn)
            table = read_table_revision(counted, store.settings, store._name("raw.events"))
        rows = [s.summary.additional_properties["total-records"] for s in table.snapshots()]
        counting = sum("AT (VERSION" in statement for statement in counted.statements)
        return len(counted.statements), counting, rows

    with store.connect() as conn:
        conn.execute("CREATE SCHEMA lake.raw")
        conn.execute("CREATE TABLE lake.raw.events (id INT)")
        conn.execute("INSERT INTO lake.raw.events VALUES (1)")
    first, _, _ = read()
    with store.connect() as conn:
        for number in range(2, 12):
            conn.execute(f"INSERT INTO lake.raw.events VALUES ({number})")
        # Rebuilt under the same name, as dbt does.
        conn.execute("CREATE OR REPLACE TABLE lake.raw.events AS SELECT 1 AS id")

    longer, counting, rows = read()
    assert longer <= first
    assert counting == 1
    assert rows[-3:] == ["10", "11", "1"]
    # What was counted once is not counted again.
    assert read()[1:] == (0, rows)
