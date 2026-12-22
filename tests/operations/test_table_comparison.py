"""Copied values are compared whatever order, unit or width the stores use."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from phlo.capabilities.interfaces import TableExport
from phlo.operations.table_comparison import differences, summarise_export

AT = datetime.fromisoformat("2026-01-02T03:04:05.678901")


def _export(tmp_path, name: str, *tables: pa.Table) -> TableExport:
    files = []
    for index, table in enumerate(tables):
        files.append(tmp_path / f"{name}-{index}.parquet")
        pq.write_table(table, files[-1])
    rows = sum(table.num_rows for table in tables)
    return TableExport(table_name=name, schema=tables[0].schema, files=tuple(files), rows=rows)


def _rows(**changes) -> dict[str, list]:
    return {
        "id": [1, 2, 3],
        "at": [AT, None, AT],
        "ratio": [0.1, 0.2, 0.3],
        "price": [Decimal("1.10"), Decimal("2.20"), None],
        "name": ["é ☃", "b", None],
        "ok": [True, False, None],
        "tags": [["a"], None, ["b", "c"]],
        "raw": [b"\x00", None, b"\x01"],
        **changes,
    }


def _table(rows: dict[str, list], **types: pa.DataType) -> pa.Table:
    return pa.table({name: pa.array(values, types.get(name)) for name, values in rows.items()})


def test_the_same_rows_match_in_another_order_file_layout_and_type(tmp_path) -> None:
    source = _export(tmp_path, "source", _table(_rows(), at=pa.timestamp("us")))
    turned = {name: values[::-1] for name, values in _rows().items()}
    other = _table(turned, id=pa.int32(), at=pa.timestamp("ns", tz="UTC"))
    target = _export(tmp_path, "target", other.slice(0, 1), other.slice(1))
    assert differences(summarise_export(source), summarise_export(target)) == []


@pytest.mark.parametrize(
    ("column", "values"),
    [
        ("id", [1, 1, 3]),
        ("at", [AT.replace(microsecond=678000), None, AT]),
        ("ratio", [0.1, 0.2, 0.3001]),
        ("price", [Decimal("1.10"), Decimal("2.21"), None]),
        ("name", ["? ?", "b", None]),
        ("ok", [True, True, None]),
        ("tags", [["a"], ["b"], ["b", "c"]]),
    ],
)
def test_a_changed_value_is_reported_with_its_column(tmp_path, column, values) -> None:
    source = _export(tmp_path, "source", _table(_rows()))
    target = _export(tmp_path, "target", _table(_rows(**{column: values})))
    found = differences(summarise_export(source), summarise_export(target))
    assert [text.split(":")[0] for text in found] == [column]


def test_a_missing_and_an_extra_column_are_reported(tmp_path) -> None:
    source = _export(tmp_path, "source", pa.table({"a": [1], "b": [1]}))
    target = _export(tmp_path, "target", pa.table({"a": [1], "c": [1]}))
    found = differences(summarise_export(source), summarise_export(target))
    assert found == ["b: missing", "c: not in the source"]


def test_an_empty_table_matches_an_empty_table(tmp_path) -> None:
    schema = pa.schema([("a", pa.int64())])
    nothing = TableExport(table_name="t", schema=schema, files=(), rows=0)
    empty = _export(tmp_path, "target", schema.empty_table())
    assert differences(summarise_export(nothing), summarise_export(empty)) == []


def test_large_whole_numbers_and_not_a_number_are_summed_safely(tmp_path) -> None:
    rows = {"key": [2**62, 2**62, 2**62], "x": [float("nan"), 1.0, float("inf")]}
    summary = summarise_export(_export(tmp_path, "t", pa.table(rows)))
    assert summary["key"].total == 3 * 2**62
    assert differences(summary, summary) == []
