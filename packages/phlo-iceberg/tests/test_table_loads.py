"""Loads into real Iceberg tables: merge keys, partition fields and field ids."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from pandera.pandas import DataFrameModel
from pyiceberg.catalog.sql import SqlCatalog

from phlo_iceberg.schema_conversion import pandera_to_iceberg
from phlo_iceberg.tables import ensure_table, merge_to_table

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    warehouse = tmp_path / "warehouse"
    warehouse.mkdir()
    catalog = SqlCatalog(
        "loads", uri=f"sqlite:///{tmp_path / 'catalog.db'}", warehouse=warehouse.as_uri()
    )
    catalog.create_namespace("raw")
    monkeypatch.setattr("phlo_iceberg.tables.get_catalog", lambda ref: catalog)
    monkeypatch.setattr("phlo_iceberg.catalog.get_catalog", lambda ref: catalog)
    yield catalog
    catalog.engine.dispose()


def _merge(tmp_path: Path, table: str, rows: pa.Table, key: str | list[str]) -> dict[str, int]:
    path = tmp_path / f"{uuid.uuid4().hex}.parquet"
    pq.write_table(rows, path)
    return merge_to_table(table, path, unique_key=key)


def _rows(catalog, table: str) -> list[dict]:
    return catalog.load_table(table).scan().to_arrow().to_pylist()


def test_a_wide_table_is_partitioned_by_the_requested_column(catalog) -> None:
    names = [f"c{index}" for index in range(110)]
    model = type("Wide", (DataFrameModel,), {"__annotations__": dict.fromkeys(names, str)})
    schema = pandera_to_iceberg(model)
    ids = [field.field_id for field in schema.fields]
    assert len(ids) == len(set(ids))
    table = ensure_table("raw.wide", schema, partition_spec=[("c101", "identity")])
    (field,) = table.spec().fields
    assert table.schema().find_column_name(field.source_id) == "c101"


def test_a_partition_field_may_share_its_usual_name_with_a_column(catalog) -> None:
    schema = pa.schema([("ts", pa.timestamp("us")), ("ts_day", pa.string())])
    table = ensure_table("raw.named", schema, partition_spec=[("ts", "day")])
    assert [str(field.transform) for field in table.spec().fields] == ["day"]


def test_a_changed_partition_spec_is_reported(catalog, monkeypatch) -> None:
    warnings = []
    monkeypatch.setattr(
        "phlo_iceberg.tables.logger.warning", lambda event, **fields: warnings.append(fields)
    )
    schema = pa.schema([("ts", pa.timestamp("us")), ("kind", pa.string())])
    ensure_table("raw.parts", schema, partition_spec=[("ts", "day")])
    ensure_table("raw.parts", schema, partition_spec=[("ts", "day")])
    ensure_table("raw.parts", schema)
    assert warnings == []
    ensure_table("raw.parts", schema, partition_spec=[("ts", "month")])
    (warning,) = warnings
    assert warning["table_name"] == "raw.parts"
    assert warning["current"] == [("ts", "day")]
    assert warning["requested"] == [("ts", "month")]


@pytest.mark.parametrize(
    ("keys", "message"),
    [
        (pa.array(["a", None, None]), "Merge key 'id' is null in 2 of 3 rows .*raw.keys"),
        (pa.array([1.0, float("nan"), 2.0]), "Merge key 'id' is null in 1 of 3 rows .*raw.keys"),
    ],
)
def test_a_null_merge_key_is_refused_by_name(catalog, tmp_path, keys, message) -> None:
    rows = pa.table({"id": keys, "v": [1, 2, 3]})
    ensure_table("raw.keys", rows.schema)
    with pytest.raises(ValueError, match=message):
        _merge(tmp_path, "raw.keys", rows, "id")
    assert _rows(catalog, "raw.keys") == []


def test_a_uuid_merge_key_is_refused_by_name(catalog, tmp_path) -> None:
    rows = pa.table({"id": pa.array([uuid.uuid4().bytes], pa.uuid()), "v": [1]})
    ensure_table("raw.uuids", rows.schema)
    with pytest.raises(ValueError, match="Merge key 'id' for raw.uuids .*load it as text"):
        _merge(tmp_path, "raw.uuids", rows, "id")


def test_a_merge_key_of_two_columns_replaces_only_matching_pairs(catalog, tmp_path) -> None:
    def batch(rows: list[tuple[str, int, str]]) -> pa.Table:
        return pa.Table.from_pylist(
            [dict(zip(("site", "id", "v"), row, strict=True)) for row in rows]
        )

    ensure_table("raw.pairs", batch([("a", 1, "x")]).schema)
    old = batch([("a", 1, "old"), ("a", 2, "old"), ("b", 1, "old"), ("b", 2, "old")])
    _merge(tmp_path, "raw.pairs", old, ["site", "id"])
    result = _merge(
        tmp_path, "raw.pairs", batch([("a", 1, "new"), ("b", 2, "new")]), ["site", "id"]
    )
    assert result == {"rows_deleted": 2, "rows_inserted": 2}
    assert {(row["site"], row["id"]): row["v"] for row in _rows(catalog, "raw.pairs")} == {
        ("a", 1): "new",
        ("a", 2): "old",
        ("b", 1): "old",
        ("b", 2): "new",
    }
    with pytest.raises(ValueError, match="Merge key 'id' is null in 1 of 1 rows"):
        _merge(tmp_path, "raw.pairs", batch([("a", None, "new")]), ["site", "id"])
