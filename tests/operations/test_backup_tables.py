"""The project's side of bringing back one table: what it may replace, and how it goes in."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest

from phlo.exceptions import PhloConfigError
from phlo.operations import backup_tables
from phlo.plugins.stack_hosts import is_stack_host, outside_address
from tests.operations.test_stack_copy import MemoryStore

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> MemoryStore:
    found = MemoryStore("raw.a", "raw.b")
    monkeypatch.setattr(backup_tables, "_store", lambda: ("memory", found))
    settings = SimpleNamespace(protect_main=False)
    monkeypatch.setattr(backup_tables, "get_operational_settings", lambda: settings)
    return found


def test_a_table_replaces_the_one_there_or_gets_another_name(
    store: MemoryStore, tmp_path: Path
) -> None:
    assert backup_tables.export_tables(["raw.a"], tmp_path)["missing"] == []
    store.tables["raw.a"] = store.tables["raw.a"].slice(0, 0)

    [back] = backup_tables.import_tables(tmp_path)["tables"]
    [beside] = backup_tables.import_tables(tmp_path, "raw.then")["tables"]

    assert (back["state"], back["target_rows"]) == ("copied", 2)
    assert (beside["table_name"], beside["state"]) == ("raw.then", "copied")
    assert [replaced for _schema, replaced in store.imported.values()] == [True, False]


def test_nothing_is_written_when_one_table_is_not_there(store: MemoryStore, tmp_path: Path) -> None:
    found = backup_tables.export_tables(["raw.a", "raw.gone"], tmp_path)
    assert found == {"tables": ["raw.a", "raw.b"], "missing": ["raw.gone"]}
    assert not list(tmp_path.iterdir())


def test_a_target_is_looked_at_before_the_backup_is_opened(
    store: MemoryStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert backup_tables.check_targets(["raw.a", "raw.gone"])["rows"] == {
        "raw.a": 2,
        "raw.gone": None,
    }
    with pytest.raises(PhloConfigError, match="there already"):
        backup_tables.check_targets(["raw.a"], "raw.b")
    with pytest.raises(PhloConfigError, match="with its schema"):
        backup_tables.check_targets(["orders"])
    settings = SimpleNamespace(protect_main=True)
    monkeypatch.setattr(backup_tables, "get_operational_settings", lambda: settings)
    with pytest.raises(PhloConfigError, match="protect_main"):
        backup_tables.check_targets(["raw.a"])


def test_an_address_outside_the_project_is_told_apart() -> None:
    assert is_stack_host("localhost") and is_stack_host("postgres")
    assert outside_address("http://postgres:5432/x") is None
    assert outside_address("https://key:secret@s3.example.com/x") == "s3.example.com"
