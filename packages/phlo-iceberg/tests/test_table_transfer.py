"""Iceberg tables export to Parquet and import into a new table for `phlo migrate tables`."""

from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from phlo.capabilities import TableExport, TableTransferStore
from phlo.exceptions import PhloConfigError
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.schema import Schema
from pyiceberg.types import LongType, NestedField, StringType

from phlo_iceberg.resource import IcebergResource

if TYPE_CHECKING:
    from pathlib import Path

SCHEMA = Schema(
    NestedField(1, "id", LongType(), required=True),
    NestedField(2, "kind", StringType()),
)


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    warehouse = tmp_path / "warehouse"
    warehouse.mkdir()
    catalog = SqlCatalog(
        "transfer", uri=f"sqlite:///{tmp_path / 'catalog.db'}", warehouse=warehouse.as_uri()
    )
    catalog.create_namespace("raw")
    from pyiceberg.partitioning import PartitionField, PartitionSpec
    from pyiceberg.transforms import IdentityTransform

    spec = PartitionSpec(PartitionField(2, 1000, IdentityTransform(), "kind"))
    table = catalog.create_table("raw.items", SCHEMA, partition_spec=spec)
    table.append(
        pa.Table.from_pylist(
            [{"id": i, "kind": "a" if i % 2 else None} for i in range(7)],
            schema=SCHEMA.as_arrow(),
        )
    )
    catalog.create_table("raw.empty", SCHEMA)
    for module in ("tables", "resource", "catalog"):
        monkeypatch.setattr(f"phlo_iceberg.{module}.get_catalog", lambda ref: catalog)
    yield catalog
    catalog.engine.dispose()


def test_export_then_import_into_a_new_table(catalog, tmp_path: Path) -> None:
    store = IcebergResource(ref="main")
    assert isinstance(store, TableTransferStore)
    assert store.list_table_names() == ["raw.empty", "raw.items"]
    assert store.count_rows(table_name="raw.items") == 7
    assert store.count_rows(table_name="raw.empty") == 0

    export = store.export_table(table_name="raw.items", directory=tmp_path / "out")
    assert export.rows == 7 and len(export.files) == 1
    assert export.partition_spec == (("kind", "identity"),)
    assert export.schema.field("id").nullable is False

    # A stray file beside the export is not imported.
    (tmp_path / "out" / "stray.parquet").write_bytes(export.files[0].read_bytes())
    copy = dataclasses.replace(export, table_name="raw.copy")
    assert store.import_table(export=copy) == {"rows_inserted": 7, "rows_deleted": 0}
    table = catalog.load_table("raw.copy")
    assert table.schema().find_field("id").required
    assert [str(field.transform) for field in table.spec().fields] == ["identity"]

    with pytest.raises(PhloConfigError, match="already has 7 rows"):
        store.import_table(export=copy)
    assert store.import_table(export=copy, replace=True) == {"rows_inserted": 7, "rows_deleted": 7}
    assert store.count_rows(table_name="raw.copy") == 7

    # Another engine may have typed a column differently since: replacing takes its columns too.
    wider = pa.schema([export.schema.field("id"), pa.field("kind", pa.int64())])
    path = tmp_path / "wider.parquet"
    pq.write_table(pa.Table.from_pylist([{"id": 1, "kind": 5}], schema=wider), path)
    retyped = dataclasses.replace(copy, schema=wider, files=(path,), rows=1)
    assert store.import_table(export=retyped, replace=True) == {
        "rows_inserted": 1,
        "rows_deleted": 7,
    }
    assert store.observe_table_schema(table_name="raw.copy").field("kind").type == pa.int64()


def test_empty_table_exports_one_empty_file(catalog, tmp_path: Path) -> None:
    store = IcebergResource(ref="main")
    export = store.export_table(table_name="raw.empty", directory=tmp_path / "out")
    assert export.rows == 0 and len(export.files) == 1

    copy = dataclasses.replace(export, table_name="raw.empty_copy")
    assert store.import_table(export=copy) == {"rows_inserted": 0, "rows_deleted": 0}
    assert store.count_rows(table_name="raw.empty_copy") == 0

    # Replacing a table that has rows with an empty export empties it.
    onto_items = dataclasses.replace(export, table_name="raw.items")
    assert store.import_table(export=onto_items, replace=True) == {
        "rows_inserted": 0,
        "rows_deleted": 7,
    }
    assert store.count_rows(table_name="raw.items") == 0


def test_replacing_keeps_the_old_rows_when_the_export_cannot_load(catalog, tmp_path: Path) -> None:
    store = IcebergResource(ref="main")
    changed = pa.schema([pa.field("id", pa.string())])
    path = tmp_path / "changed.parquet"
    pq.write_table(pa.Table.from_pylist([{"id": "x"}], schema=changed), path)
    export = TableExport(
        table_name="raw.items",
        schema=changed,
        files=(path,),
        rows=1,
        partition_spec=(("id", "bucket[16]"),),
    )
    with pytest.raises(ValueError, match="Unknown transform"):
        store.import_table(export=export, replace=True)
    broken = dataclasses.replace(export, partition_spec=(), files=(tmp_path / "missing",))
    with pytest.raises(Exception):  # noqa: B017  # reason: any failure to read must keep the rows
        store.import_table(export=broken, replace=True)
    assert store.count_rows(table_name="raw.items") == 7
    assert store.list_table_names() == ["raw.empty", "raw.items"]


@pytest.mark.parametrize(
    "columns",
    [
        [pa.field("id", pa.int64(), nullable=False)],
        [
            pa.field("id", pa.int64(), nullable=False),
            pa.field("kind", pa.string()),
            pa.field("added", pa.string()),
        ],
    ],
    ids=["a column less", "a column more"],
)
def test_replacing_takes_the_columns_of_the_export(catalog, tmp_path: Path, columns) -> None:
    store = IcebergResource(ref="main")
    schema = pa.schema(columns)
    path = tmp_path / "part.parquet"
    row = {"id": 1, "kind": "a", "added": "b"}
    pq.write_table(
        pa.Table.from_pylist([{name: row[name] for name in schema.names}], schema=schema), path
    )
    export = TableExport(
        table_name="raw.items", schema=schema, files=(path,), rows=1, partition_spec=()
    )
    assert store.import_table(export=export, replace=True) == {
        "rows_inserted": 1,
        "rows_deleted": 7,
    }
    assert store.observe_table_schema(table_name="raw.items").names == schema.names
    assert store.list_table_names() == ["raw.empty", "raw.items"]
