"""``phlo migrate stack``: what it says and asks; the work is in ``stack_move``."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from phlo.cli import show
from phlo.cli.output import confirm_action, echo_json
from phlo.cli.templates.stacks import (
    STACKS,
    ProjectStack,
    current_stack,
    switch_config,
    switch_extras,
)
from phlo.config.env import resolve_project_root
from phlo.config.project_file import read_project_files
from phlo.config.transformation import active_transformation_provider
from phlo.operations.stack_checks import sql_problems
from phlo.operations.stack_move import (
    MoveRecord,
    ProjectCommands,
    StackEdit,
    StackMove,
    StackMoveError,
    moves,
    new_record,
    require_uv_project,
)


def project_stack(root: Path) -> ProjectStack:
    """The stack a project is on."""
    pyproject = root / "pyproject.toml"
    if not pyproject.is_file() or not (root / "phlo.yaml").is_file():
        raise StackMoveError(message=f"{root} is not a phlo project")
    source = current_stack(pyproject.read_text(encoding="utf-8"))
    if source is None:
        extras = ", ".join(f"phlo[{stack.name}]" for stack in STACKS.values())
        raise StackMoveError(
            message="Cannot tell which stack this project is on",
            suggestions=[f"pyproject.toml has to install exactly one of {extras}"],
        )
    return source


def _stacks(root: Path, target_name: str) -> tuple[ProjectStack, ProjectStack]:
    target = STACKS.get(target_name)
    if target is None:
        known = ", ".join(STACKS)
        raise StackMoveError(message=f"No stack named {target_name!r}. Known stacks: {known}")
    source = project_stack(root)
    if source is target:
        raise StackMoveError(message=f"This project is already on the {target.name} stack")
    return source, target


def stack_edit(root: Path, source: ProjectStack, target: ProjectStack) -> StackEdit:
    """What a move writes in the project's files."""
    from phlo.orchestrators.selection import get_active_orchestrator
    from phlo.project_settings import is_on
    from phlo.wap_offer import stack_branches

    files = read_project_files(root)
    if is_on(files.document, "wap.enabled") and not stack_branches(target):
        raise StackMoveError(
            message=(
                "This project uses write-audit-publish, which needs a catalogue with branches. "
                f"The {target.name} stack has none"
            ),
            suggestions=["Turn it off first: phlo settings set wap.enabled=false"],
        )
    pyproject = (root / "pyproject.toml").read_text(encoding="utf-8")
    try:
        settings = files.changed(
            switch_config(files.document, source, target, get_active_orchestrator().metadata.name)
        )
    except ValueError as exc:
        raise StackMoveError(message=str(exc)) from exc
    provider = active_transformation_provider(root)
    return StackEdit(
        settings=settings,
        pyproject=switch_extras(pyproject, source, target, provider=provider),
    )


def _exec_service() -> str | None:
    """The service whose container runs the assets; None when they run on this machine."""
    from phlo.orchestrators.selection import get_active_orchestrator

    return get_active_orchestrator().exec_service_name()


def _mover(root: Path, uv: str) -> tuple[StackMove, ProjectCommands]:
    commands = ProjectCommands(root, uv)
    mover = StackMove(
        root,
        commands,
        exec_service=_exec_service(),
        progress=lambda message: show.progress(f"{message}...", step=False),
    )
    return mover, commands


def run_move(
    target_name: str,
    *,
    check_only: bool,
    replace: bool,
    ignore_sql: bool,
    yes: bool,
    output_json: bool,
) -> None:
    """Check, ask, move and report."""
    root = resolve_project_root()
    source, target = _stacks(root, target_name)
    edit = stack_edit(root, source, target)
    found = sql_problems(root, read=source.dialect, write=target.dialect)
    problems = [problem.text for problem in found if problem.certain]
    doubts = [problem.text for problem in found if not problem.certain]
    if not output_json:
        _echo_list(f"SQL that the {target.name} stack reads differently:", problems)
        _echo_list("SQL to look at, because its columns' types decide:", doubts)
    if check_only:
        _report_check(source, target, problems, doubts, output_json=output_json)
        return
    if problems and not ignore_sql:
        raise StackMoveError(
            message=f"{show.count(len(problems), 'SQL problem')} to fix before moving to {target.name}",
            suggestions=[
                *(problems if output_json else []),
                "Fix them, or pass --ignore-sql when they do not matter",
            ],
        )
    _require_replace(root, target, replace=replace)
    uv = require_uv_project(root)
    mover, commands = _mover(root, uv)
    service = mover.exec_service
    # An orchestrator with a service can also run on this machine (`phlo dev`).
    local = service is not None and not commands.has_containers(service)
    if not yes:
        _confirm(source, target, here=local or service is None)
    record = new_record(
        root,
        source=source.name,
        target=target.name,
        stores=(source.capabilities["table_store"], target.capabilities["table_store"]),
    )
    mover.move(record, edit, replace=replace, local=local)
    _report_move(record, output_json=output_json)


def has_old_tables(done: list[MoveRecord], target: ProjectStack) -> bool:
    """Whether the project moved away from ``target``, which kept its tables."""
    return any(move.source == target.name and move.status == "completed" for move in done)


def _require_replace(root: Path, target: ProjectStack, *, replace: bool) -> None:
    if has_old_tables(moves(root), target) and not replace:
        raise StackMoveError(
            message=f"This project moved away from {target.name}, which still has its old tables",
            suggestions=["Pass --replace to overwrite them with the current ones"],
        )


def _confirm(source: ProjectStack, target: ProjectStack, *, here: bool) -> None:
    show.line(
        f"This moves the project from {source.name} to {target.name}. Its services stop while the "
        "tables are copied. The old tables are not changed."
    )
    if here:
        show.line("Stop `phlo dev` or `phlo worker` first, so that nothing loads meanwhile.")
    confirm_action("Move now?", abort=True)


def _echo_list(title: str, items: list[str]) -> None:
    if items:
        show.heading(title)
    for item in items:
        show.line(item, symbol="!")


def _report_check(
    source: ProjectStack,
    target: ProjectStack,
    problems: list[str],
    doubts: list[str],
    *,
    output_json: bool,
) -> None:
    if output_json:
        found = {"problems": problems, "to_look_at": doubts}
        echo_json({"source": source.name, "target": target.name, **found})
    elif not problems:
        show.answer(
            "✓",
            f"Nothing in the project's SQL stops a move to {target.name}",
            note="nothing changed",
            next=[(f"phlo migrate stack {target.name}", "move, after a check of the table store")],
        )
    if problems:
        raise SystemExit(1)


def _report_move(record: MoveRecord, *, output_json: bool) -> None:
    result: dict[str, Any] = record.result
    if output_json:
        echo_json(record.to_dict())
        return
    tables, views = result.get("tables", []), result.get("views", [])
    rows = sum(table["target_rows"] or 0 for table in tables)
    built = [view["name"] for view in views if not view["error"]]
    for view in views:
        if view["error"]:
            show.warning(f"View {view['name']} was not created: {view['error']}")
    show.done(
        f"The project now runs on {record.target}",
        [
            (
                "Tables",
                f"{show.count(len(tables), 'table')} with {rows:,} rows, copied and checked",
            ),
            # Two stacks in Docker share the record, so there is nothing new to hand over.
            ("Loads", _loads(result)),
            ("Views", show.names(built) if built else None),
            (
                "Kept",
                f"The {record.source} tables are still there, to return to until the new stack "
                "has loaded something",
            ),
        ],
        next=[("phlo status", "see its assets"), ("phlo migrate stack --undo", "go back")],
    )


def _loads(result: dict[str, Any]) -> str | None:
    new = result.get("history", {}).get("new_loads")
    return f"{new} marked as done" if new else None


def move_to_undo(done: list[MoveRecord]) -> MoveRecord | None:
    """The move that ``--undo`` takes back. One that failed was already put back by itself."""
    held = [move for move in done if move.status in {"completed", "undone"}]
    return held[-1] if held and held[-1].status == "completed" else None


def run_undo(*, yes: bool, output_json: bool) -> None:
    """Return to the stack the last completed move left."""
    root = resolve_project_root()
    record = move_to_undo(moves(root))
    if record is None:
        raise StackMoveError(message="There is no move to undo")
    mover, _commands = _mover(root, require_uv_project(root))
    confirm_action(f"Return from {record.target} to {record.source}?", yes=yes, abort=True)
    mover.undo(record)
    if output_json:
        echo_json(record.to_dict())
    else:
        show.done(f"The project is back on {record.source}")
