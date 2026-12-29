"""What a lakehouse has been doing: runs by outcome, by domain and hour, and by why they failed.

A single broken source can fail dozens of tables at once. These routes answer
the questions someone has when that happens, for a lakehouse of any size: how
many tables are held up, how few things caused it, and what each one stopped.
Runs come from the project's orchestrator; what happened inside them comes from
the run journal.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import statistics
from collections import Counter, defaultdict
from collections.abc import Collection
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Annotated, Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import CroniterError, croniter
from fastapi import APIRouter, HTTPException, Query, Request
from phlo.logging import get_logger
from pydantic import AwareDatetime, Field

from phlo_api import lookup
from phlo_api.activity import (
    LISTED_TABLES,
    OVER,
    USUAL_AT_LEAST,
    USUAL_RUNS,
    ActivityBucket,
    ActivityRun,
    BackfillProgress,
    FailureReason,
    Grid,
    Hours,
    MissingPart,
    ReasonDetail,
    ReasonTable,
    RunState,
    Scene,
    SeenRun,
    Stop,
    TableStanding,
    downstream,
    failure_reasons,
    missing_parts,
    read_scene,
)
from phlo_api.api import operation_controls, v1_jobs
from phlo_api.api.v1 import _target
from phlo_api.backfills import Entry, entries, place
from phlo_api.errors import (
    BackendUnavailableError,
    BadGatewayError,
    NotFoundError,
    PhloApiError,
)
from phlo_api.observatory_api import run_action_contract
from phlo_api.v1_contract import Environment, WireModel

logger = get_logger(__name__)
router = APIRouter(tags=["v1 activity"])

_AHEAD = timedelta(hours=1)
_DAY_AHEAD = timedelta(days=1)
_LISTED_TURNS = 10
# Something that runs less often than this has no next time worth showing.
_FAR_AHEAD = timedelta(days=366)
_MOST_TURNS = 60


class DomainTables(WireModel):
    domain: str
    tables: int = Field(ge=0)
    stopped: int = Field(ge=0)
    late: int = Field(ge=0)
    never_loaded: int = Field(ge=0)
    off: int = Field(ge=0)


class TableCounts(WireModel):
    """Every table is counted once: turned off, stopped, late, never loaded, or up to date."""

    total: int = Field(ge=0)
    stopped: int = Field(ge=0)
    late: int = Field(ge=0)
    never_loaded: int = Field(ge=0)
    off: int = Field(ge=0)
    without_owner: int = Field(ge=0)
    without_description: int = Field(ge=0)
    domains: list[DomainTables]


class StandingTable(WireModel):
    asset_id: str
    domain: str
    state: TableStanding
    owner: str | None


class StandingTables(WireModel):
    env: Environment
    total: int = Field(ge=0)
    items: list[StandingTable]


class RunCounts(WireModel):
    """Each backfill counts as one run."""

    worked: int = Field(ge=0)
    failed: int = Field(ge=0)
    running: int = Field(ge=0)
    waiting: int = Field(ge=0)
    cancelled: int = Field(ge=0)


class DomainActivity(WireModel):
    domain: str
    runs: int = Field(ge=0)
    buckets: list[ActivityBucket]


class RunningRun(WireModel):
    run_id: str
    tables: list[str]
    table_count: int = Field(ge=0)
    # Those of them that are exported files, and not tables.
    file_count: int = Field(ge=0)
    started_at: AwareDatetime
    domains: list[str]
    doing: str | None
    # Set when it is a whole backfill. ``run_id`` is then the run it is on.
    backfill: BackfillProgress | None
    elapsed_seconds: float = Field(ge=0)
    usual_seconds: float | None = Field(default=None, ge=0)
    slow: bool


class Activity(WireModel):
    env: Environment
    observed_at: AwareDatetime
    since: AwareDatetime
    buckets_since: AwareDatetime
    bucket_seconds: int = Field(ge=1)
    # False when there were more runs than are kept, so counts are of the latest.
    complete: bool
    runs: RunCounts
    # Every run, with each backfill as one, by when it was asked for.
    buckets: list[ActivityBucket]
    tables: TableCounts
    reasons: list[FailureReason]
    domains: list[DomainActivity]
    running: list[RunningRun]


class UpcomingTurn(WireModel):
    """What schedules load at one moment."""

    at: AwareDatetime
    count: int = Field(ge=1)
    # A few of the names.
    names: list[str]


class Upcoming(WireModel):
    """What schedules load by themselves."""

    env: Environment
    until: AwareDatetime
    # How many loads start before ``until``.
    count: int = Field(ge=0)
    # What starts first within a day, also when that is after ``until``.
    turns: list[UpcomingTurn]
    # Schedules that start nothing because they are switched off.
    paused: int = Field(ge=0)


class ActivityRunPage(WireModel):
    env: Environment
    total: int = Field(ge=0)
    items: list[ActivityRun]
    next_cursor: str | None = None


def _table_counts(scene: Scene) -> TableCounts:
    domains: dict[str, Counter[str]] = defaultdict(Counter)
    tables = scene.only_tables()
    for asset, table in tables.items():
        domains[table.domain][scene.standing(asset)] += 1
    rows = [
        DomainTables(
            domain=domain,
            tables=states.total(),
            stopped=states["stopped"],
            late=states["late"],
            never_loaded=states["never_loaded"],
            off=states["off"],
        )
        for domain, states in domains.items()
    ]
    return TableCounts(
        total=len(tables),
        stopped=sum(row.stopped for row in rows),
        late=sum(row.late for row in rows),
        never_loaded=sum(row.never_loaded for row in rows),
        off=sum(row.off for row in rows),
        without_owner=sum(not table.owned for table in tables.values()),
        without_description=sum(not table.described for table in tables.values()),
        domains=sorted(rows, key=lambda row: (-row.stopped, -row.late, row.domain)),
    )


def _domain_activity(scene: Scene, listed: list[Entry], columns: Grid) -> list[DomainActivity]:
    grid: dict[str, list[list[int]]] = defaultdict(lambda: [[0, 0] for _ in range(columns.count)])
    totals: Counter[str] = Counter()
    for entry in listed:
        bucket = columns.column(entry.created_at)
        bad = entry.runs if entry.whole is None else entry.failed
        failed = (
            set(scene.domains(asset for seen in bad for asset in seen.reasons))
            if entry.state == "failed"
            else set()
        )
        for domain in scene.domains(asset for seen in entry.runs for asset in seen.tables):
            totals[domain] += 1
            grid[domain][bucket][0] += 1
            if domain in failed:
                grid[domain][bucket][1] += 1
    return [
        DomainActivity(
            domain=domain,
            runs=total,
            buckets=[ActivityBucket(runs=runs, failed=failed) for runs, failed in grid[domain]],
        )
        for domain, total in sorted(totals.items(), key=lambda item: (-item[1], item[0]))
    ]


def _running(scene: Scene, listed: list[Entry]) -> list[RunningRun]:
    usual: dict[tuple[str, tuple[str, ...]], list[float]] = defaultdict(list)
    for seen in scene.runs:
        if seen.state == "worked" and seen.run.duration_seconds is not None:
            usual[seen.run.job_id, seen.tables].append(seen.run.duration_seconds)
    found = []
    for entry in listed:
        if entry.state != "running":
            continue
        seen, run = entry.current, entry.summary(scene)
        started = run.started_at or run.created_at
        elapsed = max((scene.observed_at - started).total_seconds(), 0.0)
        # How long one day of a backfill usually takes says nothing about all of them.
        earlier = [] if entry.whole else usual[seen.run.job_id, seen.tables][:USUAL_RUNS]
        typical = statistics.median(earlier) if len(earlier) >= USUAL_AT_LEAST else None
        found.append(
            RunningRun(
                run_id=run.run_id,
                tables=run.tables,
                table_count=run.table_count,
                file_count=run.file_count,
                domains=run.domains,
                started_at=started,
                doing=seen.record.doing if seen.record else None,
                backfill=run.backfill,
                elapsed_seconds=elapsed,
                usual_seconds=typical,
                slow=typical is not None and elapsed > max(1.5 * typical, *earlier, 30.0),
            )
        )
    return sorted(found, key=lambda run: (not run.slow, run.started_at))


# -- routes ---------------------------------------------------------------------------------------


@router.get("/run-activity", response_model=Activity)
async def v1_activity(request: Request, env: Environment = Query(), hours: Hours = 24) -> Activity:
    """How the environment's tables and runs are doing, and what is stopping them."""
    allowed = frozenset({"env", "hours"})
    target = _target(request, env, allowed_query=allowed)
    scene = await read_scene(request, env, target, hours, allowed)
    listed = entries(scene)
    states = Counter(entry.state for entry in listed)
    columns = Grid.over(scene)
    return Activity(
        env=env,
        observed_at=scene.observed_at,
        since=scene.since,
        buckets_since=columns.start,
        bucket_seconds=columns.width,
        complete=scene.complete,
        runs=RunCounts(
            worked=states["worked"],
            failed=states["failed"],
            running=states["running"],
            waiting=states["waiting"],
            cancelled=states["cancelled"],
        ),
        buckets=columns.count_runs((entry.created_at, entry.state == "failed") for entry in listed),
        tables=_table_counts(scene),
        reasons=[reason for reason, _ in failure_reasons(scene)],
        domains=_domain_activity(scene, listed, columns),
        running=_running(scene, listed),
    )


@router.get("/run-activity/tables", response_model=StandingTables)
async def v1_activity_tables(
    request: Request,
    env: Environment = Query(),
    state: TableStanding | None = None,
    owned: bool | None = None,
    described: bool | None = None,
    domain: Annotated[list[str] | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=5000)] = 1000,
) -> StandingTables:
    """List the tables that Observatory's Home page counts."""
    allowed = frozenset({"env", "state", "owned", "described", "domain", "limit"})
    target = _target(request, env, allowed_query=allowed)
    scene = await read_scene(request, env, target, 24, allowed)
    found = [
        StandingTable(asset_id=asset, domain=table.domain, state=standing, owner=table.owner)
        for asset, table in sorted(scene.only_tables().items())
        if (standing := scene.standing(asset)) == (state or standing)
        and (owned is None or table.owned == owned)
        and (described is None or table.described == described)
        and (not domain or any(scene.is_in(one, [asset]) for one in domain))
    ]
    return StandingTables(env=env, total=len(found), items=found[:limit])


def _reason_table(
    scene: Scene, asset: str, stop: Stop, missing: dict[str, Stop], uses: int
) -> ReasonTable:
    known = scene.tables.get(asset)
    return ReasonTable(
        asset_id=asset,
        kind=scene.kind(asset),
        domain=scene.domain(asset),
        state=stop.state,
        run_id=stop.seen.run.run_id,
        failed_at=stop.seen.moment,
        last_worked_at=scene.updated_at(asset) if known else scene.last_worked.get(asset),
        missing=[
            MissingPart(partition=partition, run_id=part.seen.run.run_id)
            for partition, part in missing.items()
        ],
        layer=known.layer if known else None,
        description=known.description if known else None,
        uses=uses,
    )


@router.get("/run-activity/reasons/{reason_id}", response_model=ReasonDetail)
async def v1_activity_reason(
    request: Request, reason_id: str, env: Environment = Query(), hours: Hours = 24
) -> ReasonDetail:
    """One reason runs failed, with every table it stopped."""
    allowed = frozenset({"env", "hours"})
    target = _target(request, env, allowed_query=allowed)
    scene = await read_scene(request, env, target, hours, allowed)
    match = next((item for item in failure_reasons(scene) if item[0].id == reason_id), None)
    if match is None:
        raise NotFoundError("Nothing failed for this reason in the chosen time.")
    reason, stops = match
    parts = scene.parts[reason_id]
    standing = {asset for asset, stop in stops.items() if stop.state not in OVER}
    uses, next_at = await asyncio.gather(
        lookup.uses(scene.tables, env, target), next_load(request, env, standing, allowed)
    )
    tables = [
        _reason_table(scene, asset, stop, missing_parts(parts, asset), uses[asset])
        for asset, stop in sorted(stops.items(), key=lambda item: (-uses[item[0]], item[0]))
    ]
    columns = Grid.over(scene)
    waiting = [
        asset
        for asset in downstream(scene.tables, standing)
        if asset in scene.tables and scene.standing(asset) in {"up_to_date", "late"}
    ]
    retry = {
        stop.seen.run.run_id: None for stop in parts.values() if stop.state in {"failed", "held"}
    } | {job.run_id: None for job in reason.jobs if job.state == "failed"}
    return ReasonDetail(
        **reason.model_dump(),
        env=env,
        buckets_since=columns.start,
        bucket_seconds=columns.width,
        next_at=next_at,
        tables=tables,
        retry_run_ids=list(retry),
        downstream_count=len(waiting) - scene.files(waiting),
        downstream_files=scene.files(waiting),
    )


class RetryRequest(WireModel):
    idempotency_key: str = Field(min_length=1, max_length=200)
    # Which of the reason's failed runs to start again, as its page listed them.
    run_ids: list[str] = Field(min_length=1, max_length=100)
    confirmed: bool = False


class RetriedRun(WireModel):
    run_id: str
    # The run that was started in its place, or why none was.
    new_run_id: str | None = None
    problem: str | None = None


class RetryResult(WireModel):
    env: Environment
    reason_id: str
    items: list[RetriedRun]


def problem_words(exc: HTTPException | PhloApiError) -> str:
    """Why one run was not started again, in words the API lets callers see."""
    said = exc.detail if isinstance(exc, HTTPException) else exc.message
    if isinstance(said, dict):
        said = said.get("message") or said.get("error")
    return str(said or "The run could not be started again.")


async def _retry(
    request: Request, run_id: str, key: str, env: Environment, auth: dict[str, Any]
) -> RetriedRun:
    action = v1_jobs.RunActionRequest(
        # Some orchestrators' run ids are longer than a key may be.
        idempotency_key=f"{key}:{sha256(run_id.encode()).hexdigest()[:32]}",
        expected_status="FAILURE",
        dry_run=False,
        confirmed=True,
    )
    try:
        outcome = await v1_jobs._act_on_run(request, run_id, action, env, "retry", auth)
    except (HTTPException, PhloApiError) as exc:
        return RetriedRun(run_id=run_id, problem=problem_words(exc))
    if outcome.status != "accepted" or not outcome.result.get("run_id"):
        return RetriedRun(run_id=run_id, problem="The orchestrator did not start it again.")
    return RetriedRun(run_id=run_id, new_run_id=outcome.result["run_id"])


@router.post("/run-activity/reasons/{reason_id}/retry", response_model=RetryResult)
async def v1_activity_retry(
    request: Request, reason_id: str, payload: RetryRequest, env: Environment = Query()
) -> RetryResult:
    """Start failed runs of one reason again, each from where it failed.

    One broken source can fail hundreds of runs. They are started again as one
    request, so that fixing it does not run into the limit on single retries.
    """
    auth = operation_controls.require_scope(request, "lakehouse:operate")
    operation_controls.enforce_rate_limit(auth["subject"], "run_retry_together")
    v1_jobs._require_single_replica_actions()
    run_action_contract.require_idempotency_key(payload.idempotency_key)
    if not payload.confirmed:
        raise HTTPException(status_code=422, detail="Starting runs again requires confirmation.")
    _target(request, env, allowed_query=frozenset({"env"}))
    items = [
        await _retry(request, run_id, payload.idempotency_key, env, auth)
        for run_id in dict.fromkeys(payload.run_ids)
    ]
    return RetryResult(env=env, reason_id=reason_id, items=items)


def _turns(
    cron: str,
    timezone: str | None,
    start: datetime,
    end: datetime,
    most: int = _MOST_TURNS,
) -> list[datetime]:
    """When a cron starts something between two moments."""
    try:
        zone = ZoneInfo(timezone) if timezone else UTC
        turns = croniter(cron, start.astimezone(zone))
        found: list[datetime] = []
        while len(found) < most and (turn := turns.get_next(datetime)) < end:
            found.append(turn)
    except (CroniterError, ZoneInfoNotFoundError, ValueError):
        return []
    return found


async def next_load(
    request: Request, env: Environment, tables: Collection[str], allowed: frozenset[str]
) -> datetime | None:
    """When a schedule next loads any of these tables, or ``None`` when that is not known."""
    try:
        _, repositories, assets = await v1_jobs._job_data(request, env, allowed)
    except (BackendUnavailableError, BadGatewayError, NotFoundError):
        # Not every orchestrator says when it starts what. How the tables are doing still counts.
        logger.info("next_load_not_known", tables=len(tables), exc_info=True)
        return None
    tables = set(tables) - v1_jobs.turned_off_in(repositories)
    jobs = {
        job
        for (_, job), keys in assets.items()
        if not {"/".join(parts) for parts in keys}.isdisjoint(tables)
    }
    now = datetime.now(UTC)
    turns: list[datetime] = []
    for schedule in v1_jobs._schedules(repositories):
        if schedule.status != "RUNNING":
            continue
        if schedule.kind == "schedule":
            crons = [(schedule.cron, schedule.timezone)] if schedule.job_id in jobs else []
        else:
            crons = [(own.cron, own.timezone) for own in schedule.assets if own.asset_id in tables]
        for cron, timezone in crons:
            if cron:
                turns += _turns(cron, timezone, now, now + _FAR_AHEAD, most=1)
    return min(turns, default=None)


@router.get("/run-activity/upcoming", response_model=Upcoming)
async def v1_activity_upcoming(request: Request, env: Environment = Query()) -> Upcoming:
    """What schedules load in the next hour, and what comes first within a day."""
    _, repositories, assets = await v1_jobs._job_data(request, env, frozenset({"env"}))
    tables: dict[str, set[str]] = defaultdict(set)
    for (_, job), keys in assets.items():
        tables[job].update("/".join(parts) for parts in keys)
    off = v1_jobs.turned_off_in(repositories)
    schedules = v1_jobs._schedules(repositories)
    now = datetime.now(UTC)
    turns: dict[datetime, set[str]] = defaultdict(set)
    for schedule in schedules:
        if schedule.status != "RUNNING":
            continue
        if schedule.kind == "schedule":
            # A job that loads no tables goes by its own name.
            loads = (tables.get(schedule.job_id) or {schedule.id}) - off
            crons = [(name, schedule.cron, schedule.timezone) for name in loads]
        else:
            crons = [
                (asset.asset_id, asset.cron, asset.timezone)
                for asset in schedule.assets
                if asset.asset_id not in off
            ]
        for name, cron, timezone in crons:
            if not cron:
                continue
            soon = _turns(cron, timezone, now, now + _AHEAD)
            for turn in soon or _turns(cron, timezone, now, now + _DAY_AHEAD, most=1):
                turns[turn].add(name)
    return Upcoming(
        env=env,
        until=now + _AHEAD,
        count=sum(len(names) for turn, names in turns.items() if turn < now + _AHEAD),
        turns=[
            UpcomingTurn(at=turn, count=len(names), names=sorted(names)[:LISTED_TABLES])
            for turn, names in sorted(turns.items())[:_LISTED_TURNS]
        ],
        paused=sum(schedule.status != "RUNNING" for schedule in schedules),
    )


@router.get("/run-activity/runs", response_model=ActivityRunPage)
async def v1_activity_runs(
    request: Request,
    env: Environment = Query(),
    hours: Hours = 24,
    state: RunState | None = None,
    domain: Annotated[str | None, Query(max_length=512)] = None,
    reason: Annotated[str | None, Query(max_length=64)] = None,
    q: Annotated[str | None, Query(max_length=512)] = None,
    subject: Annotated[
        str | None,
        Query(max_length=512, description="The exact name of a job, or of a table it loads."),
    ] = None,
    start: AwareDatetime | None = None,
    end: AwareDatetime | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    cursor: Annotated[str | None, Query(max_length=1024)] = None,
) -> ActivityRunPage:
    """Search the runs, newest first. The runs of one backfill are one item together."""
    allowed = frozenset(
        {
            "env",
            "hours",
            "state",
            "domain",
            "reason",
            "q",
            "subject",
            "start",
            "end",
            "limit",
            "cursor",
        }
    )
    target = _target(request, env, allowed_query=allowed)
    after = _decode_after(cursor)
    scene = await read_scene(request, env, target, hours, allowed)
    needle = q.strip().lower() if q else ""

    def wanted(seen: SeenRun) -> bool:
        return (
            (domain is None or scene.is_in(domain, seen.tables))
            and (reason is None or any(item.id == reason for item in seen.why))
            and (subject is None or subject == seen.run.job_id or subject in seen.tables)
            and (
                not needle
                or needle in seen.run.run_id.lower()
                or needle in seen.run.job_id.lower()
                or any(needle in table.lower() for table in seen.tables)
            )
        )

    ordered = [
        entry
        for entry in entries(scene)
        if (state is None or entry.state == state)
        and (start is None or entry.created_at >= start)
        and (end is None or entry.created_at < end)
        and any(wanted(seen) for seen in entry.runs)
    ]
    rest = [entry for entry in ordered if after is None or place(entry) < after]
    page = rest[:limit]
    return ActivityRunPage(
        env=env,
        total=len(ordered),
        items=[entry.summary(scene) for entry in page],
        next_cursor=_encode_after(page[-1]) if len(rest) > limit else None,
    )


def _encode_after(entry: Entry) -> str:
    created_at, partition, run_id = place(entry)
    return base64.urlsafe_b64encode(
        json.dumps([created_at.isoformat(), partition, run_id]).encode()
    ).decode()


def _decode_after(cursor: str | None) -> tuple[datetime, str, str] | None:
    if cursor is None:
        return None
    try:
        moment, partition, run_id = json.loads(base64.urlsafe_b64decode(cursor))
        parsed = datetime.fromisoformat(moment)
        if parsed.tzinfo is None or not isinstance(partition, str) or not isinstance(run_id, str):
            raise ValueError
    except (ValueError, TypeError, binascii.Error) as exc:
        raise HTTPException(status_code=422, detail="The page cursor is not valid.") from exc
    return parsed, partition, run_id
