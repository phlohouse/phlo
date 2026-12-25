"""Listing dropped tables and bringing one back, whatever the table store is."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from phlo.capabilities.interfaces import DroppedTable
from phlo.exceptions import PhloConfigError
from phlo.storage import dropped
from phlo.storage.dropped import dropped_report, undrop

NOW = datetime.now(UTC)


class Shelf:
    """A store with a table that a person dropped and one that a build did."""

    def __init__(self) -> None:
        self.found = [
            DroppedTable("raw.orders", "2", NOW - timedelta(hours=1), "ada"),
            DroppedTable("gold.sales__tmp", "1", NOW - timedelta(days=2)),
        ]
        self.restored: list[dict[str, Any]] = []

    def dropped_tables(self, *, since=None, table_name=None, ignored=None, override_ref=None):
        for one in self.found:
            if (
                table_name in (None, one.table)
                and (since is None or one.dropped_at >= since)
                and not (ignored and ignored(one.table))
            ):
                yield one

    def restore_dropped_table(self, *, dropped, as_name=None, by=None, override_ref=None):
        self.restored.append({"id": dropped.drop_id, "as": as_name, "by": by, "ref": override_ref})
        return as_name or dropped.table

    def list_table_names(self, *, override_ref=None):
        return ["raw.Orders"]

    def export_table(self, **_: Any) -> None: ...

    def import_table(self, **_: Any) -> None: ...

    def count_rows(self, **_: Any) -> None: ...


class Builder:
    def is_working_table(self, table: str) -> bool:
        return table.endswith("__tmp")


class Broken:
    def __init__(self) -> None:
        raise RuntimeError("not installed right")


@pytest.fixture
def shelf(monkeypatch: pytest.MonkeyPatch) -> Shelf:
    store = Shelf()
    _use(monkeypatch, store)
    monkeypatch.setattr(
        dropped,
        "entry_points",
        lambda group: [SimpleNamespace(name=t.__name__, load=lambda t=t: t) for t in PROVIDERS],
    )
    return store


PROVIDERS = (Broken, Builder)


def _use(monkeypatch: pytest.MonkeyPatch, store: object | None) -> None:
    found = store and SimpleNamespace(name="shelf", provider=store)
    monkeypatch.setattr(dropped, "resolve_capability", lambda _family: found)


def test_the_list_leaves_out_what_a_build_dropped(shelf: Shelf) -> None:
    [row] = dropped_report(30)
    assert (row["table"], row["dropped_by"], row["name_taken"]) == ("raw.orders", "ada", True)
    assert dropped_report(30, shown=lambda name: name != "raw.orders") == []


def test_the_list_stops_at_the_days_asked_for(shelf: Shelf) -> None:
    shelf.found = [DroppedTable("raw.old", "1", NOW - timedelta(days=9))]
    assert dropped_report(5) == []
    assert [row["name_taken"] for row in dropped_report(10)] == [False]


def test_undrop_takes_the_latest_drop_and_says_who_asked(shelf: Shelf) -> None:
    assert undrop("raw.orders", as_name="raw.old", by="ada", ref="dev") == "raw.old"
    assert shelf.restored == [{"id": "2", "as": "raw.old", "by": "ada", "ref": "dev"}]


@pytest.mark.parametrize(
    ("table", "more", "why"),
    [
        ("raw.never", {}, "no dropped table called raw.never"),
        ("raw.orders", {"drop_id": "1"}, "dropped again, meanwhile"),
        ("orders", {}, "with its schema"),
        ("raw.orders", {"as_name": "old"}, "Name old with its schema"),
    ],
)
def test_undrop_refuses_before_the_store_changes_anything(
    shelf: Shelf, table: str, more: dict[str, str], why: str
) -> None:
    with pytest.raises(LookupError, match=why):
        undrop(table, **more)
    assert shelf.restored == []


def test_a_store_that_forgets_dropped_tables_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    _use(monkeypatch, object())
    with pytest.raises(PhloConfigError, match="shelf cannot bring back"):
        dropped_report()
    _use(monkeypatch, None)
    with pytest.raises(PhloConfigError, match="no table store"):
        undrop("raw.orders")
