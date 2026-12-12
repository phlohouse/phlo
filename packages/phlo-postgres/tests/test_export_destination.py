"""Postgres table export destination: type mapping, COPY encoding and settings checks."""

from __future__ import annotations

import datetime
import decimal

import pyarrow as pa
import pytest
from phlo_postgres.export_destination import (
    PostgresTableDestination,
    _copy_ready,
    _csv_bytes,
    _dsn,
    _location,
    _postgres_type,
)
from phlo_postgres.plugin import PostgresResourceProvider

from phlo.capabilities.export_destinations import ExportTarget


def test_provider_registers_the_table_destination() -> None:
    (spec,) = PostgresResourceProvider().get_export_destinations()
    assert spec.name == "postgres_table"
    assert spec.provider.match("postgresql://u@h/db") == 10
    assert spec.provider.match("postgres://u@h/db") == 10
    assert spec.provider.match("clickhouse://u@h/db") == 0


@pytest.mark.parametrize(
    ("data_type", "expected"),
    [
        (pa.int8(), "smallint"),
        (pa.int32(), "integer"),
        (pa.int64(), "bigint"),
        (pa.uint64(), "numeric(20, 0)"),
        (pa.float64(), "double precision"),
        (pa.bool_(), "boolean"),
        (pa.string(), "text"),
        (pa.date32(), "date"),
        (pa.timestamp("us"), "timestamp"),
        (pa.timestamp("ns", "UTC"), "timestamptz"),
        (pa.decimal128(12, 3), "numeric(12, 3)"),
        (pa.binary(), "bytea"),
        (pa.list_(pa.string()), "text"),
        (pa.dictionary(pa.int8(), pa.string()), "text"),
        (pa.duration("s"), "text"),
    ],
)
def test_arrow_types_map_to_postgres(data_type: pa.DataType, expected: str) -> None:
    assert _postgres_type(data_type) == expected


def test_copy_csv_keeps_nulls_apart_from_empty_strings() -> None:
    table = pa.table(
        {
            "text": pa.array(["", None, 'say "hi"'], pa.string()),
            "blob": pa.array([b"\x00\x01", None, b"z"], pa.binary()),
            "tags": pa.array([["a"], None, []], pa.list_(pa.string())),
            "amount": pa.array([decimal.Decimal("1.50"), None, decimal.Decimal("0")]),
            "day": pa.array([datetime.date(2026, 1, 2), None, None]),
        }
    )
    lines = _csv_bytes(_copy_ready(table)).decode().splitlines()
    assert lines[0] == '"","\\x0001","[""a""]","1.50","2026-01-02"'
    assert lines[1] == ",,,,"
    assert lines[2] == '"say ""hi""","\\x7a","[]","0.00",'


@pytest.mark.parametrize(
    ("url", "options", "message"),
    [
        ("postgresql://u@h", {}, "postgresql://user@host"),
        ("postgresql://u@h/db", {"schema": ""}, "schema must be"),
        ("postgresql://u@h/db", {"sslmode": "x"}, "unknown setting"),
        ("postgresql://u@h/db", {"mode": "upsert"}, "mode must be"),
    ],
)
def test_check_rejects(url: str, options: dict, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        PostgresTableDestination().check(ExportTarget("w", url, options=options))


def test_location_never_shows_the_password() -> None:
    target = ExportTarget("w", "postgresql://u:secret@db.example:5433/warehouse")
    assert _location(target, "acme") == "postgresql://db.example:5433/warehouse?schema=acme"
    assert _dsn("postgres://u@h/db") == "postgresql://u@h/db"
