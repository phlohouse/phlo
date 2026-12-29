"""``phlo tables`` answers for whatever table store and catalogue the project uses."""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from click.testing import CliRunner

from phlo.capabilities.interfaces import (
    TableColumn,
    TableDetails,
    TableStoreSupport,
    TableVersion,
)
from phlo.capabilities.specs import CapabilitySupport
from phlo.cli.commands import tables as tables_cli

NOON = datetime(2025, 12, 1, 12, tzinfo=UTC)


class Store:
    """A store of two tables that keeps versions as Delta does."""

    support = TableStoreSupport(supports_snapshots=True)

    def __init__(self) -> None:
        self.refs: list[str | None] = []

    def list_table_names(self, *, override_ref: str | None = None) -> list[str]:
        self.refs.append(override_ref)
        return ["raw.orders", "gold.sales"]

    def describe_table(self, *, table_name: str, override_ref: str | None = None) -> TableDetails:
        return TableDetails(
            columns=(TableColumn("id", "BIGINT", True),), partitioning=(("day", "month"),)
        )

    def list_snapshots(self, *, table_name: str, limit: int = 10) -> list[dict[str, Any]]:
        return [{"version": 3, "timestamp": 0, "operation": "WRITE"}][:limit]


class BranchedStore(Store):
    """A store whose catalogue has branches, as Iceberg with Nessie has."""

    def table_snapshots(self, *, table_name: str, ref: str, limit: int) -> list[Any]:
        summary = SimpleNamespace(
            operation=SimpleNamespace(value="append"),
            additional_properties={
                "total-data-files": "1",
                "added-data-files": "1",
                "total-records": "4",
            },
        )
        return [SimpleNamespace(snapshot_id=7, timestamp_ms=0, summary=summary)]


class Catalog:
    """A catalogue that keeps the versions of its tables itself."""

    def table_versions(self, table_name: str, *, ref: str) -> Any:
        yield TableVersion("bbb", NOON, 7, "s3://lake/new.json")
        yield TableVersion("aaa", NOON, 6, "s3://lake/deleted.json")
        yield TableVersion("999", NOON, 5, "s3://lake/over-the-limit.json")

    def restore_table_version(self, *_args: Any, **_kwargs: Any) -> None: ...


def _project(monkeypatch: pytest.MonkeyPatch, store: Any, catalog: Any, *, refs: bool) -> None:
    support = CapabilitySupport(supports_refs=refs)
    found = {
        "table_store": SimpleNamespace(name="store", provider=store, support=support),
        "catalog": SimpleNamespace(name="catalog", provider=catalog, support=support),
    }
    monkeypatch.setattr("phlo.application.discovery.discover_capabilities", lambda: None)
    monkeypatch.setattr(tables_cli, "resolve_capability", found.get)


def _run(*arguments: str) -> Any:
    return CliRunner().invoke(tables_cli.tables_group, list(arguments))


def test_a_store_without_branches_lists_describes_and_dates_its_tables(monkeypatch) -> None:
    _project(monkeypatch, Store(), None, refs=False)

    assert [row["full_name"] for row in json.loads(_run("list", "--json").stdout)["data"]] == [
        "gold.sales",
        "raw.orders",
    ]
    assert "gold" not in _run("list", "--namespace", "raw").output
    details = json.loads(_run("inspect", "raw.orders", "--json").stdout)["data"]
    assert details["columns"] == [{"name": "id", "type": "BIGINT", "required": True}]
    assert details["partitioning"] == [{"column": "day", "transform": "month"}]
    [version] = json.loads(_run("history", "raw.orders", "--json").stdout)["data"]
    assert (version["id"], version["operation"], version["rows"]) == (3, "WRITE", None)
    # What this store does not record has no column.
    shown = _run("history", "raw.orders").output
    assert "Version" in shown
    assert "Rows" not in shown


def test_each_commit_is_a_version_also_after_its_details_were_deleted(monkeypatch) -> None:
    _project(monkeypatch, BranchedStore(), Catalog(), refs=True)

    result = _run("history", "raw.orders", "--limit", "2", "--json")

    newest, expired = json.loads(result.stdout)["data"]
    assert (newest["commit"], newest["operation"], newest["rows"]) == ("bbb", "append", "4")
    assert newest["removed_files"] == "0"
    assert (expired["commit"], expired["operation"]) == ("aaa", "expired")
    assert expired["timestamp"] == int(NOON.timestamp() * 1000)


def test_a_branch_is_read_or_refused(monkeypatch) -> None:
    store = Store()
    _project(monkeypatch, store, Catalog(), refs=True)
    assert "(ref: dev)" in _run("list", "--ref", "dev").output
    assert store.refs == ["dev"]

    _project(monkeypatch, store, None, refs=False)
    refused = _run("list", "--ref", "dev")
    assert refused.exit_code == 1
    assert "have no branches" in refused.output


def test_a_store_that_keeps_no_versions_says_so(monkeypatch) -> None:
    store = Store()
    store.support = TableStoreSupport()
    _project(monkeypatch, store, None, refs=False)

    result = _run("history", "raw.orders")

    assert result.exit_code == 1
    assert "keeps no older versions" in result.output


@pytest.mark.parametrize("command", ["inspect", "history"])
def test_a_table_that_is_not_there(monkeypatch, command) -> None:
    _project(monkeypatch, Store(), None, refs=False)

    result = _run(command, "raw.nope")

    assert result.exit_code == 1
    assert "table not found" in result.output


@pytest.mark.parametrize(("backend", "hint"), [("none", False), ("docker", True)])
def test_a_store_that_does_not_answer_gives_the_reason(
    monkeypatch, tmp_path, backend, hint
) -> None:
    """Only a project that has services is sent to look at them."""
    (tmp_path / "phlo.yaml").write_text(
        f"name: shop\ninfrastructure:\n  container_backend: {backend}\n", encoding="utf-8"
    )
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    store = Store()

    def fail(**_kwargs: Any) -> list[str]:
        raise ConnectionError("no route to the lakehouse")

    monkeypatch.setattr(store, "list_table_names", fail)
    _project(monkeypatch, store, None, refs=False)

    result = _run("list")

    assert result.exit_code == 1
    assert "no route to the lakehouse" in result.output
    assert ("phlo services status" in result.output) is hint


class DetailedStore(BranchedStore):
    """A store that says everything there is to say about a table."""

    def describe_table(self, *, table_name: str, override_ref: str | None = None) -> TableDetails:
        return TableDetails(
            columns=(TableColumn("id", "BIGINT", True), TableColumn("at", "DATE", False)),
            partitioning=(("day", "month"),),
            properties={"b": "2", "a": "1"},
            location="s3://lake/raw/orders",
            snapshot_id=7,
            format_version=2,
        )


def shown(*arguments: str) -> str:
    """What a person sees, without the blanks that a table's title ends in."""
    return "\n".join(line.rstrip() for line in _run(*arguments).output.splitlines())


def test_a_table_is_printed_whole(monkeypatch) -> None:
    monkeypatch.setenv("COLUMNS", "80")
    _project(monkeypatch, DetailedStore(), None, refs=False)
    assert (
        shown("inspect", "raw.orders")
        == """\

Table: raw.orders
Location: s3://lake/raw/orders
Current Snapshot ID: 7
Format Version: 2

Schema:
┏━━━━━━━━━━━━━┳━━━━━━━━┳━━━━━━━━━━┓
┃ Column Name ┃ Type   ┃ Required ┃
┡━━━━━━━━━━━━━╇━━━━━━━━╇━━━━━━━━━━┩
│ id          │ BIGINT │ ✓        │
│ at          │ DATE   │          │
└─────────────┴────────┴──────────┘

Partitioning:
┏━━━━━━━━┳━━━━━━━━━━━┓
┃ Column ┃ Transform ┃
┡━━━━━━━━╇━━━━━━━━━━━┩
│ day    │ month     │
└────────┴───────────┘

Properties:
┏━━━━━┳━━━━━━━┓
┃ Key ┃ Value ┃
┡━━━━━╇━━━━━━━┩
│ a   │ 1     │
│ b   │ 2     │
└─────┴───────┘"""
    )


def test_the_history_is_printed_whole(monkeypatch) -> None:
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    monkeypatch.setenv("COLUMNS", "80")
    _project(monkeypatch, DetailedStore(), Catalog(), refs=True)
    assert (
        shown("history", "raw.orders", "--limit", "2")
        == """\
                        History: raw.orders (ref: main)
┏━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━┳━━━━━━━━━━━━━┳━━━━━━━━━━━━━━┳━━━━━━┓
┃        ┃                     ┃           ┃             ┃ Removed      ┃      ┃
┃ Commit ┃ Written             ┃ Operation ┃ Added Files ┃ Files        ┃ Rows ┃
┡━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━╇━━━━━━━━━━━━━╇━━━━━━━━━━━━━━╇━━━━━━┩
│ bbb    │ 2025-12-01 12:00:00 │ append    │ 1           │ 0            │ 4    │
│ aaa    │ 2025-12-01 12:00:00 │ expired   │             │              │      │
└────────┴─────────────────────┴───────────┴─────────────┴──────────────┴──────┘"""
    )
    assert (
        shown("list", "--namespace", "gold")
        == """\
          Tables (ref: main)
┏━━━━━━━━━━━┳━━━━━━━━━━━━┳━━━━━━━━━━━━┓
┃ Namespace ┃ Table Name ┃ Full Name  ┃
┡━━━━━━━━━━━╇━━━━━━━━━━━━╇━━━━━━━━━━━━┩
│ gold      │ sales      │ gold.sales │
└───────────┴────────────┴────────────┘

Total: 1 table"""
    )
    monkeypatch.undo()
    time.tzset()


def test_a_table_without_versions_says_so(monkeypatch) -> None:
    store = Store()
    monkeypatch.setattr(store, "list_snapshots", lambda **_: [])
    _project(monkeypatch, store, None, refs=False)
    assert _run("history", "raw.orders").output == "raw.orders has no versions yet\n"


def test_a_store_that_counts_no_files_says_nothing_of_them(monkeypatch) -> None:
    row = tables_cli._row(1, 2, "append", {"total-records": "4"})
    assert (row["added_files"], row["removed_files"], row["rows"]) == (None, None, "4")
