"""What a table is made of, as ``phlo tables inspect`` shows it."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pyarrow as pa
from pyiceberg.catalog.memory import InMemoryCatalog

from phlo_iceberg.resource import IcebergResource

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def test_a_table_is_described_with_the_columns_that_partition_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    catalog = InMemoryCatalog("test", warehouse=f"file://{tmp_path}")
    catalog.create_namespace("raw")
    schema = pa.schema([pa.field("id", pa.int64(), nullable=False), pa.field("day", pa.date32())])
    table = catalog.create_table("raw.days", schema=schema)
    with table.update_spec() as update:
        update.add_field("day", "month", "day_month")
    monkeypatch.setattr("phlo_iceberg.resource.get_catalog", lambda ref="main": catalog)

    details = IcebergResource().describe_table(table_name="raw.days")

    assert [(c.name, c.type, c.required) for c in details.columns] == [
        ("id", "long", True),
        ("day", "date", False),
    ]
    assert details.partitioning == (("day", "month"),)
    assert details.snapshot_id is None
    assert details.location == table.location()
