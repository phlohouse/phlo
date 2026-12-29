"""Private copies are found by what a store declares, and refs say what they are for."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from phlo.capabilities import CapabilitySupport, CatalogSpec, TableStoreSpec, register_capability
from phlo.capabilities.lake_copies import (
    LAKE_COPY_DAYS,
    BranchLakeCopies,
    drop_expired_lake_copies,
    resolve_lake_copies,
)
from phlo.capabilities.refs import (
    is_owned_ref,
    is_try_ref,
    is_wap_ref,
    new_try_ref,
    try_ref_created_at,
)
from phlo.capabilities.registry import get_capability_registry
from phlo.exceptions import PhloConfigError

NOW = datetime(2026, 12, 22, 12, 0, 5, tzinfo=UTC)


class Branches:
    """A versioned catalogue in memory."""

    def __init__(self) -> None:
        self.heads: dict[str, str] = {"main": "h1"}

    def get_branch_hash(self, branch_name: str) -> str | None:
        return self.heads.get(branch_name)

    def create_branch(self, name: str, source_ref: str = "main", *, from_hash: str | None = None):
        self.heads[name] = str(from_hash)
        return SimpleNamespace(name=name)

    def delete_branch(self, branch_name: str) -> bool:
        return self.heads.pop(branch_name, None) is not None

    def list_branches(self) -> list[Any]:
        return [SimpleNamespace(name=name) for name in self.heads]

    def merge_branch(self, *args: Any, **kwargs: Any) -> None:
        raise AssertionError("a try is never merged")


@pytest.fixture(autouse=True)
def _registry() -> Any:
    registry = get_capability_registry()
    for kind in ("table_store", "catalog"):
        registry.clear(kind)
    yield
    for kind in ("table_store", "catalog"):
        registry.clear(kind)


def test_a_try_ref_says_what_it_is_and_when_it_was_made() -> None:
    ref = new_try_ref("Orders Clean!-1", NOW)
    assert ref == "try-orders_clean_-1-20261222120005"
    assert try_ref_created_at(ref) == NOW
    assert (is_try_ref(ref), is_wap_ref(ref), is_owned_ref(ref)) == (True, False, True)
    assert is_owned_ref("pipeline-run-1") and not is_try_ref("pipeline-run-1")
    assert not any(is_owned_ref(name) for name in ("main", "dev", "", None))
    assert try_ref_created_at("try-by-hand") is None


def test_a_long_name_keeps_the_refs_of_a_try_apart_and_short_enough() -> None:
    name = "m" * 90
    refs = {new_try_ref(f"{name}-{tail}", NOW) for tail in ("1", "1-base", "2", "2-base")}
    assert len(refs) == 4
    assert all(len(ref) <= 63 and try_ref_created_at(ref) == NOW for ref in refs)


def test_a_store_on_a_catalog_with_branches_is_copied_by_branching() -> None:
    catalog = Branches()
    refs = CapabilitySupport(supports_refs=True)
    store: Any = SimpleNamespace()
    provider: Any = catalog
    register_capability("table_store", TableStoreSpec("files", store, support=refs))
    register_capability("catalog", CatalogSpec("branches", provider, support=refs))

    copies = resolve_lake_copies()
    assert isinstance(copies, BranchLakeCopies)
    ref = new_try_ref("orders-1", NOW)
    copies.create_lake_copy(ref, source="main")
    catalog.heads["main"] = "h2"
    assert catalog.heads[ref] == "h1"
    assert copies.list_lake_copies() == [ref]
    copies.drop_lake_copy(ref)
    copies.drop_lake_copy(ref)
    assert set(catalog.heads) == {"main"}


def test_only_copies_phlo_made_can_be_dropped() -> None:
    provider: Any = Branches()
    with pytest.raises(ValueError, match="not a copy phlo made"):
        BranchLakeCopies(provider).drop_lake_copy("main")


def test_no_way_to_copy_is_refused_not_replaced_by_the_live_tables() -> None:
    with pytest.raises(PhloConfigError, match="No table store is selected"):
        resolve_lake_copies()
    store: Any = SimpleNamespace()
    register_capability("table_store", TableStoreSpec("plain", store))
    with pytest.raises(PhloConfigError, match="'plain' table store cannot make a private copy"):
        resolve_lake_copies()


def test_only_copies_past_their_keep_time_expire() -> None:
    now = datetime.now(UTC)
    provider: Any = Branches()
    copies = BranchLakeCopies(provider)
    old = new_try_ref("old-1", now - timedelta(days=LAKE_COPY_DAYS, seconds=1))
    new = new_try_ref("new-1", now)
    for ref in (old, new, "try-by-hand"):
        copies.create_lake_copy(ref, source="main")
    assert drop_expired_lake_copies(copies) == [old]
    assert copies.list_lake_copies() == sorted([new, "try-by-hand"])
