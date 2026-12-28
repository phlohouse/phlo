"""``phlo restore --table`` and ``phlo backup tables``: single tables of a backup."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import click

from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.contract import PhloCommand
from phlo.cli.output import json_envelope
from phlo.exceptions import PhloConfigError
from phlo.hostjobs import steps

if TYPE_CHECKING:
    from phlo.backup.tables import BackupCopy

Progress = Callable[[str], None]


def _progress(message: str) -> None:
    steps.part(message)
    click.echo(message, err=True)


# Listing the tables is an extra of a backup, so one that hangs must not hold it up.
_LIST_SECONDS = 120


def _run_in_project(
    command: Sequence[str], timeout: int | None = None
) -> subprocess.CompletedProcess[str]:
    """Run a phlo command where the project's work runs."""
    import sys

    from phlo.cli.commands.in_service import not_running_hint, orchestrator_command

    argv = orchestrator_command(command) or [sys.executable, "-m", "phlo", *command[1:]]
    done = subprocess.run(
        argv,
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        timeout=timeout,
        check=False,
    )
    done.stderr += not_running_hint(done.stderr)
    return done


def _open_beside(root: Path) -> tuple[BackupCopy, bool]:
    """How a backup of this project opens beside it, and whether that takes containers."""
    from phlo.backup.stack import ComposeStack
    from phlo.backup.table_copy import StackCopy
    from phlo.backup.table_copy_processes import FolderCopy, services_with_tables
    from phlo.config.project import runs_without_containers
    from phlo.orchestrators.selection import get_active_orchestrator

    if runs_without_containers(root):
        from phlo.cli.commands.services.containerless import process_services

        return FolderCopy(root, process_services), False
    reader = get_active_orchestrator().exec_service_name()
    if reader is None:
        raise click.ClickException(
            "one table of a backup is read in the container that runs the project's work, and "
            "this project's orchestrator has none. Restore the whole backup instead."
        )
    known = {service.name for service in services_with_tables()}
    return StackCopy(ComposeStack(root), reader, known), True


def _minute(moment: str | None) -> str:
    return datetime.fromisoformat(moment).astimezone().strftime("%Y-%m-%d %H:%M") if moment else "?"


def _rows(count: int) -> str:
    return f"{count} row" if count == 1 else f"{count} rows"


def tables_now() -> list[str] | None:
    """The project's tables for a new backup to list, or None when they cannot be read now."""
    from phlo.backup.tables import current_tables

    try:
        return current_tables(lambda command: _run_in_project(command, _LIST_SECONDS))
    except (RuntimeError, OSError, subprocess.TimeoutExpired, click.ClickException):
        return None


def restore_tables(
    set_dir: Path,
    tables: Sequence[str],
    as_name: str | None,
    *,
    confirm: str | None,
    keep_current: Callable[[], str] | None,
    restore_name: str,
    progress: Progress,
    output_json: bool,
) -> None:
    """Preview or do the restore of single tables, for ``phlo restore --table``."""
    from phlo.backup import tables as engine
    from phlo.backup.errors import BackupError
    from phlo.backup.stack import StackError

    root = Path.cwd()
    tables = list(dict.fromkeys(tables))
    if as_name and len(tables) != 1:
        raise click.UsageError("--as gives one table another name, so pass one --table with it.")
    if confirm is not None and confirm != set_dir.name:
        raise click.ClickException(f"confirm with the backup id {set_dir.name}")
    kept = None
    try:
        copy, containers = _open_beside(root)
        if confirm is None:
            manifest = engine.read_set(root, set_dir, containers=containers)
            engine.check_known(set_dir, manifest, tables)
            found = engine.check_targets(_run_in_project, tables, as_name)
            _preview(
                set_dir,
                manifest,
                tables,
                as_name,
                found["rows"],
                restore_name,
                keep_current is not None,
                output_json,
            )
            return
        if keep_current is not None:
            kept = keep_current()
        result = engine.restore_tables(
            root,
            set_dir,
            tables,
            copy,
            _run_in_project,
            containers=containers,
            as_name=as_name,
            progress=progress,
        )
    except (BackupError, StackError, OSError, subprocess.TimeoutExpired) as exc:
        raise click.ClickException(str(exc)) from exc
    problems = [f"{table['table_name']}: {table['message']}" for table in result.failed]
    if output_json:
        data = {
            "backup_id": result.backup_id,
            "created_at": result.created_at,
            "kept_backup_id": kept,
            "tables": result.tables,
        }
        click.echo(json_envelope(data=data, errors=problems))
    else:
        if kept:
            click.echo(f"What was there before is in backup {kept}.")
        for table in result.tables:
            if table["state"] == "copied":
                name = table["table_name"]
                now = f"{name} is what {tables[0]} was" if as_name else f"{name} is back as it was"
                click.echo(
                    f"{now} at {_minute(result.created_at)}, with "
                    f"{_rows(table['target_rows'])}; every column matches the backup."
                )
        if not as_name and len(result.failed) < len(result.tables):
            click.echo(_LOADED_SINCE)
    if problems:
        if not output_json:
            click.echo("Not restored:\n  " + "\n  ".join(problems), err=True)
        raise SystemExit(1)


_LOADED_SINCE = (
    "What was loaded into it after the backup is gone, but those loads still count as done. "
    "To load them again, run: phlo backfill, or phlo materialize with --full-refresh."
)


def _preview(
    set_dir: Path,
    manifest: dict[str, Any],
    tables: Sequence[str],
    as_name: str | None,
    rows: dict[str, int | None],
    restore_name: str,
    keep_current: bool,
    output_json: bool,
) -> None:
    words = [f"phlo restore {restore_name}", *(f"--table {table}" for table in tables)]
    words += [f"--as {as_name}"] if as_name else []
    words += [f"--confirm {set_dir.name}", *(["--keep-current"] if keep_current else [])]
    summary = {
        "backup_id": set_dir.name,
        "created_at": manifest.get("created_at"),
        "tables": list(tables),
        "as": as_name,
        "rows_now": rows,
        "confirm_with": " ".join(words),
    }
    if output_json:
        click.echo(json_envelope(data=summary, status="planned"))
        return
    click.echo(f"Backup {set_dir.name} from {_minute(manifest.get('created_at'))} is intact.")
    click.echo("Everything keeps running. Of this project, only this changes:")
    for name, count in rows.items():
        if as_name:
            click.echo(f"  {name} is made, with the rows {tables[0]} had then")
        elif count is None:
            click.echo(f"  {name} comes back; it is not there now")
        else:
            click.echo(f"  {name} is replaced; it has {_rows(count)} now")
    click.echo(f"To go ahead, run: {summary['confirm_with']}")


@click.command("tables", cls=PhloCommand)
@click.argument("backup")
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
def backup_tables(backup: str, output_json: bool) -> None:
    """List the tables in a backup.

    BACKUP is a backup id from `phlo backup list` or a backup directory. A backup
    from before phlo kept this list is opened beside the project to look, which takes
    some minutes and changes nothing.
    """
    from phlo.backup.engine import resolve_backup
    from phlo.backup.errors import BackupError
    from phlo.backup.stack import StackError
    from phlo.backup.tables import list_tables
    from phlo.config.project import runs_without_containers

    root = Path.cwd()
    try:
        set_dir = resolve_backup(root, backup)
        names = list_tables(
            root,
            set_dir,
            lambda: _open_beside(root)[0],
            containers=not runs_without_containers(root),
            progress=_progress,
        )
    except (BackupError, StackError, OSError, subprocess.TimeoutExpired) as exc:
        raise click.ClickException(str(exc)) from exc
    if output_json:
        click.echo(json_envelope(data={"backup_id": set_dir.name, "tables": names}))
        return
    for name in names:
        click.echo(name)
    click.echo(
        f"\nBring one back: phlo restore {backup} --table NAME" if names else "It has no tables."
    )


def _say(answer: Callable[[], dict[str, Any]]) -> None:
    """Print the answer, or the problem, as one line for the phlo that started this command."""
    try:
        said = answer()
    except PhloConfigError as exc:
        said = {"problem": exc.message}
    click.echo(json.dumps(said))


_table_option = click.option("--table", "tables", multiple=True)
_as_option = click.option("--as", "as_name")


@click.command("table-check", hidden=True)
@_table_option
@_as_option
def table_check(tables: tuple[str, ...], as_name: str | None) -> None:
    """Say which tables the project has, or whether these can be put back."""
    from phlo.operations.backup_tables import check_targets, table_names

    _say(lambda: check_targets(tables, as_name) if tables else {"tables": table_names()})


@click.command("table-export", hidden=True)
@_table_option
def table_export(tables: tuple[str, ...]) -> None:
    """Write tables to files; runs in a backup that is open beside the project."""
    from phlo.backup.table_copy import EXPORTS
    from phlo.config.env import resolve_project_root
    from phlo.operations.backup_tables import export_tables

    _say(lambda: export_tables(tables, resolve_project_root() / EXPORTS))


@click.command("table-import", hidden=True)
@_as_option
@require_mutation_authorization("restore")
def table_import(as_name: str | None) -> None:
    """Load the tables that table-export wrote; runs in the project."""
    from phlo.backup.table_copy import EXPORTS, FOLDER
    from phlo.config.env import resolve_project_root
    from phlo.operations.backup_tables import import_tables

    _say(lambda: import_tables(resolve_project_root() / FOLDER / EXPORTS, as_name))


TABLE_COMMANDS = (backup_tables, table_check, table_export, table_import)
