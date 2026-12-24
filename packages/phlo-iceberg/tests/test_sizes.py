"""What tables take up is read from their newest version and one listing of the warehouse."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlsplit

import pyarrow as pa
import pytest
from phlo.capabilities import (
    InventoryObject,
    ObjectInventory,
    TableSizeStore,
    TableStoreSpec,
    register_capability,
)
from phlo.capabilities.registry import get_capability_registry
from phlo.exceptions import PhloConfigError
from phlo.storage.lake import tidy_report
from pyiceberg.catalog.sql import SqlCatalog

from phlo_iceberg import sizes
from phlo_iceberg.resource import IcebergResource

ROWS = pa.table({"id": list(range(1000))})


def _listing(self: Any, *, location: str, retention_cutoff: datetime, **_: Any) -> ObjectInventory:
    root = Path(urlsplit(location).path)
    objects = tuple(
        InventoryObject(
            identity=path.as_uri(),
            size_bytes=path.stat().st_size,
            modified_at=datetime.fromtimestamp(path.stat().st_mtime, UTC),
            checksum_or_version=None,
        )
        for path in sorted(root.rglob("*"))
        if path.is_file()
    )
    return ObjectInventory(
        prefix=location,
        retention_cutoff=retention_cutoff,
        objects=objects,
        page_count=1,
        continuation_exhausted=True,
        complete=True,
        digest="",
    )


@pytest.fixture
def warehouse(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    root = tmp_path / "warehouse"
    root.mkdir()
    catalog = SqlCatalog("sizes", uri=f"sqlite:///{tmp_path / 'c.db'}", warehouse=root.as_uri())
    for module in ("tables", "resource", "catalog", "sizes", "retention"):
        monkeypatch.setattr(
            f"phlo_iceberg.{module}.get_catalog", lambda ref="main": catalog, raising=False
        )
    monkeypatch.setattr(
        sizes, "get_settings", lambda: SimpleNamespace(warehouse_path=root.as_uri())
    )
    monkeypatch.setattr(IcebergResource, "inventory_owned_prefix", _listing)
    catalog.create_namespace("raw")
    yield SimpleNamespace(catalog=catalog, root=root)
    catalog.engine.dispose()


def test_current_data_old_versions_and_loose_files_are_told_apart(warehouse: Any) -> None:
    orders = warehouse.catalog.create_table("raw.orders", schema=ROWS.schema)
    orders.append(ROWS)
    orders.append(ROWS)
    stock = warehouse.catalog.create_table("raw.stock", schema=ROWS.schema)
    stock.append(ROWS)
    stock.overwrite(ROWS)
    (warehouse.root / "raw" / "gone").mkdir()
    (warehouse.root / "raw" / "gone" / "left.parquet").write_bytes(b"x" * 77)

    store = IcebergResource()
    assert isinstance(store, TableSizeStore)
    size = store.lake_size(older_than_hours=0)
    first, second = size.tables
    assert (first.table, first.files, first.old_bytes) == ("raw.orders", 2, 0)
    assert (second.files, second.old_files) == (1, 1)
    assert second.old_bytes == second.freeable_bytes and second.old_bytes
    assert first.notes_bytes and second.notes_bytes
    assert (size.loose_bytes, size.loose_files, size.one_history) == (77, 1, False)
    # Files of today are not older than a day.
    [fresh] = store.lake_size(older_than_hours=24, table_names=["raw.stock"]).tables
    assert (fresh.old_bytes, fresh.freeable_bytes) == (second.old_bytes, 0)


def test_a_listing_that_was_cut_off_is_a_problem_and_not_a_zero(
    warehouse: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    warehouse.catalog.create_table("raw.orders", schema=ROWS.schema).append(ROWS)
    monkeypatch.setattr(
        IcebergResource,
        "inventory_owned_prefix",
        lambda self, **_: SimpleNamespace(complete=False, failure="timed out", objects=()),
    )
    size = IcebergResource().lake_size(older_than_hours=24)
    [orders] = size.tables
    assert orders.bytes and orders.old_bytes is None
    assert size.loose_bytes is None
    assert "timed out" in size.problems[0]


def test_a_table_that_is_gone_is_left_out(warehouse: Any) -> None:
    assert IcebergResource().lake_size(older_than_hours=1, table_names=["raw.gone"]).tables == ()


def test_joining_needs_something_that_runs_maintenance(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sizes, "resolve_capability", lambda _family: None)
    with pytest.raises(PhloConfigError, match="can join small files"):
        sizes.join_small_files(SimpleNamespace(), table_name="raw.orders", ref="main")


def test_a_refused_join_is_an_error_with_its_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = SimpleNamespace(for_ref=lambda ref: f"engine on {ref}")
    monkeypatch.setattr(
        sizes, "resolve_capability", lambda _family: SimpleNamespace(provider=provider)
    )
    asked: dict[str, Any] = {}

    def compact(**details: Any) -> dict[str, Any]:
        asked.update(details)
        return {"status": "blocked", "failure": {"message": "it changed"}}

    with pytest.raises(RuntimeError, match="it changed"):
        sizes.join_small_files(SimpleNamespace(compact=compact), table_name="raw.a", ref="main")
    assert asked["executor"] == "engine on main"


def test_tidying_finds_a_table_named_without_its_schema(warehouse: Any) -> None:
    orders = warehouse.catalog.create_table("raw.orders", schema=ROWS.schema)
    orders.append(ROWS)
    registry = get_capability_registry()
    registry.clear("table_store")
    register_capability("table_store", TableStoreSpec(name="shelf", provider=IcebergResource()))
    try:
        [found] = tidy_report(["orders"], keep_days=7, check=True)["tables"]
    finally:
        registry.clear("table_store")
    assert (found["table"], found["status"]) == ("raw.orders", "planned")
