"""What phlo does by itself for the project, and how that goes.

The helper on the host does it (:mod:`phlo.hostjobs.upkeep`). To do a job now, or to change its
time, a page asks for it as for any other job of the host.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Request
from phlo.hostjobs import store, upkeep

from phlo_api.api.operation_controls import project_root, require_scope
from phlo_api.v1_contract import WireModel

router = APIRouter(tags=["v1 upkeep"])


class UpkeepLast(WireModel):
    # The job of the host, which says all that its command printed.
    job_id: str
    state: store.State
    started_at: datetime | None
    finished_at: datetime | None
    # What came of it, or why it did not work.
    said: str | None


class UpkeepJob(WireModel):
    name: str
    title: str
    about: str
    # What to ask the host for, to do it now.
    kind: str
    # When it runs, on the project's clock, and the same in words. Nothing while it is off.
    cron: str | None
    when: str | None
    next_at: datetime | None
    # When it runs for someone who turns it on.
    usual: str
    # Who does it instead of this computer.
    elsewhere: str | None
    # The job of the host that is at it now.
    going: str | None
    last: UpkeepLast | None


class WatchLast(WireModel):
    at: datetime
    worked: bool
    said: str
    problem_id: str | None


class WatchSettings(WireModel):
    """The numbers and places of one, as far as it has them."""

    after_minutes: int | None = None
    after_hours: int | None = None
    most_a_day: int | None = None
    tracker: str | None = None
    place: str | None = None


class UpkeepWatch(WireModel):
    """Something that phlo does when a problem gives it reason to, and at no fixed time."""

    name: str
    title: str
    about: str
    # Nothing while it is off.
    when: str | None
    settings: WatchSettings | None
    # What has to be on too before it does anything.
    lacks: Literal["assistant", "make-issues"] | None
    last: WatchLast | None


class NewerPhlo(WireModel):
    now: str
    newest: str


class Upkeep(WireModel):
    # Whether the process on the host that does all this is there, and may be.
    running: bool
    enabled: bool
    timezone: str
    jobs: list[UpkeepJob]
    watches: list[UpkeepWatch]
    # What the last look for an update found, while it is still news.
    update: NewerPhlo | None


@router.get("/upkeep", response_model=Upkeep)
async def v1_upkeep(request: Request) -> dict[str, Any]:
    """What phlo does by itself: when each job runs, how it went, and whether phlo has an update."""
    require_scope(request, "admin")
    return await asyncio.to_thread(upkeep.overview, project_root())
