"""The two halves of a move's copy: tables leave one store as files and arrive in another."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from phlo.capabilities.interfaces import TableExport
from phlo.operations import run_history, stack_copy
from phlo.operations.stack_move import MoveRecord, move_folder

if TYPE_CHECKING:
    from pathlib import Path

SCHEMA = pa.schema([pa.field("id", pa.int64(), nullable=False), pa.field("day", pa.string())])
PARTITIONS = (("day", "identity"),)


class MemoryStore:
    """A table store that keeps its tables in this process."""

    def __init__(self, *names: str) -> None:
        self.tables = {
            name: pa.table({"id": [1, 2], "day": ["a", None]}, schema=SCHEMA) for name in names
        }
        self.imported: dict[str, tuple[Any, bool]] = {}

    def list_table_names(self, *, override_ref: str | None = None) -> list[str]:
        return sorted(self.tables)

    def count_rows(self, *, table_name: str, override_ref: str | None = None) -> int:
        return self.tables[table_name].num_rows

    def export_table(
        self, *, table_name: str, directory: Path, override_ref: str | None = None
    ) -> TableExport:
        table = self.tables[table_name]
        path = directory / "part.parquet"
        pq.write_table(table, path)
        return TableExport(table_name, table.schema, (path,), table.num_rows, PARTITIONS)

    def import_table(
        self, *, export: TableExport, replace: bool = False, override_ref: str | None = None
    ) -> dict[str, int]:
        if export.table_name in self.tables and not replace:
            raise RuntimeError("already has rows")
        self.imported[export.table_name] = (export.schema, replace)
        assert export.partition_spec == PARTITIONS
        self.tables[export.table_name] = pq.read_table(export.files[0])
        return {}


@pytest.fixture
def stores(monkeypatch: pytest.MonkeyPatch) -> dict[str, MemoryStore]:
    found = {"old": MemoryStore("raw.a", "raw.b"), "new": MemoryStore()}
    monkeypatch.setattr(stack_copy, "resolve_transfer_store", found.__getitem__)
    monkeypatch.setattr(run_history, "save_history", lambda **_options: None)
    given = SimpleNamespace(to_dict=lambda: {"new_loads": 3})
    monkeypatch.setattr(run_history, "restore_history", lambda: given)
    monkeypatch.setattr(stack_copy, "build_views", lambda: [{"name": "v", "error": None}])
    return found


def _started(root: Path, **fields: Any) -> Path:
    folder = move_folder(root, "1")
    folder.mkdir(parents=True)
    record = MoveRecord("1", "small", "big", "old", "new", **fields)
    (folder / "move.json").write_text(json.dumps(record.to_dict()))
    return folder


def test_tables_arrive_with_their_schema_and_partitioning(
    tmp_path: Path, stores: dict[str, MemoryStore]
) -> None:
    folder = _started(tmp_path)
    exported = stack_copy.export_from_old_stack(tmp_path, "1", history=True)
    assert [table["state"] for table in exported["tables"]] == ["planned", "planned"]
    result = stack_copy.import_into_new_stack(tmp_path, "1", replace=False)
    assert [(t["table_name"], t["state"], t["target_rows"]) for t in result["tables"]] == [
        ("raw.a", "copied", 2),
        ("raw.b", "copied", 2),
    ]
    assert stores["new"].imported["raw.a"] == (SCHEMA, False)
    assert result["history"] == {"new_loads": 3}
    assert result["views"] == [{"name": "v", "error": None}]
    assert json.loads((folder / "copy.json").read_text()) == result
    assert not list((folder / "tables").iterdir())


def test_a_table_that_fails_is_named_and_stops_the_rest_of_the_move(
    tmp_path: Path, stores: dict[str, MemoryStore]
) -> None:
    _started(tmp_path, copied=["raw.b"])
    stores["new"] = MemoryStore("raw.a", "raw.b")
    stack_copy.export_from_old_stack(tmp_path, "1", history=False)
    result = stack_copy.import_into_new_stack(tmp_path, "1", replace=False)
    states = {table["table_name"]: table["state"] for table in result["tables"]}
    # Only what an earlier failed move wrote may be replaced.
    assert states == {"raw.a": "failed", "raw.b": "copied"}
    assert "history" not in result


def test_values_that_changed_on_the_way_fail_the_table(
    tmp_path: Path, stores: dict[str, MemoryStore], monkeypatch: pytest.MonkeyPatch
) -> None:
    _started(tmp_path)
    stack_copy.export_from_old_stack(tmp_path, "1", history=False)
    wrong = pa.table({"id": [1, 3], "day": ["a", None]}, schema=SCHEMA)
    monkeypatch.setattr(pq, "read_table", lambda _path: wrong)
    result = stack_copy.import_into_new_stack(tmp_path, "1", replace=True)
    assert "id: the highest value differs" in result["tables"][0]["message"]


def test_a_table_that_cannot_be_read_fails_the_export(
    tmp_path: Path, stores: dict[str, MemoryStore], monkeypatch: pytest.MonkeyPatch
) -> None:
    _started(tmp_path)
    monkeypatch.setattr(stores["old"], "count_rows", lambda **_options: 5)
    result = stack_copy.export_from_old_stack(tmp_path, "1", history=False)
    assert "the export holds 2 rows but the table has 5" in result["tables"][0]["message"]
