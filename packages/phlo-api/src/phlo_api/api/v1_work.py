"""What people started here and how far it is, for the bar at the bottom of every page.

Three things come together: runs, loads of many days, and what the lakehouse's own computer
does, such as a backup or an upgrade. What a schedule starts is left out. It is on the pages
of the runs, and a large lakehouse would never be quiet here otherwise.
"""

from __future__ import annotations

import asyncio
import statistics
from collections import defaultdict
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from phlo.hostjobs import store
from phlo.hostjobs.going import how_far
from phlo.hostjobs.kinds import KINDS
from phlo.logging import get_logger
from pydantic import AwareDatetime, Field

from phlo_api.activity import USUAL_AT_LEAST, USUAL_RUNS, ActivityRun, Scene, read_scene
from phlo_api.api.operation_controls import project_root, require_scope
from phlo_api.api.v1 import _target
from phlo_api.api.v1_host_jobs import HostHelper, HostJob, helper_wire, job_wire
from phlo_api.backfills import Entry, entries
from phlo_api.errors import PhloApiError
from phlo_api.v1_contract import Environment, WireModel

logger = get_logger(__name__)
router = APIRouter(tags=["v1 activity"])

_HOURS = 24
_MOST = 60
# These start runs, which say more than the command that waits for them.
_STARTS_RUNS = frozenset({"runs.again", "runs.many", "commands.run"})
# And these run something themselves, on the way to what someone asked for.
_RUNS_ON_THE_WAY = "changes."
_ASKED_FOR = frozenset({"v1_job_launch", "materialize_asset", "retry_failed_run"})


class WorkItem(WireModel):
    """One thing that a person started: a run, a load of many days, or a request to the host."""

    id: str
    what: Literal["run", "backfill", "host_job"]
    # Whoever started it, as far as that was written down, and whether that is who asks here.
    asked_by: str | None
    mine: bool
    asked_at: AwareDatetime
    over: bool
    # One of these two is set.
    run: ActivityRun | None = None
    job: HostJob | None = None
    # What a run is doing now, and what its tables that are over came to.
    doing: str | None = None
    tables_done: int = Field(default=0, ge=0)
    rows: int | None = Field(default=None, ge=0)
    checks_passed: int = Field(default=0, ge=0)
    checks_failed: int = Field(default=0, ge=0)
    usual_seconds: float | None = Field(default=None, ge=0)
    # Someone stopped it, and it is not over yet.
    stopping: bool = False


class Work(WireModel):
    env: Environment
    observed_at: AwareDatetime
    # None for someone who may not see what the lakehouse's computer does.
    helper: HostHelper | None
    # False while nobody can say what runs, such as when an upgrade has stopped the orchestrator.
    runs_known: bool
    # What is going on, and what ended within the last day; the newest first.
    items: list[WorkItem]


def _who(tags: Mapping[str, str]) -> tuple[bool, str | None]:
    """Whether a person started a run, and who that was."""
    for tag in ("phlo/retried_by", "phlo/actor"):
        if by := tags.get(tag):
            return True, by
    operation = tags.get("phlo/operation")
    if operation == "v1_branch_check" or any(
        tags.get(f"{place}/{kind}_name")
        for place in ("phlo", "dagster")
        for kind in ("schedule", "sensor")
    ):
        return False, None
    by = tags.get("phlo/launched_by")
    return by is not None or operation in _ASKED_FOR, by


def _started_by(job: store.Job, entry: Entry) -> bool:
    """Whether a run began while a job of the host was at work, by a command and not a page."""
    tags = entry.runs[-1].run.tags
    if "phlo/launched_by" not in tags or job.started_at is None:
        return False
    # A load of many days notes when it began without fractions of a second.
    began = job.started_at.replace(microsecond=0)
    return began <= entry.created_at <= (job.finished_at or datetime.now(UTC))


def _came_to(entry: Entry) -> dict[str, Any]:
    """What a run wrote so far. A load of many days counts its days instead."""
    record = entry.current.record
    if entry.whole or record is None:
        return {}
    rows = [table.rows for table in record.tables if table.rows is not None]
    return {
        "tables_done": sum(table.status == "ok" for table in record.tables),
        "rows": sum(rows) if rows else None,
        "checks_passed": sum(table.checks_passed for table in record.tables),
        "checks_failed": sum(table.checks_failed for table in record.tables),
    }


def _usual(scene: Scene) -> Mapping[tuple[str, tuple[str, ...]], list[float]]:
    found: dict[tuple[str, tuple[str, ...]], list[float]] = defaultdict(list)
    for seen in scene.runs:
        if seen.state == "worked" and seen.run.duration_seconds is not None:
            found[seen.run.job_id, seen.tables].append(seen.run.duration_seconds)
    return found


def _jobs(root: Path, since: datetime) -> tuple[store.HelperState | None, list[store.Job]]:
    listed = [
        job
        for job in store.recent(root, 300)
        if (job.finished_at or datetime.now(UTC)) >= since
        and job.kind in KINDS
        and not KINDS[job.kind].tells
    ]
    return store.helper_state(root), listed


async def _entries(request: Request, env: Environment) -> tuple[Scene | None, list[Entry]]:
    allowed = frozenset({"env"})
    target = _target(request, env, allowed_query=allowed)
    try:
        scene = await read_scene(request, env, target, _HOURS, allowed)
    except (HTTPException, PhloApiError) as exc:
        # An upgrade stops the orchestrator, and is what someone wants to follow then.
        logger.info("work_runs_unknown", error=str(exc))
        return None, []
    return scene, entries(scene)


def _may_see_the_host(request: Request) -> bool:
    try:
        require_scope(request, "admin")
    except HTTPException:
        return False
    return True


@router.get("/work", response_model=Work)
async def v1_work(request: Request, env: Environment = Query()) -> dict[str, Any]:
    """What people started in the last day: what is going on, and how the rest ended."""
    auth = require_scope(request, "lakehouse:read")
    me = {auth["subject"], auth.get("name", auth["subject"])}
    # Without sign-in there is only one person.
    alone = auth["subject"] == "development:anonymous"
    root = project_root()
    since = datetime.now(UTC) - timedelta(hours=_HOURS)
    host = _may_see_the_host(request)
    (scene, listed), (state, jobs) = await asyncio.gather(
        _entries(request, env),
        asyncio.to_thread(_jobs, root, since) if host else _nothing(),
    )
    left_out: set[str] = set()
    items: list[dict[str, Any]] = []
    usual = _usual(scene) if scene else {}
    for entry in listed:
        asked, by = _who(entry.runs[-1].run.tags)
        if not asked or scene is None:
            continue
        behind = next((job for job in jobs if _started_by(job, entry)), None)
        if behind is not None and behind.kind.startswith(_RUNS_ON_THE_WAY):
            continue
        if behind is not None and behind.kind in _STARTS_RUNS:
            left_out.add(behind.id)
            by = behind.asked_by
        run, current = entry.summary(scene), entry.current
        took = [] if entry.whole else usual.get((current.run.job_id, current.tables), [])
        items.append(
            {
                "id": entry.id,
                "what": "backfill" if entry.whole else "run",
                "asked_by": by,
                "mine": alone or by in me,
                "asked_at": entry.created_at,
                "over": entry.over,
                "run": run,
                **_came_to(entry),
                "doing": current.record.doing if current.record and not entry.over else None,
                "usual_seconds": statistics.median(took[:USUAL_RUNS])
                if len(took) >= USUAL_AT_LEAST
                else None,
                "stopping": entry.stopping
                or (not entry.whole and current.run.status == "CANCELING"),
            }
        )
    for job in jobs:
        if job.id in left_out:
            continue
        over = job.state in store.OVER
        going = None if over else await asyncio.to_thread(how_far, root, job, jobs)
        items.append(
            {
                "id": job.id,
                "what": "host_job",
                "asked_by": job.asked_by,
                "mine": alone or job.asked_by in me,
                "asked_at": job.asked_at,
                "over": over,
                "job": job_wire(job, state, going),
                "usual_seconds": going.usual_seconds if going else None,
                "stopping": bool(going and going.stopping),
            }
        )
    # What is going on is never left out for what is over.
    items.sort(key=lambda item: (item["over"], -item["asked_at"].timestamp()))
    kept = sorted(items[:_MOST], key=lambda item: item["asked_at"], reverse=True)
    return {
        "env": env,
        "observed_at": datetime.now(UTC),
        "helper": helper_wire(state) if host else None,
        "runs_known": scene is not None,
        "items": kept,
    }


async def _nothing() -> tuple[None, list[store.Job]]:
    return None, []
