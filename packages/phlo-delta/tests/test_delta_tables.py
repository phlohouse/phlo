"""Delta loads and upkeep on real local tables."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from deltalake import DeltaTable
from phlo.exceptions import PhloConfigError

from phlo_delta import helpers, tables

SCHEMA = pa.schema([("id", pa.int64()), ("v", pa.string())])


@pytest.fixture(autouse=True)
def warehouse(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    settings = SimpleNamespace(delta_warehouse_path=str(tmp_path / "delta"))
    settings.get_storage_options = dict
    monkeypatch.setattr(tables, "get_settings", lambda: settings)
    return tmp_path


def _file(tmp_path: Path, columns: dict[str, Any]) -> Path:
    path = tmp_path / f"{len(list(tmp_path.glob('*.parquet')))}.parquet"
    pq.write_table(pa.table(columns), path)
    return path


def _rows(tmp_path: Path, table: str) -> list[dict[str, Any]]:
    held = DeltaTable(str(tmp_path / "delta" / "raw" / table))
    return sorted(held.to_pyarrow_table(engine="datafusion").to_pylist(), key=lambda row: str(row))


def test_a_merge_refuses_a_column_that_the_table_lacks(tmp_path: Path) -> None:
    tables.ensure_table("raw.t", SCHEMA)
    tables.merge_to_table("raw.t", _file(tmp_path, {"id": [1], "v": ["a"]}), "id")
    with pytest.raises(PhloConfigError, match=r"raw\.t does not have: price"):
        tables.merge_to_table(
            "raw.t", _file(tmp_path, {"id": [1, 2], "v": ["b", "c"], "price": [1, 2]}), "id"
        )
    assert _rows(tmp_path, "t") == [{"id": 1, "v": "a"}]


def test_a_null_merge_key_is_refused(tmp_path: Path) -> None:
    tables.ensure_table("raw.t", SCHEMA)
    with pytest.raises(PhloConfigError, match="'id' is null in 2 staged row"):
        tables.merge_to_table(
            "raw.t", _file(tmp_path, {"id": [1, None, None], "v": ["a", "b", "c"]}), "id"
        )
    assert _rows(tmp_path, "t") == []


@pytest.mark.parametrize("key", ["order id", "orderId", "order", 'say "id"', "a.b"])
def test_a_merge_key_can_have_any_name(tmp_path: Path, key: str) -> None:
    tables.ensure_table("raw.t", pa.schema([(key, pa.int64()), ("v", pa.string())]))
    tables.merge_to_table("raw.t", _file(tmp_path, {key: [1], "v": ["a"]}), key)
    result = tables.merge_to_table("raw.t", _file(tmp_path, {key: [1, 2], "v": ["b", "c"]}), key)
    assert (result["rows_updated"], result["rows_inserted"]) == (1, 1)
    assert [row["v"] for row in _rows(tmp_path, "t")] == ["b", "c"]


def test_vacuum_removes_the_files_it_counts(tmp_path: Path) -> None:
    tables.ensure_table("raw.t", SCHEMA)
    for value in ("a", "b", "c"):
        tables.overwrite_table("raw.t", _file(tmp_path, {"id": [1], "v": [value]}))
    folder = tmp_path / "delta" / "raw" / "t"
    before = len(list(folder.glob("*.parquet")))

    result = tables.remove_orphan_files("raw.t", retain_hours=0)

    assert result["files_removed"] == 2
    assert len(list(folder.glob("*.parquet"))) == before - 2
    assert _rows(tmp_path, "t") == [{"id": 1, "v": "c"}]


def test_the_size_and_schema_of_a_table(tmp_path: Path) -> None:
    tables.ensure_table("raw.t", SCHEMA)
    tables.append_to_table("raw.t", _file(tmp_path, {"id": [1], "v": ["a"]}))
    (data,) = (tmp_path / "delta" / "raw" / "t").glob("*.parquet")
    stats = tables.get_table_stats("raw.t")
    assert (stats["file_count"], stats["total_size_bytes"]) == (1, data.stat().st_size)
    assert helpers.load_table_schema("raw.t") == SCHEMA


@pytest.mark.parametrize("write", ["append", "merge", "overwrite"])
def test_a_decimal_column_keeps_every_digit_or_refuses_the_value(
    tmp_path: Path, write: str
) -> None:
    tables.ensure_table("raw.t", pa.schema([("id", pa.int64()), ("price", pa.decimal128(10, 2))]))

    def load(price: Any) -> None:
        path = _file(tmp_path, {"id": [1], "price": price})
        if write == "merge":
            tables.merge_to_table("raw.t", path, "id")
        else:
            {"append": tables.append_to_table, "overwrite": tables.overwrite_table}[write](
                "raw.t", path
            )

    for lost in (pa.array([Decimal("1.005")], pa.decimal128(38, 9)), [1.005], [123456789]):
        with pytest.raises(ValueError, match=r"Unsafe cast for raw\.t\.price"):
            load(lost)
    assert _rows(tmp_path, "t") == []
    load(pa.array([Decimal("19.99")], pa.decimal128(38, 9)))
    assert _rows(tmp_path, "t") == [{"id": 1, "price": Decimal("19.99")}]


def test_a_column_without_any_value_in_the_batch_is_null_in_the_table(tmp_path: Path) -> None:
    tables.ensure_table("raw.t", SCHEMA)
    tables.append_to_table("raw.t", _file(tmp_path, {"id": [1, 2], "v": ["a", "b"]}))
    tables.append_to_table("raw.t", _file(tmp_path, {"id": [3]}))
    tables.merge_to_table("raw.t", _file(tmp_path, {"id": [1]}), "id")
    assert _rows(tmp_path, "t") == [
        {"id": 1, "v": None},
        {"id": 2, "v": "b"},
        {"id": 3, "v": None},
    ]
    tables.overwrite_table("raw.t", _file(tmp_path, {"id": [4]}))
    assert _rows(tmp_path, "t") == [{"id": 4, "v": None}]


@pytest.mark.parametrize("write", [tables.append_to_table, tables.overwrite_table])
def test_a_batch_must_hold_every_required_column(tmp_path: Path, write: Any) -> None:
    tables.ensure_table("raw.t", pa.schema([SCHEMA.field("id").with_nullable(False), SCHEMA[1]]))
    with pytest.raises(ValueError, match="Required target column 'id' is missing"):
        write("raw.t", _file(tmp_path, {"v": ["a"]}))


@pytest.mark.parametrize("write", [tables.append_to_table, tables.overwrite_table])
def test_writes_refuse_a_column_that_the_table_lacks(tmp_path: Path, write: Any) -> None:
    tables.ensure_table("raw.t", SCHEMA)
    with pytest.raises(PhloConfigError, match=r"raw\.t does not have: price"):
        write("raw.t", _file(tmp_path, {"id": [1], "v": ["b"], "price": [1]}))


def test_rolling_back_to_the_current_version_changes_nothing(tmp_path: Path) -> None:
    tables.ensure_table("raw.t", SCHEMA)
    tables.append_to_table("raw.t", _file(tmp_path, {"id": [1], "v": ["a"]}))
    tables.rollback_table_to_version("raw.t", 1)
    assert _rows(tmp_path, "t") == [{"id": 1, "v": "a"}]
    tables.rollback_table_to_version("raw.t", 0)
    assert _rows(tmp_path, "t") == []


def test_a_change_that_another_writer_got_ahead_of_is_made_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tables.time, "sleep", lambda _seconds: None)
    tables.ensure_table("raw.t", SCHEMA)
    tables.append_to_table("raw.t", _file(tmp_path, {"id": [1, 2], "v": ["a", "b"]}))
    uri = str(tmp_path / "delta" / "raw" / "t")
    ahead = iter([{"v": "'x'"}])

    def with_another_writer(change: str) -> None:
        real = getattr(DeltaTable, change)

        def late(self: DeltaTable, *args: Any, **kwargs: Any) -> Any:
            if updates := next(ahead, None):
                DeltaTable(uri).update(updates=updates, predicate="id = 1")
            return real(self, *args, **kwargs)

        monkeypatch.setattr(DeltaTable, change, late)

    with_another_writer("merge")
    tables.merge_to_table("raw.t", _file(tmp_path, {"id": [1, 3], "v": ["c", "d"]}), "id")
    assert _rows(tmp_path, "t") == [
        {"id": 1, "v": "c"},
        {"id": 2, "v": "b"},
        {"id": 3, "v": "d"},
    ]
    ahead = iter([{"v": "'y'"}])
    with_another_writer("delete")
    tables.delete_rows_from_table("raw.t", "id < 3")
    assert _rows(tmp_path, "t") == [{"id": 3, "v": "d"}]
