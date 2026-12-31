"""Keeping what is wrong up to date: by whoever opens a page, and by phlo itself."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime, timedelta
from typing import Any

from anyio.to_thread import run_sync
from phlo.config.process import get_process_settings
from phlo.logging import get_logger

from phlo_api.activity import LOADS_HOURS, Scene, read_scene
from phlo_api.api.v1 import _target, _targets, request_of_phlo
from phlo_api.database import transaction
from phlo_api.errors import BackendUnavailableError, BadGatewayError
from phlo_api.problems import by_itself, pauses, store
from phlo_api.problems.checks import CheckStates, check_states
from phlo_api.problems.finding import ended_at, is_over, problems_now
from phlo_api.v1_contract import Environment

logger = get_logger(__name__)
_EVERY_SECONDS = 60
# Several pages that open together look once.
_FRESH = timedelta(seconds=10)
_ENV_ONLY = frozenset({"env"})
_looking: dict[str, asyncio.Lock] = {}


def keep(scene: Scene, checks: CheckStates) -> bool:
    """Write down what began, what goes on and what is over. False when a newer look did."""
    env = scene.env
    now = {(one.kind, one.about): one for one in problems_now(scene, checks)}
    with transaction() as connection, connection.cursor() as cur:
        if not store.begin_look(cur, env, scene.observed_at):
            return False
        for problem in store.listed(cur, env, over=False, limit=10_000):
            found = now.pop((problem.kind, problem.about), None)
            if found is not None:
                store.go_on(cur, env, problem, found)
            elif is_over(problem.known, scene, checks):
                at = ended_at(problem.known, scene)
                store.end(cur, env, problem.problem_id, at)
                store.note_event(cur, env, problem.problem_id, None, "over")
        for found in now.values():
            over = store.last_end(cur, env, found) if found.kind == "check" else None
            if over is None:
                store.add(cur, env, found)
            # A check that ran again without a load can be over since its last result.
            elif over < found.last_at:
                store.add(cur, env, found.since(over))
    return True


async def look(env: Environment, *, at_least: timedelta = _FRESH) -> Scene | None:
    """Find what is wrong now and keep it, unless that was done just before."""
    lock = _looking.setdefault(env, asyncio.Lock())
    async with lock:
        since = await run_sync(_looked, env)
        if since is not None and datetime.now(UTC) - since < at_least:
            return None
        request = request_of_phlo(env)
        target = _target(request, env)
        scene = await read_scene(request, env, target, LOADS_HOURS, _ENV_ONLY)
        checks = await check_states(request, env, target, scene, _ENV_ONLY)
        await run_sync(keep, scene, checks)
        return scene


def _looked(env: Environment) -> datetime | None:
    with transaction() as connection, connection.cursor() as cur:
        return store.last_look(cur, env)


async def _look_everywhere(app: Any) -> None:
    for env in _targets():
        try:
            await look(env, at_least=timedelta(seconds=_EVERY_SECONDS / 2))
            await pauses.settle(env)
            await by_itself.act(app, env)
        except (BackendUnavailableError, BadGatewayError):
            # The orchestrator is starting or away. What is kept stays as it was.
            logger.debug("problems_not_looked_at", env=env, exc_info=True)
        except Exception:
            logger.warning("problems_not_looked_at", env=env, exc_info=True)


async def _keep_looking(app: Any) -> None:
    while True:
        await asyncio.sleep(_EVERY_SECONDS)
        await _look_everywhere(app)


@asynccontextmanager
async def lifespan(application: Any) -> AsyncGenerator[None]:
    """Look by itself, so that people hear of it and paused schedules start without a page."""
    task = (
        asyncio.create_task(_keep_looking(application), name="problems")
        if get_process_settings().api_database_url
        else None
    )
    try:
        yield
    finally:
        if task is not None:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
