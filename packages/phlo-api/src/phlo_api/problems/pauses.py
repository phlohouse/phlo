"""Pausing the schedules that build from what a problem holds up, until it is over.

phlo starts again only what it stopped itself: a schedule that was paused already is somebody
else's choice, and so is one that somebody starts or stops by hand in the meantime.
"""

from __future__ import annotations

import asyncio
from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from anyio.to_thread import run_sync
from fastapi import HTTPException, Request
from phlo.logging import get_logger

from phlo_api.activity import inventory
from phlo_api.api import v1_activity, v1_jobs
from phlo_api.api.v1 import _target, request_of_phlo
from phlo_api.database import transaction
from phlo_api.errors import NotFoundError, PhloApiError
from phlo_api.problems.kept import lock
from phlo_api.v1_contract import Environment

logger = get_logger(__name__)
_starting: dict[str, asyncio.Lock] = {}


@dataclass(frozen=True, slots=True)
class Building:
    """A schedule that builds from what a problem holds up, and loads none of that itself."""

    schedule_id: str
    job_id: str
    running: bool
    next_at: datetime | None
    # What it builds from those tables.
    tables: list[str]


async def building_from(
    request: Request, env: Environment, assets: Collection[str], allowed: frozenset[str]
) -> list[Building]:
    """The schedules that can wait until these tables have loaded.

    One that loads one of the tables as well has to go on, or nothing would load it again.
    """
    target = _target(request, env, allowed_query=allowed)
    tables = await inventory(request, env, target, allowed)
    held = set(assets)
    behind = v1_activity.downstream(tables, held)
    _, repositories, built = await v1_jobs._job_data(request, env, allowed)
    of_job = {job: {"/".join(parts) for parts in keys} for (_, job), keys in built.items()}
    now = datetime.now(UTC)
    found = []
    for schedule in v1_jobs._schedules(repositories):
        loads = of_job.get(schedule.job_id, set())
        if schedule.kind != "schedule" or loads & held or not loads & behind:
            continue
        turns = (
            v1_activity._turns(
                schedule.cron, schedule.timezone, now, now + v1_activity._FAR_AHEAD, most=1
            )
            if schedule.cron
            else []
        )
        found.append(
            Building(
                schedule_id=schedule.id,
                job_id=schedule.job_id,
                running=schedule.status == "RUNNING",
                next_at=turns[0] if turns else None,
                tables=sorted(loads & behind),
            )
        )
    return found


async def _turn(
    request: Request, env: Environment, schedule_id: str, *, on: bool, auth: dict[str, Any]
) -> None:
    await v1_jobs.act_on_schedule(
        request,
        schedule_id,
        "resume" if on else "pause",
        v1_jobs.ScheduleActionRequest(
            idempotency_key=uuid4().hex,
            expected_status="STOPPED" if on else "RUNNING",
            confirmed=True,
        ),
        env,
        auth,
    )


def _want(
    env: Environment, problem_id: str, chosen: Collection[Building], auth: dict[str, Any]
) -> None:
    """Note what should be paused: what runs now, and what another problem has paused."""
    with transaction() as connection, connection.cursor() as cur:
        lock(cur, env)
        cur.execute(
            "SELECT schedule_id FROM phlo.problem_pause WHERE env=%s AND held AND problem_id<>%s",
            (env, problem_id),
        )
        elsewhere = {row[0] for row in cur.fetchall()}
        wanted = [one.schedule_id for one in chosen if one.running or one.schedule_id in elsewhere]
        cur.executemany(
            "INSERT INTO phlo.problem_pause(env,problem_id,schedule_id,asked_by,asked_name,held)"
            " VALUES (%s,%s,%s,%s,%s,false) ON CONFLICT (env,problem_id,schedule_id) DO UPDATE"
            " SET wanted=true,asked_by=EXCLUDED.asked_by,asked_name=EXCLUDED.asked_name,"
            "asked_at=clock_timestamp(),error=NULL",
            [
                (env, problem_id, one, auth["subject"], auth.get("name") or auth["subject"])
                for one in wanted
            ],
        )


def _mark(
    env: Environment, problem_id: str, schedule_id: str, *, held: bool, error: str | None = None
) -> None:
    with transaction() as connection, connection.cursor() as cur:
        lock(cur, env)
        cur.execute(
            "UPDATE phlo.problem_pause SET held=%s,error=%s"
            " WHERE env=%s AND problem_id=%s AND schedule_id=%s",
            (held, error, env, problem_id, schedule_id),
        )


def _reason(exc: HTTPException | PhloApiError) -> str:
    detail = exc.detail if isinstance(exc, HTTPException) else exc.message
    return detail if isinstance(detail, str) else str(detail.get("reason") or detail)


async def pause(
    request: Request,
    env: Environment,
    problem_id: str,
    chosen: Collection[Building],
    auth: dict[str, Any],
) -> None:
    """Pause schedules until the problem is over. One that fails says why, and the rest go on."""
    async with _starting.setdefault(env, asyncio.Lock()):
        running = [one.schedule_id for one in chosen if one.running]
        await run_sync(_want, env, problem_id, chosen, auth)
        for schedule_id in running:
            try:
                await _turn(request, env, schedule_id, on=False, auth=auth)
            except (HTTPException, PhloApiError) as exc:
                logger.warning("problem_pause_failed", schedule_id=schedule_id, exc_info=True)
                error = _reason(exc)
                await run_sync(
                    lambda schedule=schedule_id, why=error: _mark(
                        env, problem_id, schedule, held=False, error=why
                    )
                )
            else:
                await run_sync(
                    lambda schedule=schedule_id: _mark(env, problem_id, schedule, held=True)
                )


@dataclass(frozen=True, slots=True)
class _ToStart:
    problem_id: str
    schedule_id: str
    auth: dict[str, Any]


def _no_longer_wanted(env: Environment, problem_id: str | None) -> list[_ToStart]:
    """What to start now, after leaving to other problems what they still want paused.

    Those are the pauses of problems that are over, and of ``problem_id`` when given.
    """
    with transaction() as connection, connection.cursor() as cur:
        lock(cur, env)
        cur.execute(
            "UPDATE phlo.problem_pause AS pause SET wanted=false FROM phlo.problem AS problem"
            " WHERE pause.env=%s AND pause.wanted AND problem.env=pause.env"
            " AND problem.problem_id=pause.problem_id"
            " AND (problem.ended_at IS NOT NULL OR problem.problem_id=%s)",
            (env, problem_id),
        )
        cur.execute(
            "SELECT problem_id,schedule_id,asked_by,asked_name FROM phlo.problem_pause"
            " WHERE env=%s AND held AND NOT wanted ORDER BY asked_at",
            (env,),
        )
        to_start = []
        for owner, schedule_id, asked_by, asked_name in cur.fetchall():
            cur.execute(
                "UPDATE phlo.problem_pause SET held=true WHERE env=%s AND schedule_id=%s"
                " AND problem_id=(SELECT problem_id FROM phlo.problem_pause WHERE env=%s"
                " AND schedule_id=%s AND wanted ORDER BY asked_at LIMIT 1)",
                (env, schedule_id, env, schedule_id),
            )
            if cur.rowcount:
                cur.execute(
                    "UPDATE phlo.problem_pause SET held=false"
                    " WHERE env=%s AND problem_id=%s AND schedule_id=%s",
                    (env, owner, schedule_id),
                )
                continue
            auth = {"subject": asked_by, "name": asked_name, "scopes": ["lakehouse:operate"]}
            to_start.append(_ToStart(owner, schedule_id, auth))
        return to_start


async def settle(
    env: Environment, problem_id: str | None = None, auth: dict[str, Any] | None = None
) -> list[str]:
    """Start again what was paused for problems that are over, and return what did not start.

    Whoever paused a schedule agreed that phlo starts it, so it does so in their name. With
    ``problem_id``, somebody ends that pause now, in their own name.
    """
    failed = []
    async with _starting.setdefault(env, asyncio.Lock()):
        to_start = await run_sync(_no_longer_wanted, env, problem_id)
        if not to_start:
            return []
        request = request_of_phlo(env)
        states = {
            schedule.id: schedule.status
            for schedule in v1_jobs._schedules(
                (await v1_jobs._job_data(request, env, frozenset({"env"})))[1]
            )
        }
        for one in to_start:
            error = None
            # One that runs already, or that the project no longer has, needs nothing.
            if states.get(one.schedule_id) == "STOPPED":
                by = auth if auth is not None and one.problem_id == problem_id else one.auth
                try:
                    await _turn(request, env, one.schedule_id, on=True, auth=by)
                except NotFoundError:
                    pass
                except (HTTPException, PhloApiError) as exc:
                    logger.warning(
                        "problem_restart_failed", schedule_id=one.schedule_id, exc_info=True
                    )
                    error = _reason(exc)
                    failed.append(one.schedule_id)
            await run_sync(
                lambda one=one, error=error: _mark(
                    env, one.problem_id, one.schedule_id, held=error is not None, error=error
                )
            )
    return failed
