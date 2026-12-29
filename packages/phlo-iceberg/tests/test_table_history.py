"""Snapshots and rollback of tables whose history the catalogue keeps."""

from __future__ import annotations

from pathlib import Path

import pyarrow as pa
import pytest
from phlo.capabilities import TableHistoryStore, TableVersion
from pyiceberg.catalog.memory import InMemoryCatalog
from pyiceberg.schema import Schema
from pyiceberg.types import LongType, NestedField

from phlo_iceberg import table_history, tables
from phlo_iceberg.resource import IcebergResource


class _VersionCatalog:
    def __init__(self, versions: list[TableVersion]) -> None:
        self.versions = versions
        self.restored: list[dict] = []

    def table_versions(self, table_name: str, *, ref: str):
        assert (table_name, ref) == ("raw.events", "dev")
        return iter(self.versions)

    def restore_table_version(self, table_name: str, **request) -> None:
        self.restored.append({"table_name": table_name, **request})


@pytest.fixture
def versioned(tmp_path, monkeypatch):
    """A table whose three commits only the catalogue lists, as with Nessie."""
    catalog = InMemoryCatalog("test", warehouse=f"file://{tmp_path}")
    catalog.create_namespace("raw")
    table = catalog.create_table(
        "raw.events", schema=Schema(NestedField(1, "id", LongType(), required=False))
    )
    versions = []
    for value in (1, 2, 3):
        table.append(pa.table({"id": pa.array([value], type=pa.int64())}))
        snapshot = table.current_snapshot().snapshot_id
        versions.insert(0, TableVersion(f"c{value}", None, snapshot, table.metadata_location))
    provider = _VersionCatalog(versions)
    monkeypatch.setattr(tables, "get_catalog", lambda ref: catalog)
    monkeypatch.setattr(table_history, "version_catalog", lambda _table: provider)
    return table, provider


def test_snapshots_come_from_the_catalogs_commits(versioned) -> None:
    table, provider = versioned
    newest, middle, oldest = provider.versions
    # The rollback to the oldest version is a commit, not another snapshot.
    provider.versions = [oldest, newest, middle, oldest]

    listed = tables.list_table_snapshots("raw.events", ref="dev")

    assert [s["snapshot_id"] for s in listed] == [v.snapshot_id for v in (oldest, newest, middle)]
    assert listed[0]["summary"]["total-records"] == "1"
    assert len(tables.list_table_snapshots("raw.events", limit=1, ref="dev")) == 1


def test_a_version_whose_metadata_was_deleted_is_left_out(versioned) -> None:
    _table, provider = versioned
    newest, middle, oldest = provider.versions
    Path(middle.metadata_location.removeprefix("file://")).unlink()

    listed = tables.list_table_snapshots("raw.events", ref="dev")

    assert [s["snapshot_id"] for s in listed] == [newest.snapshot_id, oldest.snapshot_id]


def test_rollback_to_a_snapshot_only_the_catalog_has_goes_through_it(versioned) -> None:
    table, provider = versioned

    result = tables.rollback_table_to_snapshot("raw.events", 77, "dev")

    assert result == {"rolled_back_to": 77}
    assert provider.restored == [
        {
            "table_name": "raw.events",
            "ref": "dev",
            "snapshot_id": 77,
            "expected_metadata_location": table.metadata_location,
        }
    ]


def test_iceberg_lists_table_history() -> None:
    assert isinstance(IcebergResource(), TableHistoryStore)
