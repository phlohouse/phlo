"""One run, told in order: what it loaded, how far it got, why it stopped, and every line it wrote."""

from __future__ import annotations

import asyncio
import statistics
from collections import Counter
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Literal

from anyio.to_thread import run_sync
from fastapi import APIRouter, Query, Request
from phlo.domains import NO_DOMAIN
from phlo.runs import journal, why
from phlo.runs.causes import Reason, reason_for
from phlo.runs.index import TableResult
from phlo.runs.lines import Line, tree_lines
from phlo.runs.tree import RunTree, Step, build_run_tree
from pydantic import AwareDatetime, Field

from phlo_api.activity import (
    LISTED_TABLES,
    STATES,
    USUAL_AT_LEAST,
    USUAL_RUNS,
    ActivityRun,
    AssetKind,
    ReasonKind,
    SeenRun,
    Table,
    count_files,
    domain_order,
    history,
    inventory,
    is_gone,
    journal_root,
    moment_of,
    orchestrator_reason,
)
from phlo_api.api import v1_jobs
from phlo_api.api.v1 import _target
from phlo_api.api.v1_jobs import Run
from phlo_api.run_history import TERMINAL, journal_index
from phlo_api.v1_contract import Environment, WireModel

router = APIRouter(tags=["v1 activity"])


class RunStage(WireModel):
    """One stage of a table's load: reading, checking, writing."""

    name: str
    state: Literal["worked", "failed", "running", "not_run"]
    duration_seconds: float | None = Field(default=None, ge=0)


TableOutcome = Literal["worked", "failed", "held", "running", "waiting", "cancelled"]
_PARTS: Mapping[str, TableOutcome] = {"ok": "worked", "failed": "failed", "cancelled": "cancelled"}
_NOT_TRIED: Mapping[str, TableOutcome] = {"SUCCESS": "worked", "CANCELED": "cancelled"}


class RunTable(WireModel):
    asset_id: str
    # False when it was deleted since, or got another name.
    in_project: bool
    kind: AssetKind
    domain: str
    state: TableOutcome
    duration_seconds: float | None = Field(default=None, ge=0)
    attempts: int = Field(ge=0)
    stages: list[RunStage]
    reason: str | None = None
    # When it was built or failed, which is the order that things went in.
    finished_at: AwareDatetime | None = None
    # How many rows it wrote, where the load said so, and how its checks went.
    rows: int | None = Field(default=None, ge=0)
    checks_passed: int = Field(default=0, ge=0)
    checks_failed: int = Field(default=0, ge=0)


class RunReason(WireModel):
    id: str
    kind: ReasonKind
    title: str
    detail: str
    subject: str | None
    error_type: str | None
    file: str | None
    line: int | None
    stage: str | None
    attempts: int = Field(ge=1)


class PartOf(WireModel):
    """A load of many days, or other partitions, that a run belongs to."""

    backfill_id: str
    total: int | None = Field(ge=1)
    # The orchestrator can only cancel all of it, and not this run by itself.
    ends_together: bool


class RunStory(WireModel):
    """One run: what it was for, how far it got, and why it stopped."""

    env: Environment
    run: ActivityRun
    # The backfill that it is one run of.
    part_of: PartOf | None
    # The orchestrator's own word for the state, which cancelling asks for.
    status: v1_jobs.RunStatus
    launched_by: str | None
    tags: dict[str, str]
    tables: list[RunTable]
    reason: RunReason | None
    # Guesses, kept apart from the recorded reason above.
    probably: list[str]
    effect: list[str]
    failing_since: AwareDatetime | None
    last_worked_at: AwareDatetime | None
    usual_seconds: float | None = Field(default=None, ge=0)
    # False when the run left nothing in the journal: no lines, stages or guesses.
    recorded: bool


class RunLine(WireModel):
    number: int = Field(ge=1)
    at: AwareDatetime
    level: Literal["debug", "info", "warning", "error"]
    source: str
    stage: str | None
    text: str
    detail: str | None


class RunLines(WireModel):
    """A stretch of a run's log.

    A line's number is its place in the whole log, whichever lines are asked
    for. The counts leave out debug lines unless those are asked for too.
    """

    env: Environment
    run_id: str
    finished: bool
    total: int = Field(ge=0)
    errors: int = Field(ge=0)
    warnings: int = Field(ge=0)
    matching: int = Field(ge=0)
    first_error: int | None = Field(default=None, ge=1)
    # How many of the matching lines come before and after these.
    earlier: int = Field(ge=0)
    later: int = Field(ge=0)
    items: list[RunLine]


def _seconds(milliseconds: float | None) -> float | None:
    return milliseconds / 1000 if milliseconds is not None else None


def _stages(step: Step | None, doing: str | None) -> list[RunStage]:
    if step is None:
        return []
    last = step.last.node
    found = [
        RunStage(
            name=node.label,
            state="failed" if node.failed else "worked",
            duration_seconds=_seconds(node.duration_ms),
        )
        for node in last.children
        if node.kind == "stage"
    ]
    planned = next(
        (
            node.attributes["plan"]
            for node in last.children
            if node.kind == "stage" and isinstance(node.attributes.get("plan"), list)
        ),
        [],
    )
    reached = {stage.name for stage in found}
    return found + [
        RunStage(name=str(name), state="running" if name == doing else "not_run")
        for name in planned
        if str(name) not in reached
    ]


def _run_tables(
    known: Mapping[str, Table], run: Run, tree: RunTree, results: Mapping[str, TableResult]
) -> list[RunTable]:
    """Every table of a run, those that failed first."""
    selected = ["/".join(path) for path in run.selected_assets]
    parts = {
        asset: part
        for step in tree.steps
        for asset in step.assets
        # A step of a job that builds no table goes by its own name.
        if asset in tree.assets and (part := step.about(asset)) is not None
    }
    begun = {note.step for note in tree.open_work()}
    over = run.status in TERMINAL
    doing = next((n.name for n in reversed(tree.open_work()) if n.kind == "stage"), None)
    found = []
    for asset in dict.fromkeys([*parts, *selected]):
        part = parts.get(asset)
        if not over and asset in begun:
            # It did not work before, and phlo tries it once more.
            part = None
        state: TableOutcome
        if part is not None:
            state = _PARTS[part.status]
        elif over:
            state = _NOT_TRIED.get(run.status, "held")
        else:
            state = "running" if asset in begun else "waiting"
        cause = tree.only({asset}).cause(asset) if state == "failed" else None
        result = results.get(asset)
        found.append(
            RunTable(
                asset_id=asset,
                in_project=not is_gone(known, run, asset),
                kind=known[asset].kind if asset in known else "table",
                domain=known[asset].domain if asset in known else NO_DOMAIN,
                state=state,
                duration_seconds=_seconds(part.last.node.duration_ms) if part else None,
                attempts=len(part.attempts) if part else 0,
                stages=_stages(part, doing),
                reason=reason_for(cause, [asset]).title if cause is not None else None,
                finished_at=moment_of(part.last.node.at) if part else None,
                rows=result.rows if result else None,
                checks_passed=result.checks_passed if result else 0,
                checks_failed=result.checks_failed if result else 0,
            )
        )
    order = ["failed", "held", "running", "waiting", "cancelled", "worked"]
    return sorted(found, key=lambda table: (order.index(table.state), table.asset_id))


def _read_story(
    root: Path | None, run_id: str
) -> tuple[RunTree, why.Answer | None, Mapping[str, TableResult]]:
    if root is None:
        return build_run_tree(run_id, []), None, {}
    index = journal_index(root)
    records = index.runs(datetime.now(UTC) - timedelta(days=journal.DEFAULT_RETENTION_DAYS))
    record = records.get(run_id)
    results = {table.asset: table for table in record.tables} if record else {}
    tree = build_run_tree(run_id, index.events(run_id))
    if not tree.failed:
        return tree, None, results
    failed = next((step.failed_asset for step in tree.steps if step.failed), None)
    return tree, why.explain(root, journal.RunSummary(run_id=run_id), failed), results


@router.get("/runs/{run_id}/story", response_model=RunStory)
async def v1_run_story(request: Request, run_id: str, env: Environment = Query()) -> RunStory:
    """What one run did, table by table and stage by stage, and why it stopped."""
    allowed = frozenset({"env"})
    target = _target(request, env, allowed_query=allowed)
    run, _ = await v1_jobs._scoped_run(run_id, target.dagster_location, target.nessie_ref)
    tables, (tree, answer, results), (past, _) = await asyncio.gather(
        inventory(request, env, target, allowed),
        run_sync(_read_story, journal_root(), run_id),
        history(target).since(datetime.now(UTC) - timedelta(hours=24)),
    )

    listed = _run_tables(tables, run, tree, results)
    cause = tree.cause() if run.status == "FAILURE" else None
    failed = [table.asset_id for table in listed if table.state == "failed"]
    reason: Reason | None = None
    if cause is not None:
        reason = reason_for(cause, failed or tree.assets)
    elif run.status == "FAILURE":
        reason = await orchestrator_reason(run, target)
    names = [table.asset_id for table in listed]
    same = [
        other.duration_seconds
        for other in past
        if other.run_id != run_id
        and other.job_id == run.job_id
        and other.selected_assets == run.selected_assets
        and other.status == "SUCCESS"
        and other.duration_seconds is not None
    ][:USUAL_RUNS]
    good = moment_of(answer.last_good_at) if answer else None
    return RunStory(
        env=env,
        run=ActivityRun(
            run_id=run.run_id,
            job_id=run.job_id,
            state=STATES[run.status],
            created_at=run.created_at,
            started_at=run.started_at,
            ended_at=run.ended_at,
            duration_seconds=run.duration_seconds,
            tables=names[:LISTED_TABLES],
            table_count=len(names),
            file_count=count_files(tables, names),
            domains=sorted({table.domain for table in listed}, key=domain_order),
            partition=tree.partition,
            reason_id=reason.id if reason else None,
            reason=reason.title if reason else None,
        ),
        part_of=_part_of(run),
        status=run.status,
        launched_by=launched_by(run),
        tags=run.tags,
        tables=listed,
        reason=RunReason(**reason.to_dict()) if reason else None,
        probably=answer.probably if answer else [],
        effect=answer.effect if answer else [],
        failing_since=moment_of(answer.since) if answer else None,
        last_worked_at=good,
        usual_seconds=statistics.median(same) if len(same) >= USUAL_AT_LEAST else None,
        recorded=bool(tree.steps or tree.started or tree.loose),
    )


_ASKED_IN = {
    "v1_job_launch": "someone in Observatory",
    "materialize_asset": "someone in Observatory",
    "retry_failed_run": "someone who tried it again",
    "v1_branch_check": "a check of a branch",
}


def _part_of(run: Run) -> PartOf | None:
    whole = SeenRun(run, None, ()).backfill
    if whole is None:
        return None
    return PartOf(backfill_id=whole.id, total=whole.size, ends_together=whole.ends_together)


def launched_by(run: Run) -> str | None:
    """What started a run, when the orchestrator recorded it."""
    tags = run.tags
    for kind in ("schedule", "sensor"):
        name = tags.get(f"phlo/{kind}_name") or tags.get(f"dagster/{kind}_name")
        if name:
            return f"{kind} {name}"
    operation = tags.get("phlo/operation")
    return _ASKED_IN.get(operation, operation.replace("_", " ")) if operation else None


@router.get("/runs/{run_id}/lines", response_model=RunLines)
async def v1_run_lines(
    request: Request,
    run_id: str,
    env: Environment = Query(),
    level: Literal["problems", "info", "debug"] = "info",
    q: Annotated[str | None, Query(max_length=512)] = None,
    table: Annotated[str | None, Query(max_length=1024)] = None,
    after: Annotated[int, Query(ge=0)] = 0,
    before: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=2000)] = 200,
) -> RunLines:
    """A run's log lines, by number.

    ``after`` reads on from a line. ``before`` reads the lines leading up to one. With
    ``table``, ``first_error`` is the first error of that table when it has one.
    """
    target = _target(
        request,
        env,
        allowed_query=frozenset({"env", "level", "q", "table", "after", "before", "limit"}),
    )
    run, _ = await v1_jobs._scoped_run(run_id, target.dagster_location, target.nessie_ref)

    def read() -> list[Line]:
        root = journal_root()
        if root is None:
            return []
        index = journal_index(root)
        index.runs(datetime.now(UTC) - timedelta(days=journal.DEFAULT_RETENTION_DAYS))
        return tree_lines(build_run_tree(run_id, index.events(run_id)))

    # Numbered before debug lines are left out, so a line keeps its number.
    numbered = [
        (number, line)
        for number, line in enumerate(await run_sync(read), start=1)
        if level == "debug" or line.level != "debug"
    ]
    needle = q.strip().lower() if q else ""
    matching = [
        (number, line)
        for number, line in numbered
        if (level != "problems" or line.level in {"error", "warning"})
        and (not needle or line.matches(needle))
    ]
    page = [item for item in matching if item[0] > after and (before is None or item[0] < before)]
    page = page[-limit:] if before is not None else page[:limit]
    levels = Counter(line.level for _, line in numbered)
    wrong = [(number, line.source) for number, line in numbered if line.level == "error"]
    of_table = [found for found in wrong if found[1] == table]
    return RunLines(
        env=env,
        run_id=run_id,
        finished=run.status in TERMINAL,
        total=len(numbered),
        errors=levels["error"],
        warnings=levels["warning"],
        matching=len(matching),
        first_error=next((number for number, _ in of_table or wrong), None),
        earlier=sum(number < page[0][0] for number, _ in matching) if page else 0,
        later=sum(number > page[-1][0] for number, _ in matching) if page else 0,
        items=[
            RunLine(
                number=number,
                at=moment_of(line.at) or run.created_at,
                level=line.level,
                source=line.source,
                stage=line.stage,
                text=line.text,
                detail=line.detail,
            )
            for number, line in page
        ],
    )
