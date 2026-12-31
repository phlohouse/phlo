"""``phlo migrate stacks``: which stack a project is on, and what moving to each other one means."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import click

from phlo.cli import show
from phlo.cli.templates.stacks import STACKS, ProjectStack, runs_here
from phlo.config.project_file import read_project_document
from phlo.infrastructure.container_backend import select_container_backend
from phlo.operations.stack_checks import sql_problems
from phlo.operations.stack_move import MoveRecord, StackMoveError, moves, require_uv_project

_SHOWN = 20


def overview(root: Path) -> dict[str, Any]:
    """Everything someone needs to know before they move. Nothing is changed."""
    from phlo.cli.commands.migrate_stack import move_to_undo, project_stack
    from phlo.orchestrators.selection import get_active_orchestrator

    source, not_possible = None, None
    try:
        source = project_stack(root)
        require_uv_project(root)
    except StackMoveError as exc:
        not_possible = _sentences(exc)
    config = read_project_document(root) if (root / "phlo.yaml").is_file() else {}
    orchestrator = get_active_orchestrator().metadata.name
    done = moves(root)
    undoable = move_to_undo(done)
    sql: dict[str, tuple[list[str], list[str]]] = {}
    return {
        "stack": source.name if source else None,
        "not_possible": not_possible,
        "stacks": [
            {
                **_described(stack, config, orchestrator),
                **(_moving_to(root, source, stack, done, sql) if source else _UNKNOWN),
            }
            for stack in STACKS.values()
        ],
        "moves": [_past(move, can_undo=move is undoable) for move in reversed(done)][:_SHOWN],
    }


# What moving to a stack means when nobody can say where the project is now.
_UNKNOWN: dict[str, Any] = {
    "refuses": None,
    "problems": [],
    "to_look_at": [],
    "has_old_tables": False,
}


def _sentences(exc: StackMoveError) -> str:
    return " ".join(f"{part.rstrip('.')}." for part in (str(exc), *exc.suggestions))


def _described(stack: ProjectStack, config: dict[str, Any], orchestrator: str) -> dict[str, Any]:
    bucket = isinstance(config.get("object_store"), dict)
    containers = not runs_here(orchestrator, stack.name)
    return {
        "name": stack.name,
        "who": stack.who,
        "tables": stack.tables,
        "files": "Your own bucket" if bucket else stack.files,
        "answers": stack.answers,
        "branches": stack.branches,
        "containers": containers,
        "containers_run": _containers_run() if containers else None,
    }


def _containers_run() -> bool:
    try:
        return select_container_backend(cli_backend=None, config_backend=None).check_available()[0]
    except click.ClickException:
        return False


def _moving_to(
    root: Path,
    source: ProjectStack,
    target: ProjectStack,
    done: list[MoveRecord],
    sql: dict[str, tuple[list[str], list[str]]],
) -> dict[str, Any]:
    from phlo.cli.commands.migrate_stack import has_old_tables, stack_edit

    if source is target:
        return _UNKNOWN
    refuses = None
    try:
        stack_edit(root, source, target)
    except StackMoveError as exc:
        refuses = _sentences(exc)
    if target.dialect not in sql:
        found = sql_problems(root, read=source.dialect, write=target.dialect)
        sql[target.dialect] = (
            [problem.text for problem in found if problem.certain],
            [problem.text for problem in found if not problem.certain],
        )
    problems, doubts = sql[target.dialect]
    return {
        "refuses": refuses,
        "problems": problems,
        "to_look_at": doubts,
        "has_old_tables": has_old_tables(done, target),
    }


def _past(move: MoveRecord, *, can_undo: bool) -> dict[str, Any]:
    tables = move.result.get("tables", [])
    return {
        "id": move.id,
        "source": move.source,
        "target": move.target,
        # One that was cut off never came to say how it ended.
        "state": move.status,
        "started_at": datetime.strptime(move.id, "%Y%m%dT%H%M%S%fZ")
        .replace(tzinfo=UTC)
        .isoformat(),
        "finished_at": move.finished_at,
        "error": move.error,
        "tables": len(tables),
        "rows": sum(table.get("target_rows") or 0 for table in tables),
        "views_not_made": [
            view["name"] for view in move.result.get("views", []) if view.get("error")
        ],
        # Only until the new stack loads something, which is looked at when someone goes back.
        "can_undo": can_undo,
    }


def describe(found: dict[str, Any]) -> None:
    """Print the overview for someone who reads it in a terminal."""
    if found["stack"]:
        show.heading(f"This project is a {found['stack']}")
    else:
        show.heading("Nobody can tell which stack this project is on")
    if found["not_possible"]:
        show.line(f"It cannot move now: {found['not_possible']}", symbol="!")
    for stack in found["stacks"]:
        show.line()
        show.heading(stack["name"], "here" if stack["name"] == found["stack"] else None)
        problems = len(stack["problems"] or ())
        show.facts(
            [
                ("For", stack["who"]),
                ("Tables", stack["tables"]),
                ("Files", stack["files"]),
                ("SQL", stack["answers"]),
                ("Containers", "yes" if stack["containers"] else "none"),
                ("Cannot", stack["refuses"]),
                ("To change", f"{show.count(problems, 'piece')} of SQL" if problems else None),
                (
                    "Old tables",
                    "Still there. A move replaces them" if stack["has_old_tables"] else None,
                ),
            ]
        )
    show.what_next([("phlo migrate stack NAME --check", "see what stops a move")])
