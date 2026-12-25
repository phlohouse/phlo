"""``phlo storage``: what takes up space, and tidying tables to get some back.

The tables are measured and tidied where the project's work runs: in the
orchestrator's container, or in this process when there is none.
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import click

from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import echo_forwarded_json, json_envelope, user_error
from phlo.exceptions import PhloConfigError
from phlo.storage.lake import KEEP_DAYS

_SHOWN = 20


def size_text(size: int) -> str:
    """Bytes as a person reads them."""
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1000:
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1000
    return f"{value:.1f} TB"


@click.group("storage", cls=PhloGroup)
def storage_group() -> None:
    """See what takes up space, and get some back."""


def _load_project() -> None:
    from phlo.application.discovery import discover_capabilities

    discover_capabilities()


def _tables(keep_days: int, *, local: bool) -> dict[str, Any]:
    """The tables' report, or why there is none."""
    from phlo.cli.commands.in_service import orchestrator_command
    from phlo.storage.lake import lake_report

    child = ["phlo", "storage", "show", "--local", "--keep-days", str(keep_days), "--json"]
    command = None if local else orchestrator_command(child)
    if command is None:
        _load_project()
        try:
            return {**lake_report(keep_days), "problem": None}
        except PhloConfigError as exc:
            return {"problem": str(exc)}
        except Exception as exc:  # noqa: BLE001  # reason: the disk is still worth showing
            return {"problem": f"The tables could not be measured: {exc}"}
    try:
        answer = subprocess.run(command, capture_output=True, text=True, check=False)
        return json.loads(answer.stdout)["data"]["lake"]
    except (OSError, ValueError, KeyError, TypeError):
        return {"problem": "The tables could not be measured, because the lakehouse is not running"}


def _places() -> dict[str, Any]:
    from phlo.cli.infrastructure.utils import get_project_name
    from phlo.config.project import runs_without_containers
    from phlo.infrastructure.container_backend import select_project_container_backend
    from phlo.plugins.compose import beside_processes
    from phlo.plugins.discovery.services import ServiceDiscovery
    from phlo.storage.places import places

    root = Path.cwd()
    containers = not runs_without_containers(root) or beside_processes.names(root)
    return places(
        root,
        project_name=get_project_name(),
        services=ServiceDiscovery().discover().keys(),
        runtime=select_project_container_backend() if containers else None,
    )


def _print_tables(lake: dict[str, Any]) -> None:
    if lake["problem"]:
        click.echo(lake["problem"])
        return
    tables = lake["tables"]
    click.echo(f"{len(tables)} tables, {size_text(sum(row['bytes'] for row in tables))}")
    for row in tables[:_SHOWN]:
        said = [f"{row['files']} file{'' if row['files'] == 1 else 's'}"]
        if row["old_bytes"]:
            said.append(f"{size_text(row['old_bytes'])} of old versions")
        if row["small_files"]:
            said.append("many small files")
        click.echo(f"  {size_text(row['bytes']):>9}  {row['table']} ({', '.join(said)})")
    if len(tables) > _SHOWN:
        click.echo(f"  and {len(tables) - _SHOWN} smaller ones")
    if lake["loose_bytes"]:
        click.echo(f"  {size_text(lake['loose_bytes']):>9}  in files of no table")
    for problem in lake["problems"]:
        click.echo(f"Warning: {problem}", err=True)


@storage_group.command("show", cls=PhloCommand)
@click.option(
    "--keep-days",
    type=click.IntRange(min=1),
    default=KEEP_DAYS,
    show_default=True,
    help="Count versions older than this as space that tidying gives back.",
)
@click.option("--local", is_flag=True, help="Only the tables, measured in this process.")
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
def show_cmd(keep_days: int, local: bool, output_json: bool) -> None:
    """Show what takes up space: the disk, every table, and what lies beside them."""
    lake = _tables(keep_days, local=local)
    beside = None if local else _places()
    if output_json:
        click.echo(json_envelope(data={"lake": lake, **(beside or {})}))
        return
    if beside:
        disk = beside["disk"]
        click.echo(f"{size_text(disk['free_bytes'])} free of {size_text(disk['total_bytes'])}\n")
    _print_tables(lake)
    if beside:
        click.echo("\nOn this computer")
        for place in beside["places"]:
            free = place["unused_bytes"]
            unused = f" ({size_text(free)} of it unused: {place['command']})" if free else ""
            click.echo(f"  {size_text(place['bytes']):>9}  {place['title']}{unused}")
        for problem in beside["problems"]:
            click.echo(f"Warning: {problem}", err=True)


def _print_tidied(report: dict[str, Any]) -> None:
    for row in report["tables"]:
        if row["status"] == "failed":
            click.echo(f"{row['table']}: failed", err=True)
        elif report["check"]:
            gone = row["old_bytes_removed"]
            join = f"join {row['files_before']} files, and " if row["files_before"] > 1 else ""
            old = "old versions" if gone is None else f"{size_text(gone)} of old versions"
            click.echo(f"{row['table']}: {join}delete {old}")
        else:
            click.echo(f"{row['table']}: {row['files_before']} files, now {row['files_after']}")
        for note in row["notes"]:
            click.echo(f"  {note}")


def _tidy_in_service(
    tables: Sequence[str], keep_days: int, check: bool, output_json: bool
) -> int | None:
    from phlo.cli.commands.in_service import orchestrator_command

    child = ["phlo", "storage", "tidy", *tables, "--local", "--keep-days", str(keep_days)]
    child += ["--check"] if check else []
    child += ["--json"] if output_json else []
    command = orchestrator_command(child)
    if command is None:
        return None
    answer = subprocess.run(command, capture_output=True, text=True, check=False)
    if output_json:
        echo_forwarded_json(answer.stdout, answer.stderr)
    else:
        click.echo(answer.stdout, nl=False)
        click.echo(answer.stderr, nl=False, err=True)
    return answer.returncode


@storage_group.command("tidy", cls=PhloCommand)
@click.argument("tables", nargs=-1, required=True, metavar="TABLE...")
@click.option(
    "--keep-days",
    type=click.IntRange(min=1),
    default=KEEP_DAYS,
    show_default=True,
    help="Delete versions of the table that are older than this.",
)
@click.option("--check", is_flag=True, help="Say what would go, and change nothing.")
@click.option("--local", is_flag=True, help="Run in this process, not in a container.")
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
@require_mutation_authorization("storage.tidy", when=lambda kwargs: not kwargs.get("check"))
def tidy_cmd(
    tables: tuple[str, ...], keep_days: int, check: bool, local: bool, output_json: bool
) -> None:
    """Join a table's small files, and delete its old versions.

    The rows stay as they are. After this you cannot go back to a version
    older than --keep-days, or query it.
    """
    from phlo.storage.lake import tidy_report

    if not local:
        status = _tidy_in_service(tables, keep_days, check, output_json)
        if status is not None:
            sys.exit(status)
    _load_project()
    try:
        report = tidy_report(tables, keep_days=keep_days, check=check)
    except LookupError as exc:
        raise user_error(str(exc), run="phlo storage show") from exc
    except (PhloConfigError, RuntimeError) as exc:
        raise user_error(str(exc)) from exc
    failed = [
        f"{row['table']}: {' '.join(row['notes']) or 'it could not be tidied'}"
        for row in report["tables"]
        if row["status"] == "failed"
    ]
    if output_json:
        click.echo(json_envelope(data=report, errors=failed))
    else:
        _print_tidied(report)
    if failed:
        sys.exit(1)
