"""Models that use the ``ai_`` functions: what the model says goes into their SQL before a run.

The engine does not know these functions. phlo asks the engine which SQL it
would run, reads the texts, and runs the engine in a copy of the workspace where
each such model has its answers in it. The engine's memory is the project's own,
so an incremental model goes on from where it was, and a model whose texts and
answers are the same as last time has not changed.
"""

from __future__ import annotations

import shutil
import tempfile
from collections import Counter
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import sqlglot
from phlo.ai_functions.calls import mentions_a_function
from phlo.exceptions import PhloConfigError
from sqlglot import exp

from phlo_transform.binary import run_json
from phlo_transform.private_runs import copy_inputs
from phlo_transform.workspace import TransformWorkspace, WorkspaceModel, reported_errors

if TYPE_CHECKING:
    from collections.abc import Generator, Iterable, Mapping

    from phlo.ai_functions.in_models import ModelTexts

    from phlo_transform.settings import TransformSettings

# How a model is built when its rows stay as they are until the next run.
_SAVED = frozenset({"table", "incremental"})


def uses_ai_functions(workspace: TransformWorkspace, model: WorkspaceModel) -> bool:
    """Whether the SQL of ``model`` may have one of the functions in it."""
    return model.path is not None and mentions_a_function(_written(workspace, model))


def _written(workspace: TransformWorkspace, model: WorkspaceModel) -> str:
    try:
        return (workspace.root / str(model.path)).read_text(encoding="utf-8")
    except OSError:
        return ""


def reads_answers(workspace: TransformWorkspace, names: Iterable[str]) -> bool:
    """Whether one of ``names``, or something that it reads, uses one of the functions."""
    waiting, seen = list(names), set[str]()
    while waiting:
        if (name := waiting.pop()) in seen or (model := workspace.model(name)) is None:
            continue
        if uses_ai_functions(workspace, model):
            return True
        seen.add(name)
        waiting.extend(model.depends_on)
    return False


def answer_stages(workspace: TransformWorkspace, names: Iterable[str]) -> list[list[str]]:
    """``names`` in parts to run one after the other.

    What a model reads has to be built before phlo can read its texts.
    """
    chosen = set(names)
    asking = {
        model.name
        for model in workspace.models
        if model.name in chosen and uses_ai_functions(workspace, model)
    }
    depends_on = {model.name: model.depends_on for model in workspace.models}
    stage: dict[str, int] = {}

    def of(name: str) -> int:
        # Also through a model that is not chosen, such as a view that is there already.
        if name not in stage:
            before = max((of(parent) for parent in depends_on.get(name, ())), default=-1)
            built_before = _reaches(name, chosen, depends_on)
            stage[name] = max(before, 0) + (name in asking and built_before)
        return stage[name]

    parts: dict[int, list[str]] = {}
    for name in sorted(chosen):
        parts.setdefault(of(name), []).append(name)
    return [parts[number] for number in sorted(parts)]


def _reaches(name: str, chosen: set[str], depends_on: Mapping[str, tuple[str, ...]]) -> bool:
    """Whether ``name`` reads something of ``chosen``, directly or through others."""
    waiting, seen = list(depends_on.get(name, ())), set[str]()
    while waiting:
        parent = waiting.pop()
        if parent in chosen:
            return True
        if parent not in seen:
            seen.add(parent)
            waiting.extend(depends_on.get(parent, ()))
    return False


def planned_models(
    workspace: TransformWorkspace,
    args: list[str],
    *,
    settings: TransformSettings,
    environment: Mapping[str, str | None],
) -> list[dict[str, Any]]:
    """What a run with ``args`` would do, a record for each model."""
    payload, invocation = run_json(
        workspace.binary,
        ["plan", *args],
        settings=settings,
        root=workspace.root,
        environment=environment,
    )
    if payload is None or not invocation.ok or payload.get("blocked"):
        found = (
            reported_errors(payload or {})
            or ((invocation.stderr or invocation.stdout).strip().splitlines()[-1:])
        )
        raise PhloConfigError(
            message="Nothing was built, because the transform workspace has errors: "
            + ("; ".join(found[:5]) or "the engine did not name them"),
            suggestions=["See them all: phlo transform plan"],
        )
    return [item for item in payload.get("models") or () if isinstance(item, dict)]


def runs_with_answers(
    workspace: TransformWorkspace,
    args: list[str],
    adapter: list[str],
    texts: ModelTexts,
    *,
    settings: TransformSettings,
    environment: Mapping[str, str | None],
    partition_key: str | None = None,
) -> Generator[tuple[TransformWorkspace, list[str]]]:
    """The runs of the engine that together do what one with ``args`` would.

    That is one for each part that reads what an earlier one builds: a workspace that has
    the answers in it, and the arguments. Run the engine before you ask for the next.
    """

    def plan(given: list[str]) -> list[dict[str, Any]]:
        return planned_models(workspace, given, settings=settings, environment=environment)

    planned = {str(item["id"]): item for item in plan([*args, *adapter])}
    # What the run only builds because something else needs it.
    also = {name for name, item in planned.items() if item.get("membership") == "dependency"}
    building = {name for name, item in planned.items() if item.get("action") == "build"}
    parts = answer_stages(workspace, building | (planned.keys() - also))
    runs: list[tuple[list[str], list[str]]] = []
    for part in parts:
        # The engine builds them by itself, but not before phlo reads the texts of a later part.
        if part is not parts[-1] and (needed := [name for name in part if name in also]):
            runs.append((_without(args, "--full-refresh", "--force", "--partition-key"), needed))
        if chosen := [name for name in part if name not in also]:
            runs.append((_without(args), chosen))
    for start, names in runs or [(args, [])]:
        given = [*start, *(arg for name in names for arg in ("--select", name)), *adapter]
        # Planned again: the names of the tables can change once they are built.
        with with_model_answers(
            workspace,
            plan(given),
            texts,
            dialect=adapter[adapter.index("--adapter") + 1],
            partition_key=partition_key,
        ) as answered:
            yield answered, given


def _without(args: list[str], *more: str) -> list[str]:
    """``args`` without what chooses the models, and without ``more``."""
    kept: list[str] = []
    given = iter(args)
    for arg in given:
        if arg in {"--select", "--exclude"} or (arg in more and arg == "--partition-key"):
            next(given)
        elif arg not in {"--upstream", "--downstream", *more}:
            kept.append(arg)
    return kept


def one_report(reports: list[dict[str, Any]]) -> dict[str, Any]:
    """The reports of the parts of a run, as one.

    A later part names what it reads again, as skipped, and tests that again. The first
    word on a model and the last on a test are the ones that count.
    """
    whole = dict(reports[-1])
    for name, key in (("seeds", "seed"), ("models", "model"), ("tests", "test")):
        found: dict[str, Any] = {}
        for report in reports:
            for item in report.get(name) or ():
                known = str(item.get(key) or item)
                found[known] = item if name == "tests" else found.get(known, item)
        whole[name] = list(found.values())
    whole["events"] = [event for report in reports for event in report.get("events") or ()]
    whole["started_at"] = reports[0].get("started_at")
    said = Counter(str(item["status"]) for item in (*whole["models"], *whole["tests"]))
    whole["counts"] = {name: said[name] for name in whole.get("counts") or said}
    return whole


@contextmanager
def with_model_answers(
    workspace: TransformWorkspace,
    planned: Iterable[Mapping[str, Any]],
    texts: ModelTexts,
    *,
    dialect: str,
    partition_key: str | None = None,
) -> Generator[TransformWorkspace]:
    """``workspace`` as a copy in which the ``planned`` models have their answers."""
    answered: dict[str, str] = {}
    planned = list(planned)
    built_first = {str(item.get("id")) for item in planned if item.get("action") == "build"}
    for item in planned:
        model = workspace.model(str(item.get("id")))
        if model is None or not uses_ai_functions(workspace, model):
            continue
        if model.materialization not in _SAVED:
            raise PhloConfigError(
                message=f"{model.name} uses ai_ functions, and is not saved as a table. "
                "It would have no answers for rows that come later",
                suggestions=["Put this line at the top of the model: -- @table"],
            )
        if item.get("action") != "build":
            continue
        parents = built_first.intersection(model.depends_on)
        if parents and not texts.asks:
            names = " and ".join(sorted(parents))
            texts.say(f"{model.name}: phlo counts the new texts after it builds {names}.")
            continue
        written = _written(workspace, model)
        compiled = str(item.get("compiled_sql") or "")
        chosen = item.get("membership") != "dependency"
        if partition_key and model.partition_column and chosen:
            compiled = only_day(compiled, model.partition_column, partition_key, dialect)
        sql = texts.answered(model.name, compiled, written, dialect=dialect)
        answered[str(model.path)] = f"{_directives(written)}{sql}\n"
    if not answered:
        yield workspace
        return
    root = Path(tempfile.mkdtemp(prefix="phlo-transform-answers-"))
    try:
        copy_inputs(workspace.root, root)
        # What the engine built before, and what it notes about this run, stay in one place.
        kept = workspace.root / ".phlo"
        kept.mkdir(exist_ok=True)
        (root / ".phlo").symlink_to(kept.resolve(), target_is_directory=True)
        for path, sql in answered.items():
            (root / path).write_text(sql, encoding="utf-8")
        yield replace(workspace, root=root)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def _directives(sql: str) -> str:
    """The lines of a model that tell the engine how to build it (``-- @key id``)."""
    lines = (line.strip() for line in sql.splitlines())
    return "".join(f"{line}\n" for line in lines if line.startswith("--") and "@" in line)


def only_day(sql: str, column: str, day: str, dialect: str) -> str:
    """``sql`` for the rows of one day, where that can be said inside of it.

    The engine leaves out the rows of other days after the query. Without this, the
    model would be asked about their texts first. Other queries stay as they are.
    """
    query = sqlglot.parse_one(sql, read=dialect)
    if not isinstance(query, exp.Select) or any(
        query.args.get(part) for part in ("group", "having", "distinct", "qualify", "limit")
    ):
        return sql
    found = next((item for item in query.expressions if item.output_name == column), None)
    if found is None or next(found.find_all(exp.AggFunc, exp.Window, exp.Subquery), None):
        return sql
    if any(query.find_all(exp.Window)):
        return sql
    value = found.unalias().copy()
    is_day = exp.EQ(
        this=exp.cast(value, "date"), expression=exp.cast(exp.Literal.string(day), "date")
    )
    return query.where(is_day).sql(dialect=dialect)


__all__ = [
    "answer_stages",
    "one_report",
    "only_day",
    "planned_models",
    "reads_answers",
    "runs_with_answers",
    "uses_ai_functions",
    "with_model_answers",
]
