"""ClickHouse table export destination: type mapping, Arrow preparation and settings checks."""

from __future__ import annotations

import pyarrow as pa
import pytest
from phlo.capabilities.export_destinations import ExportTarget

from phlo_clickhouse.columns import clickhouse_type, insert_ready, quote_identifier
from phlo_clickhouse.export_destination import (
    ClickHouseTableDestination,
    _database,
    _location,
)
from phlo_clickhouse.plugin import ClickHouseResourceProvider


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
