"""An Iceberg table comes back only with a catalogue that remembers it, and only whole."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pyarrow as pa
import pytest
from phlo.application import discovery
from phlo.capabilities import CatalogSpec, DroppedTable, register_capability
from phlo.capabilities.registry import get_capability_registry
from phlo.exceptions import PhloConfigError
from pyiceberg.catalog.memory import InMemoryCatalog

from phlo_iceberg import catalog as iceberg_catalog
from phlo_iceberg import tables
from phlo_iceberg.resource import IcebergResource

NAME = "raw.orders"


class Remembering:
    """A catalogue that knows which metadata file a dropped table had."""

    def __init__(self, catalog: InMemoryCatalog) -> None:
        self.catalog = catalog
        self.dropped: list[DroppedTable] = []

    def drop(self, name: str) -> DroppedTable:
        location = self.catalog.load_table(name).metadata_location
        self.catalog.drop_table(name)
        self.dropped.append(DroppedTable(name, "1", datetime.now(UTC), location=location))
        return self.dropped[-1]

    def dropped_tables(self, *, ref, since=None, table_name=None, ignored=None):
        assert ref == "main"
        return iter(self.dropped)

    def names_in_use(self, names, *, ref):
        return {name for name in names if self.catalog.table_exists(name)}

    def restore_dropped_table(self, dropped, *, ref, as_name, by=None):
        self.catalog.register_table(as_name, dropped.location)


@pytest.fixture
def lake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    catalog = InMemoryCatalog("test", warehouse=f"file://{tmp_path}")
    catalog.create_namespace("raw")
    rows = pa.table({"id": [1, 2, 3]})
    catalog.create_table(NAME, schema=rows.schema).append(rows)
    monkeypatch.setattr(iceberg_catalog, "get_catalog", lambda ref="main": catalog)
    get_capability_registry().clear("catalog")
    # Whatever catalogue is installed here stays out of it.
    monkeypatch.setattr(discovery, "discover_capabilities", lambda: None)
    remembering = Remembering(catalog)
    register_capability("catalog", CatalogSpec(name="memory", provider=remembering))
    yield remembering
    get_capability_registry().clear("catalog")


def test_a_dropped_table_comes_back_with_its_rows(lake: Remembering) -> None:
    lake.drop(NAME)
    store = IcebergResource()
    [dropped] = store.dropped_tables()
    assert store.names_in_use([NAME]) == set()
    assert store.restore_dropped_table(dropped=dropped) == NAME
    assert store.names_in_use([NAME, "raw.never"]) == {NAME}
    assert lake.catalog.load_table(NAME).scan().to_arrow()["id"].to_pylist() == [1, 2, 3]


@pytest.mark.parametrize("kind", ["*.parquet", "*.avro", "*.metadata.json"])
def test_a_table_that_lost_a_file_stays_dropped(lake: Remembering, kind: str) -> None:
    root = Path(urlsplit(lake.catalog.load_table(NAME).location()).path)
    dropped = lake.drop(NAME)
    for path in root.rglob(kind):
        path.unlink()
    with pytest.raises(LookupError, match="were deleted since it was dropped"):
        IcebergResource().restore_dropped_table(dropped=dropped)
    assert not lake.catalog.table_exists(NAME)


def test_a_protected_branch_takes_none_back(
    lake: Remembering, monkeypatch: pytest.MonkeyPatch
) -> None:
    dropped = lake.drop(NAME)

    def refuse(_ref: str) -> None:
        raise PermissionError("main is protected")

    monkeypatch.setattr(tables, "_require_direct_write", refuse)
    with pytest.raises(PermissionError):
        IcebergResource().restore_dropped_table(dropped=dropped)
    assert not lake.catalog.table_exists(NAME)


def test_a_catalogue_that_forgets_says_so(lake: Remembering) -> None:
    get_capability_registry().clear("catalog")
    register_capability("catalog", CatalogSpec(name="plain", provider=object()))
    with pytest.raises(PhloConfigError, match="catalogue plain does not remember"):
        IcebergResource().dropped_tables()
