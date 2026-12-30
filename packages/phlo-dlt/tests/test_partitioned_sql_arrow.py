"""Tests for the Arrow batch path of partitioned SQL ingestion.

Fetched rows go to DLT as Arrow tables typed the way DLT types Python rows.
These tests stage the same rows through DLT both ways and compare the staged
Parquet, check the per-batch typing rules, and check that a batch Arrow cannot
hold falls back to row dictionaries for the rest of the partition.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from functools import partial
from typing import TYPE_CHECKING, Any

import pandera.pandas as pandera
import pyarrow as pa
import pyarrow.parquet as pq
from pandera.typing import Series

from phlo_dlt import dlt_helpers, partitioned_sql
from phlo_dlt.partitioned_sql import (
    PartitionedSqlConfig,
    PartitionWindow,
    partitioned_sql_resource,
    run_partitioned_sql,
    run_partitioned_sql_batches,
)

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


@dataclass
class FakeCursor:
    rows: list[tuple[Any, ...]]
    columns: list[str]
    description: list[tuple[str]] = field(init=False)

    def __post_init__(self) -> None:
        self.description = [(column,) for column in self.columns]

    def execute(self, sql: str, params: dict[str, Any]) -> None:
        del sql, params

    def fetchmany(self, size: int) -> list[tuple[Any, ...]]:
        batch, self.rows = self.rows[:size], self.rows[size:]
        return batch

    def close(self) -> None:
        return None


@dataclass
class FakeConnection:
    rows: list[tuple[Any, ...]]
    columns: list[str]

    def cursor(self) -> FakeCursor:
        return FakeCursor(list(self.rows), self.columns)

    def close(self) -> None:
        return None


class Contract(pandera.DataFrameModel):
    """Declares a text column holding ISO timestamps and a date column."""

    id: Series[int]
    changed_at: Series[str]
    day: Series[date]


WINDOW = PartitionWindow("2024-01-01", "2024-01-01", "2024-01-02")


def _config(tmp_path: Path, fetch_size: int = 4) -> PartitionedSqlConfig:
    template = tmp_path / "events.sql"
    template.write_text("select * from events", encoding="utf-8")
    return PartitionedSqlConfig(
        sql_template_path=template, fetch_size=fetch_size, row_defaults={"source": "erp"}
    )


def _rows_with_hints(config: Any, *, window: Any, connect: Any, hints: Any = None) -> Any:
    del hints
    return run_partitioned_sql(config, window=window, connect=connect)


def _batches(tmp_path: Path, rows: list[tuple[Any, ...]], columns: list[str]) -> list[Any]:
    connection = FakeConnection(rows, columns)
    return list(
        run_partitioned_sql_batches(_config(tmp_path), window=WINDOW, connect=lambda: connection)
    )


def _stage(
    tmp_path: Path,
    rows: list[tuple[Any, ...]],
    columns: list[str],
    monkeypatch: pytest.MonkeyPatch,
    *,
    as_rows: bool,
) -> pa.Table:
    """Stage rows through DLT and read back the combined Parquet without DLT's own columns."""
    if as_rows:
        monkeypatch.setattr(partitioned_sql, "run_partitioned_sql_batches", _rows_with_hints)
    connection = FakeConnection(rows, columns)
    resource = partitioned_sql_resource(
        _config(tmp_path), window=WINDOW, connect=lambda: connection, name="events"
    )
    staged = dlt_helpers.extract_to_parquet(
        resource, pipeline_name=f"sql_arrow_{uuid.uuid4().hex}", log=logging.getLogger(__name__)
    )
    monkeypatch.undo()
    (path,) = dlt_helpers._combine_staged_parquet(staged.parquet_paths)
    table = pq.read_table(path)
    names = sorted(name for name in table.column_names if not name.startswith("_dlt"))
    return table.select(names).sort_by("id")


def _identity(value: Any) -> Any:
    return value


TYPED_COLUMNS = ["id", "amount", "created", "day", "late", "offset_at", "flag", "raw", "text_at"]


def _typed_rows(count: int) -> list[tuple[Any, ...]]:
    plus_two = timezone(timedelta(hours=2))
    return [
        (
            index,
            Decimal("1.25") * index,
            datetime(2024, 1, 1, 10, tzinfo=UTC).replace(tzinfo=None) + timedelta(seconds=index),
            date(2024, 1, 1),
            None if index < 6 else f"late-{index}",
            datetime(2024, 1, 1, 12, tzinfo=plus_two),
            index % 2 == 0,
            b"\x01",
            f"2024-01-01 10:00:{index % 60:02d}",
        )
        for index in range(count)
    ]


def test_staged_parquet_matches_the_row_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows = _typed_rows(10)

    by_rows = _stage(tmp_path, rows, TYPED_COLUMNS, monkeypatch, as_rows=True)
    by_arrow = _stage(tmp_path, rows, TYPED_COLUMNS, monkeypatch, as_rows=False)

    assert by_arrow.schema == by_rows.schema
    assert by_arrow.equals(by_rows)
    assert by_arrow.schema.field("created").type == pa.timestamp("us", "UTC")
    assert by_arrow.schema.field("text_at").type == pa.timestamp("us", "UTC")
    assert by_arrow.schema.field("amount").type == pa.decimal128(38, 9)


def test_fallback_batches_stage_like_the_row_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows = [
        (index, index if index < 5 else f"text-{index}", {"a": 1} if index > 8 else None)
        for index in range(12)
    ]
    columns = ["id", "mixed", "nested"]

    by_rows = _stage(tmp_path, rows, columns, monkeypatch, as_rows=True)
    by_arrow = _stage(tmp_path, rows, columns, monkeypatch, as_rows=False)

    assert by_arrow.schema == by_rows.schema
    assert by_arrow.equals(by_rows)


def test_batches_are_arrow_until_one_cannot_be_held(tmp_path: Path) -> None:
    rows = [(index, {"nested": index} if index == 5 else None) for index in range(10)]

    batches = _batches(tmp_path, rows, ["id", "payload"])

    assert [type(item).__name__ for item in batches] == ["Table"] + ["dict"] * 6
    first = batches[0]
    assert first.column_names == ["partition_date", "source", "id"]
    assert first["id"].to_pylist() == [0, 1, 2, 3]
    assert batches[1] == {"partition_date": "2024-01-01", "source": "erp", "id": 4, "payload": None}


def test_column_types_are_fixed_by_the_first_values(tmp_path: Path) -> None:
    rows = [
        (1, None, "2024-01-01T10:00:00Z"),
        (2, None, "2024-01-01T11:00:00+01:00"),
        (3, None, None),
        (4, None, "2024-01-01T13:00:00+01:00"),
        (5, 2.5, None),
        (6, 3.0, "2024-01-02T09:30:00"),
        (7, None, None),
        (8, 1, "2024-01-03 08:00:00"),
        (9, None, None),
    ]

    batches = _batches(tmp_path, rows, ["id", "score", "seen_at"])

    assert all(isinstance(batch, pa.Table) for batch in batches)
    first, second, third = batches
    assert "score" not in first.column_names
    assert second.schema.field("score").type == pa.float64()
    assert third.schema.field("score").type == pa.float64()
    assert third["score"].to_pylist() == [None]
    assert {batch.schema.field("seen_at").type for batch in batches} == {pa.timestamp("us", "UTC")}
    seen = [value for batch in batches for value in batch["seen_at"].to_pylist()]
    assert [value.astimezone(UTC) if value else None for value in seen] == [
        datetime(2024, 1, 1, 10, tzinfo=UTC),
        datetime(2024, 1, 1, 10, tzinfo=UTC),
        None,
        datetime(2024, 1, 1, 12, tzinfo=UTC),
        None,
        datetime(2024, 1, 2, 9, 30, tzinfo=UTC),
        None,
        datetime(2024, 1, 3, 8, tzinfo=UTC),
        None,
    ]


def test_a_batch_mixing_timestamp_spellings_falls_back_to_rows(tmp_path: Path) -> None:
    rows = [(1, "2024-01-01T10:00:00Z"), (2, "2024-01-01T10:00:00")]

    batches = _batches(tmp_path, rows, ["id", "seen_at"])

    assert [type(batch).__name__ for batch in batches] == ["dict", "dict"]


def test_values_that_do_not_fit_the_fixed_type_fall_back_to_rows(tmp_path: Path) -> None:
    rows = [(index, index) for index in range(4)] + [(4, 2**70), (5, 1)]

    batches = _batches(tmp_path, rows, ["id", "big"])

    assert isinstance(batches[0], pa.Table)
    assert batches[1:] == [
        {"partition_date": "2024-01-01", "source": "erp", "id": 4, "big": 2**70},
        {"partition_date": "2024-01-01", "source": "erp", "id": 5, "big": 1},
    ]


def test_selected_values_override_row_defaults(tmp_path: Path) -> None:
    rows = [("crm", 1)]

    (batch,) = _batches(tmp_path, rows, ["source", "id"])

    assert batch.to_pylist() == [{"partition_date": "2024-01-01", "source": "crm", "id": 1}]


def test_combining_staged_files_decodes_dictionary_columns(tmp_path: Path) -> None:
    encoded = tmp_path / "arrow.parquet"
    plain = tmp_path / "rows.parquet"
    pq.write_table(pa.table({"_dlt_load_id": pa.array(["1"]).dictionary_encode()}), encoded)
    pq.write_table(pa.table({"_dlt_load_id": ["1"], "extra": [2]}), plain)

    (combined,) = dlt_helpers._combine_staged_parquet([encoded, plain])

    table = pq.read_table(combined)
    assert table.schema.field("_dlt_load_id").type == pa.string()
    assert table.to_pylist() == [
        {"_dlt_load_id": "1", "extra": None},
        {"_dlt_load_id": "1", "extra": 2},
    ]


def _hinted_batches(
    tmp_path: Path, rows: list[tuple[Any, ...]], columns: list[str], hints: dict[str, Any]
) -> list[Any]:
    connection = FakeConnection(rows, columns)
    return list(
        run_partitioned_sql_batches(
            _config(tmp_path), window=WINDOW, connect=lambda: connection, hints=hints
        )
    )


def test_text_hints_keep_iso_strings_as_text(tmp_path: Path) -> None:
    rows = [(1, "2024-01-01T10:00:00Z", "2024-01-02")]

    (batch,) = _hinted_batches(
        tmp_path,
        rows,
        ["id", "changed_at", "day"],
        {"changed_at": {"data_type": "text"}, "day": {"data_type": "date"}},
    )

    assert batch.schema.field("changed_at").type == pa.string()
    assert batch.schema.field("day").type == pa.date32()
    assert batch["day"].to_pylist() == [date(2024, 1, 2)]


def test_text_hints_on_other_values_fall_back_to_rows(tmp_path: Path) -> None:
    batches = _hinted_batches(tmp_path, [(1, 7)], ["id", "code"], {"code": {"data_type": "text"}})

    assert batches == [{"partition_date": "2024-01-01", "source": "erp", "id": 1, "code": 7}]


def test_hints_arrow_cannot_express_keep_the_row_path(tmp_path: Path) -> None:
    batches = _hinted_batches(tmp_path, [(1, "x")], ["id", "doc"], {"doc": {"data_type": "json"}})

    assert batches == [{"partition_date": "2024-01-01", "source": "erp", "id": 1, "doc": "x"}]


def test_validation_schema_text_columns_reach_the_arrow_batches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows = [(index, "2024-01-01T10:00:00Z", date(2024, 1, 2)) for index in range(6)]
    columns = ["id", "changed_at", "day"]
    staged: dict[bool, pa.Table] = {}
    for as_rows in (True, False):
        if as_rows:
            monkeypatch.setattr(partitioned_sql, "run_partitioned_sql_batches", _rows_with_hints)
        connection = FakeConnection(rows, columns)
        resource = dlt_helpers.apply_validation_schema_hints(
            partitioned_sql_resource(
                _config(tmp_path),
                window=WINDOW,
                connect=partial(_identity, connection),
                name="events",
            ),
            Contract,
        )
        result = dlt_helpers.extract_to_parquet(
            resource,
            pipeline_name=f"sql_arrow_{uuid.uuid4().hex}",
            log=logging.getLogger(__name__),
        )
        monkeypatch.undo()
        (path,) = dlt_helpers._combine_staged_parquet(result.parquet_paths)
        table = pq.read_table(path)
        staged[as_rows] = table.select(sorted(c for c in table.column_names if c[:4] != "_dlt"))

    assert staged[False].schema.field("changed_at").type == pa.string()
    assert staged[False].schema.field("day").type == pa.date32()
    assert staged[False].sort_by("id").equals(staged[True].sort_by("id"))
