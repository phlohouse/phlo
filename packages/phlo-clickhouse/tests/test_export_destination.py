"""ClickHouse table export destination: type mapping, Arrow preparation and settings checks."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING

import pyarrow as pa
import pytest
from phlo.capabilities.export_destinations import (
    DeliveryFile,
    ExportDelivery,
    ExportDeliveryError,
    ExportTarget,
)

from phlo_clickhouse.columns import clickhouse_type, insert_ready, quote_identifier
from phlo_clickhouse.export_destination import (
    ClickHouseTableDestination,
    _database,
    _location,
)
from phlo_clickhouse.plugin import ClickHouseResourceProvider

if TYPE_CHECKING:
    from pathlib import Path


def test_provider_registers_the_table_destination() -> None:
    (spec,) = ClickHouseResourceProvider().get_export_destinations()
    assert spec.name == "clickhouse_table"
    assert spec.provider.match("clickhouses://u@h/db") == 10
    assert spec.provider.match("postgresql://u@h/db") == 0


@pytest.mark.parametrize(
    ("data_type", "expected"),
    [
        (pa.int64(), "Int64"),
        (pa.uint8(), "UInt8"),
        (pa.float16(), "Float32"),
        (pa.bool_(), "Bool"),
        (pa.date32(), "Date32"),
        (pa.timestamp("ns"), "DateTime64(6)"),
        (pa.timestamp("s", "Europe/London"), "DateTime64(6, 'Europe/London')"),
        (pa.timestamp("us", "+00:00"), "DateTime64(6, 'UTC')"),
        (pa.timestamp("us", "-05:00"), "DateTime64(6, 'UTC')"),
        (pa.decimal128(10, 2), "Decimal(10, 2)"),
        (pa.string(), "String"),
        (pa.list_(pa.int32()), "String"),
    ],
)
def test_arrow_types_map_to_clickhouse(data_type: pa.DataType, expected: str) -> None:
    assert clickhouse_type(data_type) == expected


def testinsert_ready_flattens_nested_and_normalises_timestamps() -> None:
    table = pa.table(
        {
            "tags": pa.array([["a"], None], pa.list_(pa.string())),
            "seen": pa.array([1, 2], pa.timestamp("s")),
            "colour": pa.array(["red", "red"]).dictionary_encode(),
            "span": pa.array([1, None], pa.duration("s")),
        }
    )
    ready = insert_ready(table)
    assert ready.column("tags").to_pylist() == ['["a"]', None]
    assert ready.schema.field("seen").type == pa.timestamp("us")
    assert ready.schema.field("colour").type == pa.string()
    assert ready.schema.field("span").type == pa.string()


def test_check_and_names() -> None:
    destination = ClickHouseTableDestination()
    with pytest.raises(ValueError, match="password setting"):
        destination.check(ExportTarget("c", "clickhouse://u:p@h/db"))
    with pytest.raises(ValueError, match="unknown setting"):
        destination.check(ExportTarget("c", "clickhouse://u@h/db", options={"schema": "x"}))
    destination.check(ExportTarget("c", "clickhouse://u@h/db", options={"password": "p"}))
    assert _database(ExportTarget("c", "clickhouse://u@h")) == "default"
    assert quote_identifier("we`ird") == "`we\\`ird`"
    assert _location(ExportTarget("c", "clickhouses://u@h:8443/acme"), "acme") == (
        "clickhouses://h:8443/acme"
    )


class _Server:
    """Keeps the ledger's newest row and the rows inserted into each table."""

    def __init__(self) -> None:
        self.ledger: list[list[str]] = []
        self.inserted: list[str] = []
        self.fail_on: str | None = None

    def command(self, sql: str, parameters: dict | None = None) -> int:
        return 1

    def query(self, sql: str, parameters: dict | None = None) -> SimpleNamespace:
        return SimpleNamespace(result_rows=[row[2:] for row in self.ledger[-1:]])

    def insert(self, table: str, rows: list, *, column_names: list, database: str) -> None:
        self.ledger += rows

    def raw_insert(self, table: str, *_: object) -> None:
        name = table.rpartition(".")[2].strip("`")
        if name == self.fail_on:
            raise RuntimeError("connection lost")
        self.inserted.append(name)

    def close(self) -> None: ...


def test_an_append_that_failed_half_way_does_not_add_rows_twice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = []
    for name in ("a", "b"):
        path = tmp_path / f"{name}.csv"
        path.write_text("id\n1\n")
        files.append(DeliveryFile(name, path.name, path, 5, "sum"))
    delivery = ExportDelivery("sales", "run-1", "key", tuple(files), {})
    target = ExportTarget("c", "clickhouse://u@h/db", options={"mode": "append"})
    server = _Server()
    monkeypatch.setattr("phlo_clickhouse.export_destination._client", lambda _: server)

    server.fail_on = "sales_b"
    with pytest.raises(ExportDeliveryError, match="connection lost"):
        ClickHouseTableDestination().deliver(target, delivery)
    server.fail_on = None
    assert not ClickHouseTableDestination().deliver(target, delivery).already_delivered
    assert server.inserted == ["sales_a", "sales_b"]
    assert ClickHouseTableDestination().deliver(target, delivery).already_delivered

    # Other files under the same run are new rows, not the rest of the delivery before.
    changed = ExportDelivery("sales", "run-1", "key", tuple(files[:1]), {"rows": 2})
    assert not ClickHouseTableDestination().deliver(target, changed).already_delivered
    assert server.inserted == ["sales_a", "sales_b", "sales_a"]
