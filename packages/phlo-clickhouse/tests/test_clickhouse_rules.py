"""Behavioral rules for ClickHouse CLI, columns, schema conversion, settings, read-only and transfer."""

from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from click.testing import CliRunner

from phlo_clickhouse import cli, columns, read_only, schema_conversion, settings, transfer
from phlo_clickhouse.schema_conversion import SchemaConversionError

if TYPE_CHECKING:
    from pathlib import Path


def test_clickhouse_cli_refuses_both_query_and_file(tmp_path: Path) -> None:
    sql_file = tmp_path / "q.sql"
    sql_file.write_text("SELECT 1")
    result = CliRunner().invoke(
        cli.clickhouse_group, ["query", "SELECT 1", "--file", str(sql_file)]
    )
    assert result.exit_code != 0
    assert "not both" in result.output.lower() or "either" in result.output.lower()


def test_clickhouse_columns_casts_float16_to_float32() -> None:
    table = pa.table({"x": pa.array(np.array([1.5, 2.5], dtype=np.float16), type=pa.float16())})
    ready = columns.insert_ready(table)
    assert pa.types.is_float32(ready.schema.field("x").type)


def test_clickhouse_schema_conversion_rejects_dict_and_unsupported_types() -> None:
    with pytest.raises(SchemaConversionError, match="Dicts are not supported"):
        schema_conversion._map_type("payload", dict[str, str])

    @dataclass
    class _Weird:
        x: int

    with pytest.raises(SchemaConversionError, match="Unsupported type"):
        schema_conversion._map_scalar("obj", _Weird)


def test_clickhouse_settings_populates_native_port(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLICKHOUSE_NATIVE_PORT", "19999")
    cfg = settings.ClickHouseSettings()
    assert cfg.clickhouse_native_port == 19999


def test_clickhouse_transfer_strips_low_cardinality_and_inserts_rows(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert transfer._read_expression("country", "LowCardinality(String)") == "`country`"
    assert transfer._read_expression("status", "LowCardinality(Nullable(String))") == "`status`"

    parquet_path = tmp_path / "part-00000.parquet"
    pq.write_table(pa.table({"id": [1, 2], "name": ["a", "b"]}), parquet_path)

    inserted: list[Any] = []
    monkeypatch.setattr(
        transfer,
        "insert_rows",
        lambda client, target, data, insert_settings: inserted.append((target, data.num_rows)),
    )
    monkeypatch.setattr(transfer, "fitted", lambda tbl, cols, name: tbl)

    class FakeClient:
        def command(self, sql: str, **kw: Any) -> None:
            return None

        def query(self, sql: str, **kw: Any) -> Any:
            return SimpleNamespace(result_rows=[("id", "Int64"), ("name", "String")])

        def close(self) -> None:
            return None

    fake_client = FakeClient()
    col_specs = [
        SimpleNamespace(name="id", ch_type="Int64", nullable=False),
        SimpleNamespace(name="name", ch_type="String", nullable=False),
    ]
    store = SimpleNamespace(
        ensure_table=lambda **kw: None,
        get_client=lambda: fake_client,
        command=lambda sql: None,
        columns=lambda name: col_specs,
        count_rows=lambda *, table_name: 0,
        escaped_name=lambda name: tuple(name.split(".", 1)),
    )
    export = SimpleNamespace(
        table_name="raw.orders",
        schema=pa.schema([("id", pa.int64()), ("name", pa.string())]),
        files=(parquet_path,),
        rows=2,
        partition_spec=(),
    )
    transfer.import_table(store, export, replace=False, staging="orders__load")
    assert inserted and inserted[0][1] == 2


def test_clickhouse_read_only_passes_4mib_max_query_size(monkeypatch: pytest.MonkeyPatch) -> None:
    seen_settings: list[dict[str, Any]] = []

    class FakeClient:
        def query(self, sql: str, *, settings: dict[str, Any], **kw: Any) -> Any:
            seen_settings.append(settings)
            return SimpleNamespace(
                column_names=["x"],
                column_types=[SimpleNamespace(name="Int64")],
                result_rows=[(1,)],
            )

        def close(self) -> None:
            return None

    reader = read_only.ClickHouseReadOnlyQuery()
    monkeypatch.setattr(
        read_only,
        "ClickHouseResource",
        lambda database="default": SimpleNamespace(get_client=lambda: FakeClient()),
    )
    budget = SimpleNamespace(seconds=30.0, max_rows=100, response_bytes=1024 * 1024)
    reader._run("SELECT 1", "default", 100, budget, "q-1")
    assert seen_settings[0]["max_query_size"] == 4 * 1024 * 1024


def test_clickhouse_resource_refuses_non_main_ref_and_dropped_delay_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from datetime import UTC, datetime

    from phlo.exceptions import PhloConfigError

    from phlo_clickhouse import dropped, resource

    res = resource.ClickHouseResource()
    with pytest.raises(PhloConfigError):
        res.describe_table(table_name="raw.orders", override_ref="feature")

    # dropped_tables with delay=0 computes dropped_at == kept_until (not kept_until - 1s).
    ts = 1_700_000_000

    class FakeStore:
        def execute(self, sql: str) -> list[tuple[Any, ...]]:
            if "system.dropped_tables" in sql:
                return [("raw", "orders", "uuid-1", ts, 0)]
            return []

    found = list(dropped.dropped_tables(FakeStore(), since=None, table_name=None, ignored=None))
    assert len(found) == 1
    assert found[0].dropped_at == datetime.fromtimestamp(ts, UTC)
