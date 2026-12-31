"""``phlo try``: run a changed model on a private copy of the lakehouse and see what differs.

``run`` builds the model and everything downstream on a copy and compares the
result with the live tables. ``list``, ``inspect`` and ``discard`` manage the
tries that still exist. Every command runs in the active orchestrator's
service container by default, where the lakehouse is reachable; ``--local`` runs it
in this process.

Wired into the phlo CLI command tree by src/phlo/cli/main.py.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import click

from phlo.cli import show
from phlo.cli.authorization_wrappers import require_mutation_authorization
from phlo.cli.contract import PhloCommand, PhloGroup
from phlo.cli.output import confirm_action, json_envelope, only_looks, user_error
from phlo.cli.starts_runs import starts_runs

if TYPE_CHECKING:
    from phlo.tries.compare import TableComparison
    from phlo.tries.plan import TryPlan
    from phlo.tries.records import TryRecord

_SAMPLE_COLUMNS = 3
_SAMPLE_ROWS = 3
_VALUE_WIDTH = 40


@click.group("try", cls=PhloGroup)
def try_group() -> None:
    """Try a changed model on a private copy of the lakehouse and see what differs."""


def _local_option(command: Callable[..., Any]) -> Callable[..., Any]:
    return click.option(
        "--local", is_flag=True, help="Run in this process instead of the orchestrator container."
    )(command)


def _json_option(command: Callable[..., Any]) -> Callable[..., Any]:
    return click.option(
        "--json", "output_json", is_flag=True, help="Emit a structured command result."
    )(command)


def _dispatch(child: list[str], local: bool, output_json: bool, run: Callable[[], int]) -> None:
    """Run in the orchestrator's container, or here with --local or without a stack."""
    from phlo.cli.commands.exports import run_in_orchestrator

    command = ["phlo", "try", *child, "--local", *(["--json"] if output_json else [])]
    status = None if local else run_in_orchestrator(command)
    if status is None:
        status = run()
    if status:
        sys.exit(status)


def _discover() -> None:
    from phlo.application.discovery import discover_capabilities

    discover_capabilities()


# -- Rendering -------------------------------------------------------------


def _count(value: int | None) -> str:
    return "-" if value is None else f"{value:,}"


def _value(value: Any) -> str:
    if value is None:
        text = "null"
    elif isinstance(value, float):
        # Without the noise of float sums; --json has the stored value.
        text = f"{value:.12g}"
    else:
        text = str(value)
    return text if len(text) <= _VALUE_WIDTH else text[: _VALUE_WIDTH - 3] + "..."


def _runs(record: TryRecord) -> None:
    states = {
        "success": ("✓", ""),
        "failed": ("✗", "failed"),
        "skipped": ("·", "not run"),
    }
    width = max((len(asset["key"]) for asset in record.assets), default=0)
    for asset in record.assets:
        symbol, word = states[asset["status"]]
        took = asset["duration_seconds"]
        if took is not None and asset["status"] == "success":
            word = show.seconds(took)
        name = f"{asset['key']:<{width}}" if word else asset["key"]
        show.line(name, symbol=symbol, aside=word)
        why = asset["error"].strip().splitlines() if asset["error"] else []
        if named := asset.get("instead"):
            why.append(f"Did you mean {named['use']} instead of {named['column']}?")
        unsaid = [name for name in asset["failed_checks"] if name not in (asset["error"] or "")]
        why.extend(f"test failed: {check}" for check in unsaid)
        for part in why:
            show.line(f"      {part}")


def _counts(comparisons: list[TableComparison]) -> None:
    show.table(
        ("Table", "Rows before", "Rows after", "Added", "Removed", "Changed"),
        [
            (
                item.table,
                *(
                    _count(value)
                    for value in (
                        item.rows_before,
                        item.rows_after,
                        item.added,
                        item.removed,
                        item.changed,
                    )
                ),
            )
            for item in comparisons
        ],
    )
    lines: list[str] = []
    for item in comparisons:
        notes = [f"new column {name}" for name in item.columns_added]
        notes += [f"column {name} is gone" for name in item.columns_removed]
        notes += [
            f"{name} is now {new} (was {old})" for name, (old, new) in item.columns_retyped.items()
        ]
        if notes:
            lines.extend(["", *(f"  {item.table}: {note}" for note in notes)])
    # The same thing is often true of several tables, so say it once.
    tables_by_note: dict[str, list[str]] = {}
    for item in comparisons:
        if item.note and not item.same:
            tables_by_note.setdefault(item.note, []).append(item.table)
    for note, tables in tables_by_note.items():
        lines.extend(["", f"  {', '.join(tables)}: {note}"])
    for line in lines:
        show.line(line)


def _samples(
    comparisons: list[TableComparison], samples: dict[str, Any], *, every_row: bool
) -> list[str]:
    lines: list[str] = []
    for item in comparisons:
        found = samples.get(item.table)
        if not found:
            continue
        if found.get("note"):
            lines.extend(["", f"  {item.table}: {found['note']}"])
        if item.changed and item.key:
            lines.extend(["", f"  {item.table}, matched on {', '.join(item.key)}"])
            columns = sorted(item.changed_columns.items(), key=lambda pair: (-pair[1], pair[0]))
            for column, count in columns[: None if every_row else _SAMPLE_COLUMNS]:
                lines.append(
                    f"    {column}   {_count(count)} of {_count(item.rows_after)} rows changed"
                )
                shown = [row for row in found["changed"] if column in row["changes"]]
                for row in shown[: None if every_row else _SAMPLE_ROWS]:
                    old, new = row["changes"][column]
                    key = ", ".join(_value(part) for part in row["key"].values())
                    lines.append(f"      {key}   {_value(old)}  ->  {_value(new)}")
        if every_row or not item.key:
            for kind in ("added", "removed"):
                if found[kind]:
                    lines.extend(["", f"  {item.table}, some rows {kind}"])
                    for row in found[kind][: None if every_row else _SAMPLE_ROWS]:
                        cells = (f"{name}={_value(value)}" for name, value in row.items())
                        lines.append("    " + ", ".join(cells))
    return lines


def _report(record: TryRecord, samples: dict[str, Any], *, every_row: bool = False) -> None:
    show.line()
    _runs(record)
    if record.comparisons:
        show.line()
        _counts(record.comparisons)
        for line in _samples(record.comparisons, samples, every_row=every_row):
            show.line(line)
    show.line()
    for warning in record.warnings:
        show.warning(warning)
    if record.warnings:
        show.line()
    days = max(0, (record.expires_at - datetime.now(UTC)).days + 1)
    facts = [
        ("Built for", record.partition),
        (
            "Left out",
            f"{show.names(record.not_run)}, because a try only builds models"
            if record.not_run
            else None,
        ),
        ("Kept for", show.count(days, "more day")),
    ]
    commands = [
        (f"phlo try inspect {record.name}", "see it again"),
        (f"phlo try discard {record.name}", "delete it"),
    ]
    if record.status != "success":
        show.failed(
            "\n".join(["The try did not build every model", *(record.error or "").splitlines()]),
            facts,
            next=commands,
        )
    elif record.comparisons and all(item.same for item in record.comparisons):
        show.done("Nothing differs from the live tables", facts, next=commands)
    else:
        show.done(f"Built {record.model} on a copy", facts, next=commands)


def _emit(record: TryRecord, samples: dict[str, Any], output_json: bool, **options: Any) -> int:
    failed = record.status != "success"
    if output_json:
        from phlo.orchestrators.results import json_safe

        errors = [asset["error"] for asset in record.assets if asset["error"]]
        errors += [
            f"{asset['key']}: test failed: {check}"
            for asset in record.assets
            for check in asset["failed_checks"]
        ]
        errors += [record.error] if record.error else []
        show.raw(
            json_envelope(
                data={"try": record.to_dict(), "samples": json_safe(samples)},
                warnings=record.warnings,
                status="error" if failed else "success",
                errors=(errors or ["a model did not build"]) if failed else None,
                reason_code="try_failed" if failed else None,
            )
        )
    else:
        _report(record, samples, **options)
    return 1 if failed else 0


# -- Commands --------------------------------------------------------------


def _run_change(change_id: str, options: list[str]) -> int:
    """Run the same try in a copy of the project that has the change in it."""
    from phlo.changes import copy_of_project, records, words
    from phlo.config.env import resolve_project_root

    root = Path(resolve_project_root(None)).resolve()
    change = records.get(root, change_id)
    models = words.models_to_build(change)
    if not models:
        raise user_error(
            f"{change.id} only says something about tables, so there is nothing to try"
        )
    held = f"{change.id}@{change.digest}"
    with copy_of_project.with_change(root, change) as copy:
        # A process of its own, because this one has read the real files.
        return subprocess.run(
            [sys.executable, "-m", "phlo", "try", "run", *models, "--local", "--holds", held]
            + options,
            cwd=copy,
            env=copy_of_project.environment(root, copy, os.environ),
            check=False,
        ).returncode


def _run_local(
    models: tuple[str, ...],
    partition: str | None,
    key: tuple[str, ...],
    output_json: bool,
    *,
    held: str | None = None,
    dry_run: bool = False,
) -> int:
    from phlo.capabilities.registry import get_capability_registry
    from phlo.orchestrators.selection import get_active_orchestrator
    from phlo.tries.plan import plan_try
    from phlo.tries.session import run_try, sample_try

    _discover()
    get_active_orchestrator().load_user_pipelines()
    assets = get_capability_registry().list("asset")
    plan = plan_try(assets, *models)
    if dry_run:
        return _say_plan(plan, output_json)
    downstream = len(plan.assets) - len(plan.models)
    others = f" and {show.count(downstream, 'model')} downstream" if downstream else ""
    change, _, digest = (held or "").partition("@")
    with show.working(f"Trying {', '.join(plan.models)}{others} on a copy"):
        show.meanwhile("Building", partition or "")
        record = run_try(
            plan,
            assets,
            partition=partition,
            key=key,
            change=(change, digest) if held else None,
            say=show.meanwhile,
        )
        samples = sample_try(record)
    return _emit(record, samples, output_json)


def _say_plan(plan: TryPlan, output_json: bool) -> int:
    if output_json:
        show.raw(
            json_envelope(
                data={
                    "models": list(plan.models),
                    "assets": plan.keys,
                    "left_out": list(plan.not_run),
                }
            )
        )
        return 0
    show.heading("A try would build")
    for key in plan.keys:
        show.line(f"  {key}")
    if plan.not_run:
        show.note(f"It would leave out {show.names(plan.not_run)}.")
    return 0


@try_group.command("run", cls=PhloCommand)
@click.argument("models", metavar="[MODEL]...", nargs=-1)
@click.option(
    "--partition", help="Partition to build (default: the latest complete day of a daily model)."
)
@click.option(
    "--key",
    multiple=True,
    metavar="COLUMN",
    help="Column that identifies a row of MODEL (repeatable). Default: its unique key or test.",
)
@click.option(
    "--change",
    metavar="CHANGE",
    help="Try all of a change made in Observatory, without writing it to the project's files.",
)
@click.option("--dry-run", is_flag=True, help="Only name what would be built.")
@click.option("--holds", hidden=True, help="The change these files hold, and its digest.")
@_local_option
@_json_option
@require_mutation_authorization("try.run")
@starts_runs
def run_cmd(
    models: tuple[str, ...],
    partition: str | None,
    key: tuple[str, ...],
    change: str | None,
    dry_run: bool,
    holds: str | None,
    local: bool,
    output_json: bool = False,
) -> None:
    """Build MODEL and everything downstream on a copy, and compare with the live tables.

    The live tables are never written. The copy costs no extra storage beyond
    what the models write, and is kept for 7 days so you can look again.
    A try never goes live: when you like the result, run the model as usual.

    \b
    Examples:
      phlo try run orders_clean
      phlo try run orders_clean --partition 2026-12-21
      phlo try run daily_revenue --key day --key country
      phlo try run --change orders_clean-1
    """
    if bool(models) == bool(change):
        raise click.UsageError("Name the models to try, or a change with --change.")
    if key and len(models) != 1:
        raise click.UsageError("--key is about one model, so name just that one.")
    options = ["--partition", partition] if partition else []
    for column in key:
        options += ["--key", column]
    options += ["--dry-run"] if dry_run else []

    def run() -> int:
        if change:
            return _run_change(change, [*options, *(["--json"] if output_json else [])])
        return _run_local(models, partition, key, output_json, held=holds, dry_run=dry_run)

    child = ["run", *models, *options, *(["--change", change] if change else [])]
    _dispatch(child, local, output_json, run)


def _list_local(output_json: bool) -> int:
    from phlo.tries.records import list_records

    records = list_records()
    if output_json:
        show.raw(json_envelope(data={"tries": [record.to_dict() for record in records]}))
        return 0
    if not records:
        show.line("There are no tries.")
        show.what_next([("phlo try run MODEL", "start one")])
        return 0
    show.table(
        ("Try", "Result", "Partition", "Tables that differ", "Made", "Kept until"),
        [
            (
                record.name,
                {"success": "ok"}.get(record.status, record.status),
                record.partition,
                f"{sum(1 for item in record.comparisons if not item.same)}"
                f" of {len(record.comparisons)}",
                show.minute(record.created_at),
                f"{record.expires_at:%Y-%m-%d}",
            )
            for record in records
        ],
    )
    return 0


@try_group.command("list", cls=PhloCommand)
@_json_option
@only_looks
def list_cmd(output_json: bool = False) -> None:
    """List the tries that still exist, newest first."""
    # The records are files in the project, so no service is needed.
    _list_local(output_json)


def _inspect_local(name: str, table: str | None, rows: int, output_json: bool) -> int:
    from phlo.tries.records import read_record
    from phlo.tries.session import sample_try

    _discover()
    record = read_record(name)
    if table is not None:
        matches = [
            item
            for item in record.comparisons
            if table in (item.table, item.table.split(".", 1)[-1])
        ]
        if not matches:
            known = ", ".join(item.table for item in record.comparisons) or "none"
            raise user_error(
                f"Try {name} compared no table called {table!r}",
                details=[f"Compared tables: {known}"],
            )
        record.comparisons = matches
        record.warnings = []
    samples = sample_try(record, limit=rows)
    return _emit(record, samples, output_json, every_row=table is not None)


@try_group.command("inspect", cls=PhloCommand)
@click.argument("name")
@click.option("--table", help="Show one table, with sample rows.")
@click.option(
    "--rows",
    type=click.IntRange(1, 100),
    default=5,
    show_default=True,
    help="Sample rows of each kind to read.",
)
@_local_option
@_json_option
@only_looks
def inspect_cmd(
    name: str, table: str | None, rows: int, local: bool, output_json: bool = False
) -> None:
    """Show a try's comparison again; --table adds sample rows for one table.

    \b
    Examples:
      phlo try inspect orders_clean-1
      phlo try inspect orders_clean-1 --table daily_revenue --rows 20
    """
    child = ["inspect", name, *(["--table", table] if table else []), "--rows", str(rows)]
    _dispatch(child, local, output_json, lambda: _inspect_local(name, table, rows, output_json))


def _discard_local(name: str | None, output_json: bool) -> int:
    from phlo.tries.records import list_records, read_record
    from phlo.tries.session import discard_try

    _discover()
    records = [read_record(name)] if name else list_records()
    for record in records:
        discard_try(record)
    if output_json:
        discarded = name or [record.name for record in records]
        show.raw(json_envelope(data={"discarded": discarded}))
    elif records:
        show.done(f"Discarded {show.names(record.name for record in records)}")
    else:
        show.line("There are no tries.")
    return 0


@try_group.command("discard", cls=PhloCommand)
@click.argument("name", required=False)
@click.option("--all", "every", is_flag=True, help="Delete every try.")
@click.option("--yes", "-y", is_flag=True, help="Discard without asking.")
@_local_option
@_json_option
@require_mutation_authorization("try.discard")
def discard_cmd(
    name: str | None, every: bool, yes: bool, local: bool, output_json: bool = False
) -> None:
    """Delete a try before its 7 days are up. The live tables are not touched.

    \b
    Examples:
      phlo try discard orders_clean-1
      phlo try discard --all
    """
    if every == bool(name):
        raise click.UsageError("Give the name of one try, or --all.")
    what = name or "every try"
    if not yes and not output_json:
        show.line(
            f"This deletes {what}: its copy of the lakehouse and what it built there.", err=True
        )
    confirm_action(f"Discard {what}?", yes=yes, abort=True)
    _dispatch(
        ["discard", name or "--all", "--yes"],
        local,
        output_json,
        lambda: _discard_local(name, output_json),
    )
