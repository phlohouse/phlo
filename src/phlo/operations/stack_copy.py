"""What a move between stacks does to the data (``phlo migrate stack-export``, ``stack-import``).

The two halves run as separate ``phlo`` processes. The first has the old stack's
settings and packages and the second has the new one's, so both read their store
the way the project's assets do. That is what lets two stacks keep their tables in
the same kind of store in different places. The tables travel as Parquet files in
the move's folder, which both can reach.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Collection
from dataclasses import asdict
from pathlib import Path
from typing import Any

from phlo.capabilities.interfaces import TableExport
from phlo.exceptions import PhloConfigError
from phlo.operations.stack_move import COPY_RESULT, EXPORT_FOLDER, MoveRecord, move_folder
from phlo.operations.table_migration import (
    TableMigrationResult,
    export_checked,
    import_checked,
    resolve_transfer_store,
)

_TABLE = "table.json"
_SCHEMA = "schema.arrow"


def export_from_old_stack(root: Path, move_id: str, *, history: bool) -> dict[str, Any]:
    """Write every table's rows, and which days are loaded, to the move's folder."""
    from phlo.operations.run_history import save_history

    record, folder = _record(root, move_id)
    if history:
        save_history(if_any=True)
    store = resolve_transfer_store(record.source_store)
    results = []
    for index, name in enumerate(store.list_table_names()):
        result = TableMigrationResult(table_name=name, state="planned")
        try:
            directory = folder / EXPORT_FOLDER / f"{index:05d}"
            directory.mkdir(parents=True)
            _describe(export_checked(store, name, directory), directory)
        except Exception as exc:  # noqa: BLE001  # reason: report every table that fails
            result.state, result.message = "failed", str(exc) or type(exc).__name__
        results.append(result)
    return _write_result(folder, {"tables": [asdict(result) for result in results]})


def import_into_new_stack(root: Path, move_id: str, *, replace: bool) -> dict[str, Any]:
    """Load the exported tables, hand the history over and create the views."""
    from phlo.operations.run_history import restore_history

    record, folder = _record(root, move_id)
    may_replace: bool | Collection[str] = replace or record.copied
    store = resolve_transfer_store(record.target_store)
    results = []
    for directory in sorted((folder / EXPORT_FOLDER).glob("*")):
        export = _described(directory)
        result = TableMigrationResult(table_name=export.table_name, state="planned")
        try:
            import_checked(
                store,
                export,
                result,
                replace=may_replace is True or export.table_name in record.copied,
                verify_values=True,
                scratch=directory,
            )
        except Exception as exc:  # noqa: BLE001  # reason: report every table that fails
            result.state, result.message = "failed", str(exc) or type(exc).__name__
        results.append(result)
        # The export is the lake's third copy: it goes as soon as it is loaded.
        shutil.rmtree(directory, ignore_errors=True)
    found: dict[str, Any] = {"tables": [asdict(result) for result in results], "views": []}
    _write_result(folder, found)
    if any(result.state == "failed" for result in results):
        return found
    found["history"] = restore_history().to_dict()
    found["views"] = build_views()
    return _write_result(folder, found)


def _record(root: Path, move_id: str) -> tuple[MoveRecord, Path]:
    folder = move_folder(root, move_id)
    try:
        saved = (folder / "move.json").read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise PhloConfigError(
            f"This project has no move called {move_id}. `phlo migrate stack` starts one."
        ) from exc
    return MoveRecord(**json.loads(saved)), folder


def _describe(export: TableExport, directory: Path) -> None:
    """Keep what the files alone do not say: the exact schema and the partitioning."""
    (directory / _SCHEMA).write_bytes(export.schema.serialize().to_pybytes())
    described = {
        "table_name": export.table_name,
        "files": [str(path.relative_to(directory)) for path in export.files],
        "rows": export.rows,
        "partition_spec": export.partition_spec,
    }
    (directory / _TABLE).write_text(json.dumps(described), encoding="utf-8")


def _described(directory: Path) -> TableExport:
    import pyarrow as pa

    described = json.loads((directory / _TABLE).read_text(encoding="utf-8"))
    return TableExport(
        table_name=described["table_name"],
        schema=pa.ipc.read_schema(pa.py_buffer((directory / _SCHEMA).read_bytes())),
        files=tuple(directory / name for name in described["files"]),
        rows=described["rows"],
        partition_spec=tuple(
            (column, transform) for column, transform in described["partition_spec"]
        ),
    )


def _write_result(folder: Path, result: dict[str, Any]) -> dict[str, Any]:
    (folder / COPY_RESULT).write_text(json.dumps(result, default=str), encoding="utf-8")
    return result


def build_views() -> list[dict[str, Any]]:
    """Create the views of every transformation provider the project uses."""
    from phlo.config.transformation import active_transformation_provider
    from phlo.plugins.base.transformation_provider import TransformationProviderPlugin
    from phlo.plugins.discovery._plugin_loading import discover_plugins

    providers = discover_plugins(plugin_type="transformation_provider", auto_register=False)
    selected = active_transformation_provider()
    built: list[dict[str, Any]] = []
    for provider in providers["transformation_provider"]:
        if not isinstance(provider, TransformationProviderPlugin):
            continue
        builder = provider.get_view_builder()
        if builder is None or (selected and provider.metadata.name != selected):
            continue
        built.extend(asdict(view) for view in builder())
    return built
