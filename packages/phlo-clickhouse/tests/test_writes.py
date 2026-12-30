"""How rows get into a ClickHouse table: types, new columns, partitions and merges."""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from decimal import Decimal
from typing import TYPE_CHECKING, Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from phlo.capabilities.interfaces import QueryRows
from phlo.exceptions import PhloConfigError

from phlo_clickhouse.columns import TableColumn, column_definitions, fitted, partition_key
from phlo_clickhouse.resource import ClickHouseResource

if TYPE_CHECKING:
    from pathlib import Path

ORDERS = [("id", "String", ""), ("qty", "Nullable(Int64)", "")]


class FakeServer(ClickHouseResource):
    """Keeps the statements and the loaded rows in the order in which they were sent."""

    def __init__(self, columns: list[tuple[str, str, str]], fails_on: str = "nothing") -> None:
        super().__init__()
        self.columns = columns
        self.fails_on = fails_on
        self.did: list[str] = []
        self.rows: list[dict[str, Any]] = []

    def query(self, sql: str) -> QueryRows:
        return QueryRows(columns=[], column_types=[], rows=self.columns)

    def command(self, sql: str) -> Any:
        self.did.append(sql)
        if self.fails_on in sql:
            raise RuntimeError("the server refused it")
        return 1 if sql.startswith("SELECT count()") else None

    def _insert(self, target: str, data: pa.Table) -> None:
        self.did.append(f"LOAD {target}")
        if self.fails_on == "LOAD":
            raise RuntimeError("the server refused it")
        self.rows += data.to_pylist()

    def steps(self) -> list[str]:
        return [sql.split(" ")[0] for sql in self.did]


def _file(tmp_path: Path, rows: list[dict[str, Any]]) -> Path:
    path = tmp_path / "rows.parquet"
    schema = pa.schema([("id", pa.string()), ("qty", pa.int64())])
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), path)
    return path


def test_a_merge_never_puts_a_key_into_sql(tmp_path: Path) -> None:
    store = FakeServer(ORDERS)
    odd = "x') OR (1=1) --"
    done = store.merge_parquet(
        table_name="raw.orders", data_path=_file(tmp_path, [{"id": odd, "qty": 1}]), unique_key="id"
    )
    assert done == {"rows_inserted": 1, "rows_deleted": 1}
    assert not any(odd in sql for sql in store.did)
    assert store.rows == [{"id": odd, "qty": 1}]
    assert store.steps() == ["CREATE", "LOAD", "SELECT", "ALTER", "INSERT", "DROP"]
    delete = store.did[3]
    assert "mutations_sync = 2" in delete
    assert "`id` IN (SELECT `id` FROM `raw`.`_phlo_staging_" in delete


@pytest.mark.parametrize("fails_on", ["LOAD", "CREATE TABLE"])
def test_rows_the_server_refuses_leave_the_old_ones(tmp_path: Path, fails_on: str) -> None:
    store = FakeServer(ORDERS, fails_on)
    with pytest.raises(RuntimeError, match="refused"):
        store.merge_parquet(
            table_name="raw.orders",
            data_path=_file(tmp_path, [{"id": "a", "qty": 1}]),
            unique_key="id",
        )
    assert "ALTER" not in store.steps()


def test_rows_that_do_not_arrive_after_the_delete_are_kept(tmp_path: Path) -> None:
    store = FakeServer(ORDERS, "INSERT INTO")
    with pytest.raises(RuntimeError, match="They are kept in `raw`.`_phlo_staging_"):
        store.merge_parquet(
            table_name="raw.orders",
            data_path=_file(tmp_path, [{"id": "a", "qty": 1}]),
            unique_key="id",
        )
    assert "DROP" not in store.steps()


def test_a_key_without_a_value_is_refused_before_anything_is_written(tmp_path: Path) -> None:
    store = FakeServer(ORDERS)
    rows = [{"id": None, "qty": 1}, {"id": "a", "qty": 2}]
    with pytest.raises(ValueError, match="id of raw.orders has no value in 1 of 2 rows"):
        store.merge_parquet(
            table_name="raw.orders", data_path=_file(tmp_path, rows), unique_key="id"
        )
    assert store.did == []


def test_no_rows_change_nothing(tmp_path: Path) -> None:
    store = FakeServer(ORDERS)
    assert store.merge_parquet(
        table_name="raw.orders", data_path=_file(tmp_path, []), unique_key="id"
    ) == {"rows_inserted": 0, "rows_deleted": 0}
    assert store.did == []


def test_an_existing_table_gets_new_columns_and_keeps_its_types() -> None:
    schema = pa.schema(
        [
            pa.field("id", pa.string(), nullable=False),
            pa.field("qty", pa.int64()),
            pa.field("price", pa.decimal128(10, 2), nullable=False),
        ]
    )
    store = FakeServer([("id", "String", ""), ("qty", "Int64", "")])
    store.ensure_table(table_name="raw.orders", schema=schema)
    assert store.did[-1] == (
        "ALTER TABLE `raw`.`orders` MODIFY COLUMN `qty` Nullable(Int64), "
        "ADD COLUMN IF NOT EXISTS `price` Nullable(Decimal(10, 2))"
    )
    store = FakeServer([("id", "Int64", ""), ("qty", "Nullable(Int64)", "")])
    with pytest.raises(PhloConfigError, match="id of raw.orders is Int64, .* says String"):
        store.ensure_table(table_name="raw.orders", schema=schema)


def test_an_older_table_keeps_its_date_column() -> None:
    store = FakeServer([("born", "Nullable(Date)", "")])
    store.ensure_table(table_name="raw.people", schema=pa.schema([("born", pa.date32())]))
    assert not [statement for statement in store.did if statement.startswith("ALTER")]
    assert _fit("born", "Date", [date(1990, 5, 1)])["born"].to_pylist() == [date(1990, 5, 1)]


def test_columns_keep_what_the_schema_says() -> None:
    schema = pa.schema(
        [
            pa.field("id", pa.int64(), nullable=False),
            ("odd `name", pa.string()),
            ("at", pa.timestamp("us", tz="Europe/London")),
            ("born", pa.date32()),
            ("price", pa.decimal128(38, 2)),
            ("tags", pa.list_(pa.string())),
        ]
    )
    assert column_definitions(schema) == [
        "`id` Int64",
        "`odd \\`name` Nullable(String)",
        "`at` Nullable(DateTime64(6, 'UTC'))",
        "`born` Nullable(Date32)",
        "`price` Nullable(Decimal(38, 2))",
        "`tags` Nullable(String)",
    ]


def test_partitions_follow_the_transform() -> None:
    schema = pa.schema([pa.field("at", pa.timestamp("us"), nullable=False), ("team", pa.string())])
    assert partition_key([("at", "day")], schema) == ("toYYYYMMDD(`at`)", False)
    assert partition_key([("at", "month"), "team"], schema) == ("toYYYYMM(`at`), `team`", True)
    assert partition_key(None, schema) == ("", False)
    with pytest.raises(PhloConfigError, match="'bucket\\[4\\]'"):
        partition_key([("at", "bucket[4]")], schema)
    with pytest.raises(PhloConfigError, match="'when'"):
        partition_key([("when", "day")], schema)


def _fit(name: str, clickhouse_type: str, values: Any) -> pa.Table:
    return fitted(pa.table({name: values}), [TableColumn(name, clickhouse_type, False)], "raw.t")


def test_values_arrive_as_they_are() -> None:
    assert _fit("n", "Nullable(Int64)", [9007199254740993, None])["n"].to_pylist() == [
        9007199254740993,
        None,
    ]
    assert _fit("d", "Date32", [date(1955, 3, 2)])["d"].to_pylist() == [date(1955, 3, 2)]
    assert _fit("p", "Decimal(10, 2)", [Decimal("1.1")])["p"].to_pylist() == [Decimal("1.10")]
    assert _fit("p", "Decimal(10, 2)", [0.1 + 0.2])["p"].to_pylist() == [Decimal("0.30")]
    assert _fit("p", "Decimal(10, 2)", [7])["p"].to_pylist() == [Decimal("7.00")]
    assert _fit("l", "String", [[1, 2]])["l"].to_pylist() == ["[1, 2]"]
    assert _fit("t", "String", [time(1, 2)])["t"].to_pylist() == ["01:02:00.000000"]
    assert _fit("e", "Nullable(Int64)", pa.nulls(2))["e"].type == pa.int64()


@pytest.mark.parametrize(
    ("clickhouse_type", "values", "said"),
    [
        ("Int64", [1, None], "cannot be empty, and 1 rows"),
        ("Int8", [300], "is Int8, and the data holds int64"),
        ("Int64", ["a"], "is Int64, and the data holds string"),
        ("Decimal(10, 2)", [1.005], r"is Decimal\(10, 2\), and the data holds double"),
        ("Date", [date(1955, 3, 2)], "keeps 1970 to 2149 only"),
        ("DateTime64(6, 'UTC')", [datetime(1755, 1, 1, tzinfo=UTC)], "from 1900 to 2299"),
    ],
)
def test_values_that_would_change_are_refused(
    clickhouse_type: str, values: list[Any], said: str
) -> None:
    with pytest.raises(ValueError, match=said):
        _fit("a", clickhouse_type, values)


def test_columns_must_match_the_table() -> None:
    columns = [TableColumn("id", "Int64", False), TableColumn("at", "DateTime", True)]
    assert fitted(pa.table({"id": [1]}), columns, "raw.t").num_rows == 1
    with pytest.raises(ValueError, match="raw.t has no column extra"):
        fitted(pa.table({"id": [1], "extra": [1]}), columns, "raw.t")
    with pytest.raises(ValueError, match="lacks the required column id"):
        fitted(pa.table({"at": [datetime(2026, 1, 1, tzinfo=UTC)]}), columns, "raw.t")
