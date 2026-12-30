"""Whole-operation behavioral tests for ClickHouse table writes, deletes, schema changes, and read-only guards.

Drives ``ClickHouseResource``, ``ClickHouseSchemaMigrator``, and ``read_only`` against an
in-memory ClickHouse client fake that records every SQL command, Arrow insert, and ``close()``
call in order.
"""

from __future__ import annotations

import inspect
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from phlo.capabilities.interfaces import DroppedTable, TableExport
from phlo.capabilities.specs import FieldSpec, NormalizedSchema
from phlo.exceptions import PhloConfigError

from phlo_clickhouse import read_only
from phlo_clickhouse.resource import STAGING_PREFIX, ClickHouseResource
from phlo_clickhouse.schema_migrator import ClickHouseSchemaMigrator

if TYPE_CHECKING:
    from pathlib import Path


class _FakeClickHouseClient:
    """In-memory ClickHouse client recording every command, query, insert, and close."""

    def __init__(
        self,
        transcript: list[str],
        *,
        describe_rows: list[tuple[Any, ...]] | None = None,
        table_exists: bool = True,
        system_tables: list[tuple[str, str]] | None = None,
        table_meta: tuple[str, str, str] = ("MergeTree", "toYYYYMM(ts)", "tuple()"),
    ) -> None:
        self.transcript = transcript
        self.describe_rows = list(describe_rows or [])
        self.table_exists = table_exists
        self.system_tables = list(system_tables or [])
        self.table_meta = table_meta
        self.inserted_tables: list[tuple[str, pa.Table]] = []
        self.closed = False

    def command(self, sql: str, parameters: Any = None) -> Any:
        self.transcript.append(f"cmd:{sql}")
        if sql.startswith("EXISTS TABLE"):
            return 1 if self.table_exists else 0
        if sql.startswith("SELECT count()"):
            return 3
        return ""

    def query(self, sql: str, parameters: Any = None, settings: Any = None) -> Any:
        self.transcript.append(f"query:{sql}")
        if sql.startswith("DESCRIBE TABLE"):
            return SimpleNamespace(
                result_rows=list(self.describe_rows),
                column_names=["name", "type", "is_nullable"],
                column_types=["String", "String", "UInt8"],
            )
        if "FROM system.tables WHERE NOT is_temporary" in sql:
            return SimpleNamespace(
                result_rows=list(self.system_tables),
                column_names=["database", "name"],
                column_types=["String", "String"],
            )
        if "SELECT engine, partition_key, sorting_key" in sql:
            return SimpleNamespace(
                result_rows=[list(self.table_meta)],
                column_names=["engine", "partition_key", "sorting_key"],
                column_types=["String", "String", "String"],
            )
        return SimpleNamespace(result_rows=[], column_names=[], column_types=[])

    def raw_insert(
        self,
        table: str,
        column_names: list[str],
        insert_block: Any,
        settings: Any = None,
        fmt: str = "Parquet",
    ) -> None:
        arrow_table = pq.read_table(insert_block)
        self.transcript.append(f"insert:{table}:rows={arrow_table.num_rows}:fmt={fmt}")
        self.inserted_tables.append((table, arrow_table))

    def close(self) -> None:
        self.closed = True
        self.transcript.append("client:close")


def test_clickhouse_ensure_table_evolve_append_observe_describe_and_close_lifecycle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    transcript: list[str] = []
    clients: list[_FakeClickHouseClient] = []

    def make_client(describe_rows: list[tuple[Any, ...]]) -> _FakeClickHouseClient:
        c = _FakeClickHouseClient(
            transcript,
            describe_rows=describe_rows,
            system_tables=[("raw", "events"), ("raw", f"{STAGING_PREFIX}tmp")],
        )
        clients.append(c)
        return c

    current_describe: list[tuple[Any, ...]] = [
        ("id", "Int64", False),
        ("ts", "DateTime64(6, 'UTC')", False),
    ]
    resource = ClickHouseResource(host="localhost", port=8123, database="default")
    monkeypatch.setattr(resource, "get_client", lambda: make_client(current_describe))

    # 1. Create table + evolve: adds nullable column `note`, dictionary column `cat`, and widens `ts`.
    evolved_schema = pa.schema(
        [
            pa.field("id", pa.int64(), nullable=False),
            pa.field("ts", pa.timestamp("us", tz="UTC"), nullable=True),
            pa.field("note", pa.string(), nullable=True),
            pa.field("cat", pa.dictionary(pa.int8(), pa.string()), nullable=True),
        ]
    )
    resource.ensure_table(
        table_name="raw.events",
        schema=evolved_schema,
        partition_spec=[("ts", "month")],
    )
    assert any("CREATE DATABASE IF NOT EXISTS `raw`" in step for step in transcript)
    assert any("CREATE TABLE IF NOT EXISTS `raw`.`events`" in step for step in transcript)
    assert any(
        "ALTER TABLE `raw`.`events` MODIFY COLUMN `ts` Nullable(DateTime64(6, 'UTC')), "
        "ADD COLUMN IF NOT EXISTS `note` Nullable(String), "
        "ADD COLUMN IF NOT EXISTS `cat` Nullable(String)" in step
        for step in transcript
    )
    assert all(c.closed for c in clients)

    # 2. Incompatible type change is refused without issuing ALTER TABLE.
    transcript.clear()
    bad_schema = pa.schema(
        [
            pa.field("id", pa.string(), nullable=False),
            pa.field("ts", pa.timestamp("us", tz="UTC"), nullable=True),
        ]
    )
    with pytest.raises(PhloConfigError, match="Int64"):
        resource.ensure_table(table_name="raw.events", schema=bad_schema)
    assert not any(step.startswith("cmd:ALTER TABLE") for step in transcript)

    # 3. Append parquet with null-typed column and aware timestamp; empty parquet skips insert.
    current_describe[:] = [
        ("id", "Int64", False),
        ("ts", "Nullable(DateTime64(6, 'UTC'))", True),
        ("note", "Nullable(String)", True),
    ]
    transcript.clear()
    pq_path = tmp_path / "events.parquet"
    pq.write_table(
        pa.table(
            {
                "id": pa.array([1, 2], type=pa.int64()),
                "ts": pa.array(
                    [datetime(2026, 12, 1, tzinfo=UTC), datetime(2026, 12, 2, tzinfo=UTC)],
                    type=pa.timestamp("us", tz="UTC"),
                ),
                "note": pa.array([None, None], type=pa.null()),
            }
        ),
        pq_path,
    )
    res = resource.append_parquet(table_name="raw.events", data_path=pq_path)
    assert res == {"rows_inserted": 2}
    assert any(step == "insert:`raw`.`events`:rows=2:fmt=Parquet" for step in transcript)

    empty_pq = tmp_path / "empty.parquet"
    pq.write_table(
        pa.table(
            {
                "id": pa.array([], type=pa.int64()),
                "ts": pa.array([], type=pa.timestamp("us", tz="UTC")),
                "note": pa.array([], type=pa.string()),
            }
        ),
        empty_pq,
    )
    transcript.clear()
    assert resource.append_parquet(table_name="raw.events", data_path=empty_pq) == {
        "rows_inserted": 0
    }
    assert not any(step.startswith("insert:") for step in transcript)

    # 4. list_table_names filters staging prefix; observe_table_state & describe_table work.
    assert resource.list_table_names() == ["raw.events"]
    obs = resource.observe_table_state(table_name="raw.events")
    assert obs.state == "present" and obs.schema_hash is not None
    details = resource.describe_table(table_name="raw.events")
    assert details.properties["engine"] == "MergeTree"
    assert [c.name for c in details.columns] == ["id", "ts", "note"]
    assert all(c.closed for c in clients)


_CLICKHOUSE_REFUSAL_OPERATIONS = (
    "ensure_table",
    "list_table_names",
    "describe_table",
    "append_parquet",
    "merge_parquet",
    "count_rows",
    "export_table",
    "import_table",
    "dropped_tables",
    "names_in_use",
    "restore_dropped_table",
    "count_rows_older_than",
    "delete_rows_older_than",
    "observe_table_state",
    "expire_history",
)


def test_clickhouse_override_ref_table_covers_every_method() -> None:
    methods_with_ref = {
        name
        for name, member in ClickHouseResource.__dict__.items()
        if inspect.isfunction(member)
        and not name.startswith("_")
        and "override_ref" in inspect.signature(member).parameters
    }
    assert methods_with_ref == set(_CLICKHOUSE_REFUSAL_OPERATIONS)


@pytest.mark.parametrize("operation", _CLICKHOUSE_REFUSAL_OPERATIONS)
def test_clickhouse_override_ref_refuses_without_calling_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    transcript: list[str] = []
    resource = ClickHouseResource(host="localhost", port=8123, database="default")
    monkeypatch.setattr(resource, "get_client", lambda: _FakeClickHouseClient(transcript))
    schema = pa.schema([("id", pa.int64())])
    pq_path = tmp_path / "one.parquet"
    pq.write_table(pa.table({"id": [1]}, schema=schema), pq_path)
    export = TableExport(
        table_name="raw.t",
        schema=schema,
        files=(pq_path,),
        rows=1,
        partition_spec=(),
    )
    dropped = DroppedTable(
        table="raw.t",
        drop_id="drop-1",
        dropped_at=datetime(2026, 12, 1, tzinfo=UTC),
    )
    cutoff = datetime(2026, 12, 1, tzinfo=UTC)

    with pytest.raises(
        PhloConfigError,
        match="ClickHouse table_store does not support refs; got override_ref='dev'",
    ):
        if operation == "ensure_table":
            resource.ensure_table(table_name="raw.t", schema=schema, override_ref="dev")
        elif operation == "list_table_names":
            resource.list_table_names(override_ref="dev")
        elif operation == "describe_table":
            resource.describe_table(table_name="raw.t", override_ref="dev")
        elif operation == "append_parquet":
            resource.append_parquet(table_name="raw.t", data_path=pq_path, override_ref="dev")
        elif operation == "merge_parquet":
            resource.merge_parquet(
                table_name="raw.t", data_path=pq_path, unique_key="id", override_ref="dev"
            )
        elif operation == "count_rows":
            resource.count_rows(table_name="raw.t", override_ref="dev")
        elif operation == "export_table":
            resource.export_table(table_name="raw.t", directory=tmp_path, override_ref="dev")
        elif operation == "import_table":
            resource.import_table(export=export, override_ref="dev")
        elif operation == "dropped_tables":
            list(resource.dropped_tables(override_ref="dev"))
        elif operation == "names_in_use":
            resource.names_in_use(["raw.t"], override_ref="dev")
        elif operation == "restore_dropped_table":
            resource.restore_dropped_table(dropped=dropped, override_ref="dev")
        elif operation == "count_rows_older_than":
            resource.count_rows_older_than(
                table_name="raw.t", column="ts", cutoff=cutoff, override_ref="dev"
            )
        elif operation == "delete_rows_older_than":
            resource.delete_rows_older_than(
                table_name="raw.t", column="ts", cutoff=cutoff, override_ref="dev"
            )
        elif operation == "observe_table_state":
            resource.observe_table_state(table_name="raw.t", override_ref="dev")
        elif operation == "expire_history":
            resource.expire_history(table_name="raw.t", older_than_hours=24, override_ref="dev")

    assert transcript == []


def test_clickhouse_schema_migrator_fixed_string_and_type_widening(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transcript: list[str] = []
    client = _FakeClickHouseClient(
        transcript,
        describe_rows=[
            ("id", "Int32", False),
            ("code", "FixedString(8)", False),
        ],
    )
    resource = ClickHouseResource(host="localhost", port=8123, database="default")
    monkeypatch.setattr(resource, "get_client", lambda: client)

    migrator = ClickHouseSchemaMigrator(resource=resource)
    desired = NormalizedSchema(
        fields=[
            FieldSpec(name="id", dtype="int64", nullable=False),
            FieldSpec(name="code", dtype="string", nullable=False),
            FieldSpec(name="extra", dtype="string", nullable=True),
        ]
    )
    plan = migrator.diff_schema(table_name="raw.items", desired=desired)
    by_field = {c.field_name: c for c in plan.changes}
    assert "extra" in by_field and by_field["extra"].change_type == "add"
    assert "id" in by_field and by_field["id"].change_type == "widen_type"


@pytest.mark.parametrize(
    "bad_sql",
    [
        "",
        "   ",
        "SELECT " + "1" * 100_000,
        "DROP TABLE raw.events",
        "SELECT * FROM file('secret.csv')",
        "SELECT * FROM system.tables",
        "SELECT * FROM raw.events INTO OUTFILE '/tmp/out.csv'",
    ],
)
def test_clickhouse_read_only_sql_refusal_table(bad_sql: str) -> None:
    engine = read_only.ClickHouseReadOnlyQuery()
    with pytest.raises(read_only.ReadOnlyQueryInvalid):
        engine.validate(bad_sql, "default")
