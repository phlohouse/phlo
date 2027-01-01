"""Snapshots and rollback of tables whose history the catalogue keeps."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import pyarrow as pa
import pytest
from phlo.capabilities import TableHistoryStore, TableVersion
from phlo.exceptions import PhloConfigError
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


@pytest.fixture
def current_only(versioned, monkeypatch):
    """The table's own metadata has its newest snapshot only, as with Nessie."""
    table, provider = versioned
    newest = table.metadata.model_copy(update={"snapshots": [table.current_snapshot()]})
    monkeypatch.setattr(table, "metadata", newest)
    monkeypatch.setattr(
        tables, "get_catalog", lambda ref: SimpleNamespace(load_table=lambda name: table)
    )
    return table, provider


def test_rollback_to_a_snapshot_only_the_catalog_has_goes_through_it(current_only) -> None:
    table, provider = current_only
    oldest = provider.versions[-1].snapshot_id

    result = tables.rollback_table_to_snapshot("raw.events", oldest, "dev")

    assert result == {"rolled_back_to": oldest}
    assert provider.restored == [
        {
            "table_name": "raw.events",
            "ref": "dev",
            "snapshot_id": oldest,
            "expected_metadata_location": table.metadata_location,
        }
    ]


@pytest.mark.parametrize("kind", ["*.parquet", "snap-*.avro", "*.metadata.json"])
def test_a_version_that_lost_a_file_is_not_restored(current_only, kind: str) -> None:
    """The catalogue still lists it, and the table would no longer be readable."""
    table, provider = current_only
    for path in Path(urlsplit(table.location()).path).rglob(kind):
        path.unlink()

    with pytest.raises(PhloConfigError, match="were deleted since"):
        tables.rollback_table_to_snapshot("raw.events", provider.versions[-1].snapshot_id, "dev")

    assert provider.restored == []


def test_a_version_the_catalog_never_had_is_refused(current_only) -> None:
    _table, provider = current_only
    with pytest.raises(ValueError, match="never had snapshot 77"):
        tables.rollback_table_to_snapshot("raw.events", 77, "dev")
    assert provider.restored == []


def test_iceberg_lists_table_history() -> None:
    assert isinstance(IcebergResource(), TableHistoryStore)
