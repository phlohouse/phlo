"""What reading a table from a backup, and putting it back, asks of the table store.

Two processes work on one restore. In the backup's copy, ``export_tables`` writes the
tables to a folder; in the project, ``import_tables`` loads them and compares what
arrived. Each says what happened as plain data, because they run in containers of their
own (:mod:`phlo.backup.tables` starts them).
"""

from __future__ import annotations

import tempfile
from dataclasses import asdict, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.capabilities.interfaces import DroppedTableStore, OutsideTableStore, TableTransferStore
from phlo.exceptions import PhloConfigError
from phlo.operations.table_files import describe, described
from phlo.operations.table_migration import (
    TableMigrationResult,
    export_checked,
    import_checked,
    resolve_transfer_store,
    selected_table_store_name,
)
from phlo.plugins.observatory_settings import get_operational_settings

if TYPE_CHECKING:
    from collections.abc import Sequence


def _store() -> tuple[str, TableTransferStore]:
    """The project's table store; PhloConfigError when a backup of the project has no tables of it."""
    name = selected_table_store_name()
    store = resolve_transfer_store(name)
    if isinstance(store, OutsideTableStore) and (where := store.outside_backup()):
        raise PhloConfigError(
            message=f"The tables are in {where}, which no backup of this project holds"
        )
    return name, store


def table_names() -> list[str]:
    """Every table of the project, as ``schema.table``."""
    return sorted(_store()[1].list_table_names())


def check_targets(tables: Sequence[str], as_name: str | None = None) -> dict[str, Any]:
    """Whether these tables can be put back here, and how many rows they have now.

    ``rows`` is None for a table that is not there. Changes nothing.
    """
    for name in filter(None, (*tables, as_name)):
        parts = name.split(".")
        if '"' in name or len(parts) != 2 or not all(parts):
            raise PhloConfigError(message=f"Name {name} with its schema, as schema.table")
    store_name, store = _store()
    if get_operational_settings().protect_main:
        raise PhloConfigError(
            message="This project's settings allow no direct changes to its live tables "
            "(audit.protect_main), and putting a table back is one"
        )
    present = set(store.list_table_names())
    targets = [as_name] if as_name else list(tables)
    if as_name and (as_name in present or _taken(store, as_name)):
        raise PhloConfigError(message=f"{as_name} is there already. Choose another name")
    return {
        "store": store_name,
        "rows": {
            name: store.count_rows(table_name=name) if name in present else None for name in targets
        },
    }


def _taken(store: TableTransferStore, name: str) -> bool:
    """Whether something else than a table, such as a view, has the name."""
    if not isinstance(store, DroppedTableStore):
        return False
    return name in store.names_in_use([name])


def export_tables(tables: Sequence[str], folder: Path) -> dict[str, Any]:
    """Write ``tables`` to ``folder``, or only say which tables there are.

    A name that is not in the backup is in ``missing``, and then nothing is written.
    """
    _name, store = _store()
    names = sorted(store.list_table_names())
    missing = [table for table in tables if table not in names]
    if not missing:
        for index, table in enumerate(tables):
            directory = folder / f"{index:05d}"
            directory.mkdir(parents=True)
            describe(export_checked(store, table, directory), directory)
    return {"tables": names, "missing": missing}


def import_tables(folder: Path, as_name: str | None = None) -> dict[str, Any]:
    """Make each table what the export in ``folder`` holds, or make ``as_name`` of the one.

    A table that fails is reported, and the others still go back.
    """
    store_name, store = _store()
    results = []
    for directory in sorted(path for path in folder.iterdir() if path.is_dir()):
        export = described(directory)
        if as_name:
            export = replace(export, table_name=as_name)
        result = TableMigrationResult(table_name=export.table_name, state="planned")
        try:
            # The folder of the copy may be read-only for this user, so read back elsewhere.
            with tempfile.TemporaryDirectory(prefix="phlo-restore-") as scratch:
                import_checked(
                    store,
                    export,
                    result,
                    replace=as_name is None,
                    verify_values=True,
                    scratch=Path(scratch),
                )
        except Exception as exc:  # noqa: BLE001  # reason: report every table that fails
            result.state, result.message = "failed", _message(exc)
        results.append(asdict(result))
    return {"store": store_name, "tables": results}


def _message(exc: Exception) -> str:
    if isinstance(exc, PhloConfigError):
        return exc.message
    return str(exc) or type(exc).__name__
