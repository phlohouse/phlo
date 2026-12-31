"""``phlo storage``: what takes up space, and tidying tables to get some back.

The tables are measured and tidied where the project's work runs: in the
orchestrator's container, or in this process when there is none.
"""

from __future__ import annotations

import json
import shlex
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import click

from phlo.cli import show
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.commands.storage_use import home_text, use_group
from phlo.cli.commands.storage_use_catalogue import service_commands
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import (
    confirm_action,
    echo_forwarded_json,
    json_envelope,
    json_option,
    only_looks,
    report,
    user_error,
)
from phlo.exceptions import PhloConfigError
from phlo.storage.dropped import LOOK_BACK_DAYS
from phlo.storage.home import catalogue_place, files_home
from phlo.storage.lake import KEEP_DAYS
from phlo.storage.places import size_text

_SHOWN = 20


@click.group("storage", cls=PhloGroup)
def storage_group() -> None:
    """See what takes up space, and choose where tables are kept."""


use_group.service_commands = service_commands
storage_group.add_command(use_group)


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
        except Exception as exc:  # reason: the disk is still worth showing
            return {"problem": f"The tables could not be measured: {exc}"}
    try:
        answer = subprocess.run(command, capture_output=True, text=True, check=False)
        return json.loads(answer.stdout)["data"]["lake"]
    except (OSError, ValueError, KeyError, TypeError):
        return {"problem": "The tables could not be measured, because the lakehouse is not running"}


def _home() -> dict[str, Any] | None:
    """Where the tables' files are, or None for a table store that cannot move them."""
    home = files_home()
    if home is None:
        return None
    return {"place": home_text(home), "url": home.url, "in_project": home.in_project}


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
        show.line(lake["problem"])
        return
    tables = lake["tables"]
    whole = size_text(sum(row["bytes"] for row in tables))
    show.heading("Tables", f"{show.count(len(tables), 'table')}, {whole}")
    show.table(
        ["Table", "Size", "Files", "Old versions", "Note"],
        [
            [
                row["table"],
                size_text(row["bytes"]),
                row["files"],
                size_text(row["old_bytes"]) if row["old_bytes"] else None,
                "many small files" if row["small_files"] else None,
            ]
            for row in tables[:_SHOWN]
        ],
    )
    if len(tables) > _SHOWN:
        show.note(f"and {len(tables) - _SHOWN} smaller ones")
    if lake["loose_bytes"]:
        show.note(f"and {size_text(lake['loose_bytes'])} in files of no table")
    for problem in lake["problems"]:
        show.warning(problem)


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
@only_looks
def show_cmd(keep_days: int, local: bool, output_json: bool) -> None:
    """Show what takes up space: the disk, every table, and what lies beside them."""
    lake = _tables(keep_days, local=local)
    beside: dict[str, Any] | None = None
    if not local:
        beside = {**_places(), "home": _home(), "catalogue": catalogue_place()}
    if output_json:
        show.raw(json_envelope(data={"lake": lake, **(beside or {})}))
        return
    if beside:
        disk = beside["disk"]
        show.line(f"{size_text(disk['free_bytes'])} free of {size_text(disk['total_bytes'])}\n")
    _print_tables(lake)
    if beside:
        home, catalogue = beside["home"], beside["catalogue"]
        show.line()
        show.facts(
            {
                "Table files": home["place"] if home else None,
                "Catalogue": catalogue["place"] if catalogue else None,
            }
        )
        show.line()
        show.heading("On this computer")
        show.table(
            ["What", "Size", "Unused", "Take it back with"],
            [
                [
                    place["title"],
                    size_text(place["bytes"]),
                    size_text(place["unused_bytes"]) if place["unused_bytes"] else None,
                    place["command"] if place["unused_bytes"] else None,
                ]
                for place in beside["places"]
            ],
        )
        for problem in beside["problems"]:
            show.warning(problem)
    if any(row["old_bytes"] or row["small_files"] for row in lake.get("tables") or []):
        show.what_next(
            [("phlo storage tidy <table>", "join its small files and delete its old versions")]
        )


def _print_tidied(report: dict[str, Any]) -> None:
    worked = [row for row in report["tables"] if row["status"] != "failed"]
    if not worked:
        return
    facts = []
    for row in worked:
        if report["check"]:
            gone = row["old_bytes_removed"]
            join = f"join {row['files_before']} files, and " if row["files_before"] > 1 else ""
            old = "old versions" if gone is None else f"{size_text(gone)} of old versions"
            said = f"would {join}delete {old}"
        else:
            said = f"{row['files_before']} files, now {row['files_after']}"
        facts.append((row["table"], "\n".join([said, *row["notes"]])))
    if report["check"]:
        show.heading("This would tidy", show.count(len(worked), "table"))
        show.line()
        show.facts(facts)
        show.note("\nNothing changed: this only looked.")
    else:
        show.done(f"{show.count(len(worked), 'table')} tidied", facts)


def _in_service(name: str, *words: str, output_json: bool) -> int | None:
    """Run this command where the project's work runs; None when that is this process."""
    from phlo.cli.commands.in_service import not_running_hint, orchestrator_command

    child = ["phlo", "storage", name, *words, "--local", *(["--json"] if output_json else [])]
    command = orchestrator_command(child)
    if command is None:
        return None
    answer = subprocess.run(command, capture_output=True, text=True, check=False)
    if output_json:
        echo_forwarded_json(answer.stdout, answer.stderr)
    else:
        show.raw(answer.stdout, nl=False)
        show.raw(answer.stderr + not_running_hint(answer.stderr), nl=False, err=True)
    return answer.returncode


@storage_group.command("tidy", cls=PhloCommand)
@click.argument("tables", nargs=-1, metavar="TABLE...")
@click.option("--all", "every", is_flag=True, help="Every table of the lakehouse.")
@click.option(
    "--keep-days",
    type=click.IntRange(min=1),
    help="Delete versions of the table that are older than this. Without it, as many days as "
    f"schedules.tidy in phlo.yaml says, or {KEEP_DAYS}.",
)
@click.option("--check", is_flag=True, help="Say what would go, and change nothing.")
@click.option("--local", is_flag=True, help="Run in this process, not in a container.")
@click.option("--json", "output_json", is_flag=True, help="Emit a structured result.")
@require_mutation_authorization("storage.tidy", when=lambda kwargs: not kwargs.get("check"))
def tidy_cmd(
    tables: tuple[str, ...],
    every: bool,
    keep_days: int | None,
    check: bool,
    local: bool,
    output_json: bool,
) -> None:
    """Join a table's small files, and delete its old versions.

    The rows stay as they are. After this you cannot go back to a version
    older than --keep-days, or query it.
    """
    from phlo.config.project import load_schedules_config
    from phlo.storage.lake import lake_report, tidy_report

    if bool(tables) == every:
        raise user_error("name the tables to tidy, or use --all", run="phlo storage show")
    if keep_days is None:
        tidy = load_schedules_config().tidy
        keep_days = tidy.keep_days if tidy else KEEP_DAYS
    if not local:
        words = [
            *tables,
            *(["--all"] if every else []),
            "--keep-days",
            str(keep_days),
            *(["--check"] if check else []),
        ]
        status = _in_service("tidy", *words, output_json=output_json)
        if status is not None:
            sys.exit(status)
    _load_project()
    names: Sequence[str] = tables
    report: dict[str, Any]
    try:
        if every:
            names = [row["table"] for row in lake_report(keep_days)["tables"]]
        if names:
            report = tidy_report(names, keep_days=keep_days, check=check)
        else:
            report = {"check": check, "tables": []}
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
        show.raw(json_envelope(data=report, errors=failed))
    elif not report["tables"]:
        show.line("There are no tables yet.")
    else:
        _print_tidied(report)
        if failed:
            show.failed(
                "Not every table was tidied", [said.partition(": ")[::2] for said in failed]
            )
    if failed:
        sys.exit(1)


_ref_option = click.option(
    "--ref", help="Look on this branch of the catalogue. The project's own when left out."
)
_local_option = click.option(
    "--local", is_flag=True, help="Run in this process, not in a container."
)


@storage_group.command("dropped", cls=PhloCommand)
@click.option(
    "--days",
    type=click.IntRange(min=1),
    default=LOOK_BACK_DAYS,
    show_default=True,
    help="Leave out tables that were dropped longer ago.",
)
@_ref_option
@_local_option
@json_option
@only_looks
def dropped_cmd(days: int, ref: str | None, local: bool, output_json: bool) -> None:
    """List the tables that were dropped and can be brought back.

    Examples:
        phlo storage dropped --days 90
    """
    from phlo.storage.dropped import dropped_report

    if not local:
        words = ["--days", str(days), *(["--ref", ref] if ref else [])]
        if (status := _in_service("dropped", *words, output_json=output_json)) is not None:
            sys.exit(status)
    _load_project()
    try:
        rows = dropped_report(days, ref=ref)
    except PhloConfigError as exc:
        raise user_error(exc.message) from exc
    if output_json:
        show.raw(json_envelope(data={"days": days, "tables": rows}))
        return
    show.table(
        ["Table", "Dropped", "By", "Kept until", "Note"],
        [
            [
                row["table"],
                show.minute(row["dropped_at"]),
                row["dropped_by"],
                show.minute(row["kept_until"]) if row["kept_until"] else None,
                "there is a table of that name again" if row["name_taken"] else None,
            ]
            for row in rows
        ],
        empty=f"No table was dropped in the last {days} days.",
    )
    if rows:
        show.what_next([("phlo storage undrop <table>", "bring one back")])


@storage_group.command("undrop", cls=PhloCommand)
@click.argument("table")
@click.option("--as", "as_name", metavar="NAME", help="Bring it back under this name.")
@_ref_option
@_local_option
@json_option
@require_mutation_authorization("storage.undrop")
def undrop_cmd(
    table: str, as_name: str | None, ref: str | None, local: bool, output_json: bool
) -> None:
    """Bring back a table that was dropped, with its rows.

    TABLE is the name that it had, as schema.table. It comes back as it was when
    it was dropped last.

    Examples:
        phlo storage undrop raw.orders
        phlo storage undrop raw.orders --as raw.orders_before
    """
    from phlo.capabilities.interfaces import TableNameTaken
    from phlo.storage.dropped import undrop

    if not local:
        words = [table, *(["--as", as_name] if as_name else []), *(["--ref", ref] if ref else [])]
        if (status := _in_service("undrop", *words, output_json=output_json)) is not None:
            sys.exit(status)
    _load_project()
    try:
        name = undrop(table, as_name=as_name, ref=ref)
    except TableNameTaken as exc:
        other = f"{as_name or table}_before"
        raise user_error(str(exc), run=f"phlo storage undrop {table} --as {other}") from exc
    except LookupError as exc:
        raise user_error(str(exc), run="phlo storage dropped") from exc
    except PermissionError as exc:
        raise user_error(str(exc)) from exc
    except PhloConfigError as exc:
        raise user_error(exc.message) from exc
    report(f"{name} is back.", output_json=output_json, table=name)


@storage_group.command("clear", cls=PhloCommand)
@click.argument("place")
@click.option("--yes", is_flag=True, help="Delete it without asking.")
@json_option
@require_mutation_authorization("storage.clear")
def clear_cmd(place: str, yes: bool, output_json: bool) -> None:
    """Delete a removed tool's data, or what nothing on this computer uses.

    PLACE is named as `phlo storage show` names it: `leftover:NAME` for the data
    of a tool that was removed, `computer:images` for unused container images
    and `computer:build-cache` for the unused build cache. Every project on this
    computer shares the last two. It cannot be undone.

    Examples:
        phlo storage clear computer:build-cache
    """
    found = next((one for one in _places()["places"] if one["id"] == place), None)
    if found is None or not found["runs"]:
        raise user_error(f"there is nothing to delete at {place}", run="phlo storage show")
    confirm_action(f"Run `{found['runs']}`? It cannot be undone.", yes=yes, abort=True)
    # A prune asks for itself, and nobody can answer it here.
    words = shlex.split(found["runs"])
    words += ["--force"] if "prune" in words else []
    done = subprocess.run(words, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise user_error(f"{found['title']} could not be deleted", details=[done.stderr.strip()])
    if not output_json:
        show.detail(done.stdout.rstrip("\n"))
    report(f"{found['title']} deleted", output_json=output_json, place=place)
