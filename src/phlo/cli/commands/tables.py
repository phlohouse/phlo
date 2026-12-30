"""``phlo tables``: which tables the project has, what they are made of, and their versions.

The table store and the catalogue that the project uses answer through their
capabilities; no table format is named here.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime
from itertools import islice
from typing import TYPE_CHECKING, Any

import click
from rich.console import Console
from rich.table import Table

from phlo.capabilities.interfaces import (
    CatalogTableVersions,
    TableHistoryStore,
    TableInventory,
    TableRevisionStore,
)
from phlo.capabilities.resolver import resolve_capability
from phlo.cli.contract import PhloGroup
from phlo.cli.output import echo_json, json_option, user_error
from phlo.config.project import runs_without_containers
from phlo.logging import get_logger

if TYPE_CHECKING:
    from collections.abc import Generator

console = Console()
logger = get_logger(__name__)

_ref_option = click.option("--ref", default=None, help="Branch or tag to read (default: main)")


@click.group("tables", cls=PhloGroup)
def tables_group() -> None:
    """List and inspect the project's tables."""


def _store(ref: str | None) -> tuple[Any, str | None]:
    """The project's table store, and the branch to say in the output, if it has any."""
    from phlo.application.discovery import discover_capabilities

    discover_capabilities()
    found = resolve_capability("table_store")
    if found is None:
        raise user_error(
            "This project does not say which table store it uses. Set "
            "capabilities.defaults.table_store in phlo.yaml to one that is installed."
        )
    if not isinstance(found.provider, TableInventory):
        raise user_error(f"The {found.name} table store cannot list its tables.")
    catalog = resolve_capability("catalog")
    if found.support.supports_refs and (catalog is None or catalog.support.supports_refs):
        return found.provider, ref or "main"
    if ref not in (None, "main"):
        raise user_error(f"This project's tables have no branches, so there is no {ref!r}.")
    return found.provider, None


@contextmanager
def _asking(what: str, details: dict[str, str]) -> Generator[None]:
    """Turn a store that does not answer into an error that says what to do."""
    try:
        yield
    except click.ClickException:
        raise
    except Exception as exc:
        logger.debug("tables_command_failed", exc_info=True)
        raise user_error(
            f"could not {what}",
            details={**details, "Reason": str(exc)},
            run=None if runs_without_containers() else "phlo services status",
        ) from exc


def _details(table_name: str | None, ref: str | None) -> dict[str, str]:
    named = {"Table": table_name, "Reference": ref}
    return {name: value for name, value in named.items() if value}


def _refuse_missing(store: Any, table_name: str, ref: str | None) -> None:
    if table_name not in store.list_table_names(override_ref=ref):
        raise user_error(
            "table not found",
            details=_details(table_name, ref),
            run=f"phlo tables list --ref {ref}" if ref else "phlo tables list",
            reason_code="table_not_found",
        )


def _title(text: str, ref: str | None) -> str:
    return f"{text} (ref: {ref})" if ref else text


@tables_group.command("list")
@click.option("--namespace", default=None, help="Only this namespace, for example raw")
@_ref_option
@json_option
def list_tables(namespace: str | None, ref: str | None, output_json: bool) -> None:
    """List the tables of the project."""
    store, ref = _store(ref)
    with _asking("list the tables", _details(None, ref)):
        names = store.list_table_names(override_ref=ref)
    rows = []
    for name in sorted(names):
        space, _, table_name = name.rpartition(".")
        if namespace in (None, space):
            rows.append({"namespace": space, "table": table_name, "full_name": name})

    if output_json:
        echo_json(rows)
        return
    if not rows:
        console.print("[yellow]No tables found[/yellow]")
        return
    table = Table(title=_title("Tables", ref))
    table.add_column("Namespace", style="cyan")
    table.add_column("Table Name", style="green")
    table.add_column("Full Name", style="dim")
    for row in rows:
        table.add_row(row["namespace"], row["table"], row["full_name"])
    console.print(table)
    console.print(f"\n[dim]Total: {len(rows)} {'table' if len(rows) == 1 else 'tables'}[/dim]")


@tables_group.command("inspect")
@click.argument("table_name")
@_ref_option
@json_option
def inspect_table(table_name: str, ref: str | None, output_json: bool) -> None:
    """Show the columns of a table, and how the store keeps it."""
    store, ref = _store(ref)
    with _asking("inspect the table", _details(table_name, ref)):
        _refuse_missing(store, table_name, ref)
        found = store.describe_table(table_name=table_name, override_ref=ref)

    if output_json:
        echo_json(
            {
                "table": table_name,
                "ref": ref,
                "location": found.location,
                "current_snapshot_id": found.snapshot_id,
                "format_version": found.format_version,
                "columns": [
                    {"name": column.name, "type": column.type, "required": column.required}
                    for column in found.columns
                ],
                "partitioning": [
                    {"column": column, "transform": transform}
                    for column, transform in found.partitioning
                ],
                "properties": dict(sorted(found.properties.items())),
            }
        )
        return

    console.print(f"\n[bold blue]Table: {table_name}[/bold blue]")
    for label, value in (
        ("Location", found.location),
        ("Current Snapshot ID", found.snapshot_id),
        ("Format Version", found.format_version),
    ):
        if value is not None:
            console.print(f"{label}: {value}", soft_wrap=True)
    _print_part(
        "Schema",
        ("Column Name", "Type", "Required"),
        [(column.name, column.type, "✓" if column.required else "") for column in found.columns],
    )
    _print_part("Partitioning", ("Column", "Transform"), found.partitioning)
    _print_part("Properties", ("Key", "Value"), sorted(found.properties.items()))


def _print_part(title: str, headings: tuple[str, ...], rows: Any) -> None:
    if not rows:
        return
    console.print(f"\n[bold]{title}:[/bold]")
    table = Table()
    for heading in headings:
        table.add_column(heading, style="cyan" if heading == headings[0] else "green")
    for row in rows:
        table.add_row(*(str(value) for value in row))
    console.print(table)


@tables_group.command("history")
@click.argument("table_name")
@click.option("--limit", type=click.IntRange(min=1), default=10, help="Number of versions to show")
@_ref_option
@json_option
def table_history(table_name: str, limit: int, ref: str | None, output_json: bool) -> None:
    """Show the versions of a table, newest first.

    Each write makes a version. Where the catalogue has branches, each version has a
    commit: to read an old one, make a branch there.

    Examples:
        phlo tables history raw.events
        phlo branch create dev --from main@d765dd89

    """
    store, ref = _store(ref)
    with _asking("show the table's history", _details(table_name, ref)):
        _refuse_missing(store, table_name, ref)
        snapshots = _snapshots(store, table_name, ref, limit)
        commits = _commits(table_name, ref, limit)
    rows = _with_commits(commits, snapshots) if commits else snapshots

    if output_json:
        echo_json(rows)
        return
    if not rows:
        console.print(f"[yellow]{table_name} has no versions yet[/yellow]")
        return
    table = Table(title=_title(f"History: {table_name}", ref))
    # A part that this store does not record has no column, and a commit says enough
    # about which version it is.
    shown = [key for key in _HISTORY if any(row[key] is not None for row in rows)]
    if commits:
        shown.remove("id")
    for key in shown:
        table.add_column(_HISTORY[key], no_wrap=key in ("id", "commit", "timestamp"))
    for row in rows:
        table.add_row(*(_shown(key, row[key]) for key in shown))
    console.print(table)


_HISTORY = {
    "commit": "Commit",
    "id": "Version",
    "timestamp": "Written",
    "operation": "Operation",
    "added_files": "Added Files",
    "removed_files": "Removed Files",
    "rows": "Rows",
}


def _shown(key: str, value: Any) -> str:
    if value is None:
        return ""
    if key == "timestamp":
        moment = datetime.fromtimestamp(value / 1000, UTC).astimezone()
        return moment.strftime("%Y-%m-%d %H:%M:%S")
    return str(value)[:8] if key == "commit" else str(value)


def _snapshots(store: Any, table_name: str, ref: str | None, limit: int) -> list[dict[str, Any]]:
    """The versions that the store knows of, newest first."""
    if isinstance(store, TableHistoryStore):
        found = store.table_snapshots(table_name=table_name, ref=ref or "main", limit=limit)
    elif isinstance(store, TableRevisionStore):
        every = store.get_catalog(override_ref=ref).load_table(table_name).snapshots()
        found = sorted(every, key=lambda snapshot: snapshot.timestamp_ms, reverse=True)[:limit]
    elif store.support.supports_snapshots:
        return [
            _row(entry.get("version"), entry.get("timestamp"), entry.get("operation"), {})
            for entry in store.list_snapshots(table_name=table_name, limit=limit)
        ]
    else:
        raise user_error(
            "This project's table store keeps no older versions of its tables, so there is no "
            "history to show."
        )
    return [
        _row(
            snapshot.snapshot_id,
            snapshot.timestamp_ms,
            # An enum here, whose str() names the class.
            getattr(snapshot.summary.operation, "value", None) if snapshot.summary else None,
            snapshot.summary.additional_properties if snapshot.summary else {},
        )
        for snapshot in found
    ]


def _row(snapshot_id: Any, timestamp: Any, operation: Any, summary: Any) -> dict[str, Any]:
    # A store that counts files leaves out a count of none.
    no_files = "0" if "total-data-files" in summary else None
    return {
        "id": snapshot_id,
        "commit": None,
        "timestamp": timestamp,
        "operation": operation,
        "added_files": summary.get("added-data-files", no_files),
        "removed_files": summary.get("deleted-data-files", no_files),
        "rows": summary.get("total-records"),
    }


def _commits(table_name: str, ref: str | None, limit: int) -> list[Any]:
    """The commits of a catalogue that keeps the versions of its tables itself."""
    catalog = resolve_capability("catalog") if ref else None
    if catalog is None or not isinstance(catalog.provider, CatalogTableVersions):
        return []
    return list(islice(catalog.provider.table_versions(table_name, ref=str(ref)), limit))


def _with_commits(commits: list[Any], snapshots: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row for each commit, with what the store knows of its version.

    Maintenance deletes what the store knows past the retention window. The
    commit is still history then, so it is listed without those details.
    """
    known = {row["id"]: row for row in snapshots}
    return [
        {
            **known.get(version.snapshot_id, _row(version.snapshot_id, None, "expired", {})),
            "commit": version.commit,
            "timestamp": int(version.committed_at.timestamp() * 1000)
            if version.committed_at
            else None,
        }
        for version in commits
    ]
