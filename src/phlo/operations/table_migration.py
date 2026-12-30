"""Copy tables from one table store to another (``phlo migrate tables``).

A project that started on one store (for example DuckLake on local disk) can
move to another (for example Iceberg) without re-reading its sources: each
table's current rows are exported as Parquet by the source store and imported
by the target, which recreates the schema (NOT NULL columns included) and the
partitioning it can express. Row counts are checked on both sides after each
table. Snapshot history does not move; each store keeps its own.

Both stores must implement :class:`phlo.capabilities.TableTransferStore`. The
engine names no store: it resolves both by their capability names.
"""

from __future__ import annotations

import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.capabilities.interfaces import TableExport, TableTransferStore
from phlo.exceptions import PhloConfigError

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Sequence


@dataclass
class TableMigrationResult:
    """What happened to one table."""

    table_name: str
    state: str  # planned | copied | skipped | failed
    source_rows: int | None = None
    target_rows: int | None = None
    files: int = 0
    written: bool = False  # whether this copy put rows in the target, checked or not
    message: str = ""


@dataclass
class TableMigrationReport:
    source: str
    target: str
    dry_run: bool
    tables: list[TableMigrationResult] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(table.state != "failed" for table in self.tables)

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "target": self.target,
            "dry_run": self.dry_run,
            "ok": self.ok,
            "tables": [asdict(table) for table in self.tables],
        }


def resolve_transfer_store(name: str) -> TableTransferStore:
    """Return the installed table store called ``name`` if it can copy tables."""
    from phlo.application.discovery import discover_capabilities
    from phlo.capabilities.resolver import list_capabilities, resolve_capability

    if not list_capabilities("table_store"):
        discover_capabilities()
    resolution = resolve_capability("table_store", name)
    if resolution is None:
        installed = ", ".join(sorted(list_capabilities("table_store"))) or "none"
        raise PhloConfigError(
            message=f"No table store named {name!r} is installed (installed: {installed})",
            suggestions=[f"Install the package that provides the {name!r} table store"],
        )
    if not isinstance(resolution.provider, TableTransferStore):
        raise PhloConfigError(
            message=f"The {name!r} table store cannot export or import tables",
        )
    return resolution.provider


def selected_table_store_name() -> str:
    """Return the project's selected table store name."""
    from phlo.application.discovery import discover_capabilities
    from phlo.capabilities.resolver import list_capabilities, resolve_capability

    if not list_capabilities("table_store"):
        discover_capabilities()
    resolution = resolve_capability("table_store")
    if resolution is None:
        raise PhloConfigError(
            message="No table store is selected to migrate into",
            suggestions=["Pass --to, or set capabilities.defaults.table_store in phlo.yaml"],
        )
    return resolution.name


def migrate_tables(
    source: TableTransferStore,
    target: TableTransferStore,
    *,
    source_name: str,
    target_name: str,
    tables: Sequence[str] = (),
    replace: bool | Collection[str] = False,
    dry_run: bool = False,
    verify_values: bool = False,
    source_ref: str | None = None,
    target_ref: str | None = None,
    workdir: Path | None = None,
    progress: Callable[[TableMigrationResult], None] | None = None,
) -> TableMigrationReport:
    """Copy ``tables`` (every table when empty) from ``source`` into ``target``.

    A table that fails is reported and the rest still run; nothing is deleted
    from the source. ``replace`` may name the only tables that may be replaced.
    ``verify_values`` reads each copied table back and compares its columns.
    """
    if source_name == target_name:
        raise PhloConfigError(message="The source and target table stores are the same")
    available = source.list_table_names(override_ref=source_ref)
    selected = list(tables) or available
    missing = sorted(set(selected) - set(available))
    if missing:
        raise PhloConfigError(
            message=f"Not in the {source_name!r} table store: {', '.join(missing)}",
            suggestions=[f"Run without --table to copy all {len(available)} tables"],
        )
    report = TableMigrationReport(source=source_name, target=target_name, dry_run=dry_run)
    for table_name in selected:
        result = _migrate_one(
            source,
            target,
            table_name,
            replace=replace if isinstance(replace, bool) else table_name in replace,
            dry_run=dry_run,
            verify_values=verify_values,
            source_ref=source_ref,
            target_ref=target_ref,
            workdir=workdir,
        )
        report.tables.append(result)
        if progress is not None:
            progress(result)
    return report


def _migrate_one(
    source: TableTransferStore,
    target: TableTransferStore,
    table_name: str,
    *,
    replace: bool,
    dry_run: bool,
    verify_values: bool,
    source_ref: str | None,
    target_ref: str | None,
    workdir: Path | None,
) -> TableMigrationResult:
    result = TableMigrationResult(table_name=table_name, state="planned")
    try:
        if dry_run:
            result.source_rows = source.count_rows(table_name=table_name, override_ref=source_ref)
            return result
        with tempfile.TemporaryDirectory(prefix="phlo-migrate-", dir=workdir) as scratch:
            export = export_checked(source, table_name, Path(scratch), override_ref=source_ref)
            import_checked(
                target,
                export,
                result,
                replace=replace,
                verify_values=verify_values,
                scratch=Path(scratch),
                override_ref=target_ref,
            )
    except Exception as exc:  # noqa: BLE001  # reason: report the table and carry on
        result.state = "failed"
        result.message = str(exc) or type(exc).__name__
    return result


def export_checked(
    source: TableTransferStore,
    table_name: str,
    directory: Path,
    *,
    override_ref: str | None = None,
) -> TableExport:
    """Export one table; raises when it holds other rows than the store counts."""
    rows = source.count_rows(table_name=table_name, override_ref=override_ref)
    export = source.export_table(
        table_name=table_name, directory=directory, override_ref=override_ref
    )
    if export.rows != rows:
        raise RuntimeError(
            f"the export holds {export.rows} rows but the table has {rows}; "
            "it changed while copying"
        )
    return export


def import_checked(
    target: TableTransferStore,
    export: TableExport,
    result: TableMigrationResult,
    *,
    replace: bool,
    verify_values: bool,
    scratch: Path,
    override_ref: str | None = None,
) -> None:
    """Import one table and check what arrived, noting each step in ``result``."""
    result.source_rows, result.files = export.rows, len(export.files)
    target.import_table(export=export, replace=replace, override_ref=override_ref)
    result.written = True
    if verify_values:
        _verify_values(target, export, scratch, override_ref=override_ref)
    result.target_rows = target.count_rows(table_name=export.table_name, override_ref=override_ref)
    if result.target_rows != result.source_rows:
        raise RuntimeError(
            f"the target has {result.target_rows} rows, the source {result.source_rows}"
        )
    result.state = "copied"


def _verify_values(
    target: TableTransferStore, export: TableExport, scratch: Path, *, override_ref: str | None
) -> None:
    """Read the copied table back and raise when a column does not match."""
    from phlo.operations.table_comparison import differences, summarise_export

    directory = scratch / "read-back"
    directory.mkdir(parents=True)
    copied = target.export_table(
        table_name=export.table_name, directory=directory, override_ref=override_ref
    )
    found = differences(summarise_export(export), summarise_export(copied))
    if found:
        raise RuntimeError("the copied values differ: " + "; ".join(found[:5]))
