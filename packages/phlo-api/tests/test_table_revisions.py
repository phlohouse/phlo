"""The API reads table revisions through whichever table store is installed."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from phlo.capabilities import TableRevisionStore
from phlo.capabilities.registry import get_capability_registry
from phlo.capabilities.specs import TableStoreSpec

from phlo_api import table_revisions
from phlo_api.errors import BackendUnavailableError


class _Store:
    def __init__(self) -> None:
        self.refs: list[str | None] = []

    def get_catalog(self, override_ref: str | None = None):
        self.refs.append(override_ref)
        return SimpleNamespace(load_table=lambda identifier: ("table", identifier))

    def rollback_table(self, *, table_name, snapshot_id, ref, expected_metadata_location=None):
        return {"rolled_back_to": snapshot_id}


@pytest.fixture
def table_stores():
    registry = get_capability_registry()
    saved = registry.list("table_store")
    registry.clear("table_store")

    def install(*specs: TableStoreSpec) -> None:
        for spec in specs:
            registry.register("table_store", spec)

    try:
        yield install
    finally:
        registry.clear("table_store")
        for spec in saved:
            registry.register("table_store", spec)


def test_any_store_with_the_contract_serves_table_reads(table_stores) -> None:
    store = _Store()
    table_stores(TableStoreSpec(name="lake", provider=store))

    assert isinstance(store, TableRevisionStore)
    assert table_revisions.load_table("raw.events", "dev") == ("table", "raw.events")
    assert store.refs == ["dev"]


def test_a_store_without_revisions_fails_closed(table_stores) -> None:
    table_stores(TableStoreSpec(name="flat", provider=SimpleNamespace()))

    with pytest.raises(BackendUnavailableError, match="'flat' table store does not expose"):
        table_revisions.load_table("raw.events", "main")


def test_no_store_fails_closed(table_stores, monkeypatch) -> None:
    monkeypatch.setattr(table_revisions, "discover_capabilities", lambda: None)
    with pytest.raises(BackendUnavailableError, match="No table store is installed"):
        table_revisions.table_revision_store()


def test_iceberg_store_implements_the_contract() -> None:
    from phlo_iceberg.resource import IcebergResource

    assert isinstance(IcebergResource(), TableRevisionStore)


def test_snapshots_come_from_the_store_when_it_keeps_them_elsewhere(table_stores) -> None:
    table = SimpleNamespace(snapshots=lambda: [SimpleNamespace(timestamp_ms=t) for t in (1, 3, 2)])
    table_stores(TableStoreSpec(name="lake", provider=_Store()))
    own = table_revisions.list_snapshots(table, "raw.events", "dev", 2)
    assert [snapshot.timestamp_ms for snapshot in own] == [3, 2]

    class HistoryStore(_Store):
        def table_snapshots(self, *, table_name, ref, limit):
            return [table_name, ref, limit]

    get_capability_registry().clear("table_store")
    table_stores(TableStoreSpec(name="lake", provider=HistoryStore()))
    assert table_revisions.list_snapshots(table, "raw.events", "dev", 2) == ["raw.events", "dev", 2]
