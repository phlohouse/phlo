"""A ClickHouse table as files, and files as a ClickHouse table."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from phlo.capabilities.interfaces import TableExport, TableTransferStore
from phlo.exceptions import PhloConfigError

from phlo_clickhouse import transfer
from phlo_clickhouse.columns import TableColumn
from phlo_clickhouse.resource import ClickHouseResource

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize(
    ("kind", "read"),
    [
        ("Int64", "`c`"),
        ("LowCardinality(Nullable(String))", "`c`"),
        ("DateTime", "CAST(`c`, 'DateTime64(0)') AS `c`"),
        (
            "Nullable(DateTime('Europe/Paris'))",
            r"CAST(`c`, 'Nullable(DateTime64(0, \'Europe/Paris\'))') AS `c`",
        ),
        ("Array(Enum8('a,b' = 1, 'it\\'s' = 2))", "CAST(`c`, 'Array(String)') AS `c`"),
        (
            "Tuple(\n    at DateTime,\n    key UUID)",
            "CAST(`c`, 'Tuple(\n    at DateTime64(0),\n    key String)') AS `c`",
        ),
        ("SimpleAggregateFunction(sum, UInt64)", "`c`"),
        ("AggregateFunction(uniq, UInt64)", "toString(`c`) AS `c`"),
        ("JSON", "toString(`c`) AS `c`"),
    ],
)
def test_every_store_can_read_what_a_column_becomes(kind: str, read: str) -> None:
    assert transfer._read_expression("c", kind) == read


def test_values_that_a_file_would_change_are_refused() -> None:
    with pytest.raises(PhloConfigError, match="cannot be copied"):
        transfer._read_expression("c", "Variant(Int32, String)")


@pytest.mark.parametrize(
    ("key", "parts"),
    [
        ("", ()),
        ("toYYYYMM(at)", (("at", "month"),)),
        ("(toYYYYMMDD(at), kind)", (("at", "day"), ("kind", "identity"))),
        ("(toYYYYMMDD(at) * 100) + toHour(at)", (("at", "hour"),)),
        ("intDiv(id, 10)", ()),
    ],
)
def test_partitions_are_named_as_other_stores_know_them(key: str, parts: tuple) -> None:
    assert transfer._partitioning(key, ["at", "kind", "id"]) == parts


class _Client:
    def __init__(self, did: list[str]) -> None:
        self.did = did

    def raw_insert(self, table: str, columns: list[str], file: Any, _set: Any, kind: str) -> None:
        # From an Arrow stream ClickHouse stores '' for a missing LowCardinality text.
        assert kind == "Parquet" and pq.read_table(file).num_rows == 2
        self.did.append(f"LOAD {table.split('.')[-1][:15]} {columns}")

    def close(self) -> None: ...


class _Server(ClickHouseResource):
    def __init__(self, *there: str) -> None:
        super().__init__(host="clickhouse.example.com")
        self.there = there
        self.did: list[str] = []
        self.fails_on = "nothing"

    def columns(self, table_name: str) -> list[TableColumn] | None:
        staged = "_phlo_staging_" in table_name
        return self._columns(table_name) if staged or table_name in self.there else None

    def _columns(self, table_name: str) -> list[TableColumn]:
        return [TableColumn("id", "Int64", False)]

    def command(self, sql: str) -> Any:
        self.did.append(sql)
        if sql.startswith(self.fails_on):
            raise RuntimeError("the server refused it")
        return 3 if sql.startswith("SELECT count()") else None

    def get_client(self) -> Any:
        return _Client(self.did)

    def words(self) -> list[str]:
        return [" ".join(sql.split(" ")[:2]) for sql in self.did if not sql.startswith("SELECT")]


def _export(folder: Path, definition: str | None = None) -> TableExport:
    data = pa.table({"id": [1, 2]})
    pq.write_table(data, folder / "part.parquet")
    kept = {transfer._DEFINITION: definition.encode()} if definition else None
    schema = data.schema.with_metadata(kept)
    return TableExport("raw.orders", schema, (folder / "part.parquet",), 2, ())


def test_a_table_is_replaced_in_one_step_once_its_rows_are_loaded(tmp_path: Path) -> None:
    server = _Server("raw.orders")
    assert isinstance(server, TableTransferStore)
    with pytest.raises(PhloConfigError, match="already has 3 rows"):
        server.import_table(export=_export(tmp_path))

    definition = "(`id` Int64) ENGINE = ReplacingMergeTree ORDER BY id"
    done = server.import_table(export=_export(tmp_path, definition), replace=True)

    assert done == {"rows_inserted": 2, "rows_deleted": 3}
    kinds = [words.split(" ")[0] for words in server.words()]
    assert kinds == ["CREATE", "CREATE", "LOAD", "EXCHANGE", "DROP"]
    assert any(sql.endswith(definition) for sql in server.did)


def test_the_old_table_stays_when_the_rows_do_not_arrive(tmp_path: Path) -> None:
    server = _Server("raw.orders")
    server.fails_on = "EXCHANGE"
    with pytest.raises(RuntimeError):
        server.import_table(export=_export(tmp_path, "(`id` Int64)"), replace=True)
    assert server.did[-1].startswith("DROP TABLE IF EXISTS") and "_phlo_staging_" in server.did[-1]


def test_a_table_that_is_not_there_gets_its_name_at_the_end(tmp_path: Path) -> None:
    server = _Server()
    server.import_table(export=_export(tmp_path))
    assert any(sql.startswith("RENAME TABLE") for sql in server.did)
    assert not any(sql.startswith("EXCHANGE") for sql in server.did)


def test_a_server_elsewhere_is_in_no_backup() -> None:
    assert _Server().outside_backup() == "the ClickHouse server clickhouse.example.com"
    assert ClickHouseResource(host="clickhouse").outside_backup() is None
