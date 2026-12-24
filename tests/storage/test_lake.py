"""Tables are measured and tidied by capability, and one that fails does not stop the rest."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from phlo.capabilities import LakeSize, TableSize, TableStoreSpec, register_capability
from phlo.capabilities.registry import get_capability_registry
from phlo.exceptions import PhloConfigError
from phlo.storage.lake import lake_report, tidy_report

MB = 1_000_000


class Store:
    """Measures and joins tables, and forgets old versions when it can."""

    def __init__(self, *tables: TableSize, broken: str = "") -> None:
        self.tables = {table.table: table for table in tables}
        self.broken = broken
        self.joined: list[str] = []
        self.expired: list[tuple[str, int, bool]] = []

    def list_table_names(self) -> list[str]:
        return list(self.tables)

    def lake_size(self, *, older_than_hours: int, table_names: Any = None) -> LakeSize:
        wanted = [
            table
            for name, table in self.tables.items()
            if table_names is None or name in table_names
        ]
        return LakeSize(tables=tuple(wanted), loose_bytes=5, loose_files=1)

    def join_small_files(self, *, table_name: str) -> None:
        if table_name == self.broken:
            raise RuntimeError("the table changed meanwhile")
        self.joined.append(table_name)
        self.tables[table_name] = replace(self.tables[table_name], files=1)


class ForgettingStore(Store):
    """Also deletes old versions."""

    def count_rows_older_than(self, **_: Any) -> int:
        return 0

    def delete_rows_older_than(self, **_: Any) -> dict[str, int]:
        return {"rows_deleted": 0}

    def expire_history(
        self, *, table_name: str, older_than_hours: int, dry_run: bool = True, **_: Any
    ) -> dict[str, Any]:
        self.expired.append((table_name, older_than_hours, dry_run))
        if not dry_run:
            self.tables[table_name] = replace(self.tables[table_name], old_bytes=0)
        return {"status": "planned" if dry_run else "succeeded", "snapshots_expired": 2}


@pytest.fixture(autouse=True)
def _clean_registry() -> Any:
    registry = get_capability_registry()
    registry.clear("table_store")
    yield
    registry.clear("table_store")


def _use(store: Any) -> None:
    register_capability("table_store", TableStoreSpec(name="shelf", provider=store))


ORDERS = TableSize("raw.orders", 40 * MB, 40, old_bytes=10 * MB, old_files=3, freeable_bytes=MB)
SALES = TableSize("gold.sales", 45 * MB, 1, old_bytes=0, old_files=0, freeable_bytes=0)


def test_the_largest_table_comes_first_with_its_old_versions_counted() -> None:
    _use(Store(SALES, ORDERS))
    report = lake_report()
    assert [row["table"] for row in report["tables"]] == ["raw.orders", "gold.sales"]
    assert [row["small_files"] for row in report["tables"]] == [True, False]
    assert (report["loose_bytes"], report["keep_days"]) == (5, 7)


def test_a_store_that_cannot_measure_is_named() -> None:
    _use(object())
    with pytest.raises(PhloConfigError, match="shelf cannot say how much space"):
        lake_report()


def test_tidying_joins_files_and_deletes_versions_past_the_days() -> None:
    store = ForgettingStore(ORDERS, SALES)
    _use(store)
    [done] = tidy_report(["raw.orders"], keep_days=30, check=False)["tables"]
    assert (done["status"], done["files_before"], done["files_after"]) == ("tidied", 40, 1)
    assert (done["bytes_before"], done["bytes_after"]) == (50 * MB, 40 * MB)
    assert store.expired == [("raw.orders", 720, False)]


def test_a_check_changes_nothing_and_says_what_goes() -> None:
    store = ForgettingStore(ORDERS)
    _use(store)
    [found] = tidy_report(["raw.orders"], keep_days=7, check=True)["tables"]
    assert (found["status"], found["old_bytes_removed"]) == ("planned", MB)
    assert store.joined == []
    assert store.expired == [("raw.orders", 168, True)]


def test_a_store_without_old_versions_still_joins_files() -> None:
    store = Store(ORDERS)
    _use(store)
    [done] = tidy_report(["raw.orders"], keep_days=7, check=False)["tables"]
    assert (done["status"], store.joined) == ("tidied", ["raw.orders"])


def test_a_table_that_fails_says_why_and_the_next_is_still_tidied() -> None:
    stock = replace(ORDERS, table="raw.stock")
    store = ForgettingStore(ORDERS, stock, broken="raw.orders")
    _use(store)
    first, second = tidy_report(["raw.orders", "raw.stock"], keep_days=7, check=False)["tables"]
    assert (first["status"], first["notes"]) == ("failed", ("the table changed meanwhile",))
    assert second["status"] == "tidied"


def test_a_table_that_is_not_there_is_refused_before_anything_changes() -> None:
    store = ForgettingStore(ORDERS)
    _use(store)
    with pytest.raises(LookupError, match="raw.gone"):
        tidy_report(["raw.orders", "raw.gone"], keep_days=7, check=False)
    assert store.joined == []


def test_a_table_may_be_named_without_its_schema() -> None:
    store = ForgettingStore(ORDERS)
    _use(store)
    [done] = tidy_report(["orders"], keep_days=7, check=False)["tables"]
    assert (done["table"], store.joined) == ("raw.orders", ["raw.orders"])
    with pytest.raises(LookupError, match="ders"):
        tidy_report(["ders"], keep_days=7, check=True)


def test_a_name_with_its_catalogue_and_one_without_its_schema_are_one_table() -> None:
    store = ForgettingStore(ORDERS)
    _use(store)
    report = tidy_report(["lake.raw.orders", "orders"], keep_days=7, check=False)
    assert ([row["table"] for row in report["tables"]], store.joined) == (
        ["raw.orders"],
        ["raw.orders"],
    )


def test_a_name_that_two_tables_have_is_refused_before_anything_changes() -> None:
    store = ForgettingStore(ORDERS, replace(ORDERS, table="silver.orders"))
    _use(store)
    with pytest.raises(LookupError, match="raw.orders or silver.orders"):
        tidy_report(["orders"], keep_days=7, check=False)
    assert store.joined == []
