"""What a page asks the project's host to do, and how it went.

A service cannot restart itself, let alone upgrade, so the API writes the request
down and the helper process on the host runs it (:mod:`phlo.hostjobs`). Only an
administrator may ask or look, and only for what is on the list there.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Query, Request
from phlo.alerts import OBSERVATORY, alerts_by_hand, alerts_setting
from phlo.config.env import load_project_env
from phlo.hostjobs import health, store, usage
from phlo.hostjobs.going import Going, how_far
from phlo.hostjobs.helper import JOB_ENV, can_stop
from phlo.hostjobs.kinds import KINDS, UnknownHostJob, checked, kind_of, shown
from phlo.logging import get_logger
from phlo.plugins.discovery.services import ServiceDiscovery
from pydantic import AwareDatetime, Field

from phlo_api.api.operation_controls import (
    audit_operation,
    enforce_rate_limit,
    project_root,
    require_scope,
)
from phlo_api.api.page_origin import why_not_from_here
from phlo_api.errors import (
    BackendUnavailableError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnprocessableInputError,
)
from phlo_api.second_factor import require_factor_to_change_it
from phlo_api.settings import ApiDeploymentSettings
from phlo_api.v1_contract import WireModel

logger = get_logger(__name__)
router = APIRouter(tags=["v1 host jobs"])

_ID = re.compile(r"[0-9a-f]{32}")
_SEEN_WITHIN = timedelta(minutes=2)
# The host reads every five minutes when nobody looks, and a computer fills up slower than that.
_HEALTH_WITHIN = timedelta(minutes=10)
_CHANGES_WITHIN = 60.0
_LOOKS_EVERY = 0.2


class HostHelper(WireModel):
    # Whether the process on the host takes requests now.
    running: bool
    version: str | None


class HostJob(WireModel):
    id: str
    kind: str
    title: str
    details: dict[str, Any]
    asked_by: str
    asked_at: datetime
    state: store.State
    started_at: datetime | None
    finished_at: datetime | None
    # It is not over, and nobody is there to finish it: the helper on the host is gone.
    left_alone: bool
    # Why it did not work, in the command's own words.
    said: str | None
    result: Any
    # Its steps and how far it is. In a list only for what is not over yet.
    going: Going | None


class HostJobs(WireModel):
    helper: HostHelper
    items: list[HostJob]


class HostJobWithLines(HostJob):
    # The end of what the command printed.
    lines: list[str]


class ServicePoint(WireModel):
    """Half an hour of one service: its worst state and the most it used."""

    at: AwareDatetime
    mark: usage.ServiceMark
    memory_bytes: int | None
    cpu_percent: float | None


class ServiceUsage(WireModel):
    service: str
    running: bool
    # Working, with problems, not working, or not meant to run now.
    mark: usage.ServiceMark
    about: str | None
    since: AwareDatetime | None
    memory_bytes: int | None
    memory_limit_bytes: int | None
    # Little of the memory it may use is left.
    close_to_limit: bool
    # Of one processor core, so two busy cores are 200.
    cpu_percent: float | None
    # The services beside it that it cannot work without.
    needs: list[str]
    # Someone stopped it, so nothing is wrong with it.
    stopped: bool
    # It runs, and a page may stop it.
    can_stop: bool
    # The pages themselves need it, so they do not stop it.
    carries_pages: bool
    # The last 24 hours, oldest first. A half hour nobody looked at is left out.
    history: list[ServicePoint]


class HostServices(WireModel):
    # Nothing yet when the helper has only just been asked to look, or is not there.
    seen_at: AwareDatetime | None
    items: list[ServiceUsage]


class MachineMemory(WireModel):
    total_bytes: int | None
    # Without what the system would give back at once.
    used_bytes: int | None
    mark: health.HealthMark


class MachineProcessor(WireModel):
    # Of all cores together, so 100 is everything there is.
    percent: float | None
    # Never bad: a busy processor is slow, and nothing fails.
    mark: health.HealthMark


class MachineDisk(WireModel):
    # The disk with the project's folder, or the one where containers keep their data.
    id: health.DiskId
    total_bytes: int | None
    free_bytes: int | None
    mark: health.HealthMark


class MachinePoint(WireModel):
    """Half an hour of one machine: the most it used, and the least that was left."""

    at: AwareDatetime
    memory_bytes: int | None
    cpu_percent: float | None
    # By disk.
    free_bytes: dict[str, int]


class Machine(WireModel):
    # The computer itself, or the machine of the containers where that is another one.
    id: health.MachineId
    # The worst of its memory and disks. A processor does not run out.
    mark: health.HealthMark
    cores: int | None
    memory: MachineMemory
    processor: MachineProcessor
    disks: list[MachineDisk]
    # The last 24 hours, oldest first. A half hour nobody looked at is left out.
    history: list[MachinePoint]


class HostHealth(WireModel):
    # Nothing when the host has not looked lately, or its helper is not there.
    seen_at: AwareDatetime | None
    # Fine, getting full, as good as full, or not known: the worst of the machines.
    mark: health.HealthMark
    # The computer first. There is a second one where containers run in a virtual machine.
    machines: list[Machine]


class Alerts(WireModel):
    on: bool
    # Where they go, without what is secret in it. Known when they were turned on from here.
    to: str | None
    # Whether an address of someone's own is among the places.
    away: bool
    # Whether the list behind the bell in Observatory is.
    observatory: bool
    # phlo.yaml has a setting of its own, which these pages leave alone.
    by_hand: bool


class HostLook(WireModel):
    helper: HostHelper
    # When this was so. Nothing yet when the host has only just been asked.
    seen_at: AwareDatetime | None
    # Whether a newer answer is on its way.
    looking: bool
    # Why the host could not tell, in the command's own words.
    said: str | None
    result: Any


class NewHostJob(WireModel):
    kind: str = Field(min_length=1, max_length=64)
    details: dict[str, Any] = Field(default_factory=dict)


def job_wire(
    job: store.Job, helper: store.HelperState | None, going: Going | None = None
) -> dict[str, Any]:
    try:
        title = kind_of(job.kind).title
    except UnknownHostJob:
        title = job.kind
    there = helper is not None and helper.is_there
    return {
        **job.model_dump(exclude={"version"}),
        "title": title,
        "left_alone": job.state not in store.OVER and not there,
        "going": going,
    }


def jobs_wire(root: Path, limit: int) -> list[dict[str, Any]]:
    """The latest requests, and how far those are that are not over."""
    helper, jobs = store.helper_state(root), store.recent(root, max(limit, 50))
    return [
        job_wire(job, helper, None if job.state in store.OVER else how_far(root, job, jobs))
        for job in jobs[:limit]
    ]


@router.get("/host-services", response_model=HostServices)
async def v1_host_services(request: Request) -> dict[str, Any]:
    """How each service is and what it uses, now and over the last 24 hours."""
    require_scope(request, "lakehouse:read")
    root = project_root()
    await asyncio.to_thread(usage.someone_looks, root)
    seen = await asyncio.to_thread(usage.last_seen, root)
    if seen is None or datetime.now(UTC) - seen.seen_at > _SEEN_WITHIN:
        return {"seen_at": None, "items": []}
    past = await asyncio.to_thread(usage.last_day, root)
    return {
        "seen_at": seen.seen_at,
        "items": [
            {
                **item.model_dump(exclude={"page"}),
                "close_to_limit": item.close_to_limit,
                "history": [point.model_dump() for point in past.get(item.service, [])],
            }
            for item in seen.services
        ],
    }


@router.get("/host-health", response_model=HostHealth)
async def v1_host_health(request: Request, look: bool = Query(default=True)) -> dict[str, Any]:
    """How much memory, processor and disk is left, now and over the last 24 hours.

    The host reads this every five minutes, and every ten seconds while someone asks here.
    With ``look`` off the question does not count as such, for a mark that is on every page.
    """
    require_scope(request, "lakehouse:read")
    root = project_root()
    if look:
        await asyncio.to_thread(usage.someone_looks, root)
    seen = await asyncio.to_thread(health.last_health, root)
    if seen is None or datetime.now(UTC) - seen.seen_at > _HEALTH_WITHIN:
        return {"seen_at": None, "mark": "unknown", "machines": []}
    past = await asyncio.to_thread(usage.machines_last_day, root)
    return {
        "seen_at": seen.seen_at,
        "mark": health.worst(machine.mark for machine in seen.machines),
        "machines": [
            {
                **machine.model_dump(),
                "mark": machine.mark,
                "history": [point.model_dump() for point in past.get(machine.id, [])],
            }
            for machine in seen.machines
        ],
    }


def _last_address(root: Path) -> store.Job | None:
    """The job that chose the address in use. Observatory is a place too, and has none."""
    return next(
        (
            job
            for job in store.recent(root, 300)
            if (job.kind, job.state) == ("alerts.on", "done")
            and job.details.get("place") != OBSERVATORY
        ),
        None,
    )


@router.get("/alerts", response_model=Alerts)
async def v1_alerts(request: Request) -> dict[str, Any]:
    """Whether phlo tells someone when something goes wrong, and where."""
    require_scope(request, "admin")
    root = project_root()
    setting = await asyncio.to_thread(alerts_setting, root)
    by_hand = setting is not None and alerts_by_hand(setting)
    places = setting.to if setting is not None else []
    away = any(place != OBSERVATORY for place in places)
    done = await asyncio.to_thread(_last_address, root)
    result = done.result if done and isinstance(done.result, dict) else {}
    label = result.get("label")
    return {
        "on": setting is not None,
        "by_hand": by_hand,
        "to": label if away and not by_hand and isinstance(label, str) else None,
        "away": away,
        "observatory": OBSERVATORY in places,
    }


@router.get("/host-jobs", response_model=HostJobs)
async def v1_host_jobs(
    request: Request, limit: int = Query(default=20, ge=1, le=100)
) -> dict[str, Any]:
    """Whether the host takes requests, and what it did lately."""
    require_scope(request, "admin")
    root = project_root()
    state, jobs = await asyncio.gather(
        asyncio.to_thread(store.helper_state, root),
        asyncio.to_thread(jobs_wire, root, limit),
    )
    return {"helper": helper_wire(state), "items": jobs}


def helper_wire(state: store.HelperState | None) -> dict[str, Any]:
    return {
        "running": bool(state and state.is_there),
        "version": state.version if state else None,
    }


@router.get("/host-looks/{kind}", response_model=HostLook)
async def v1_host_look(
    request: Request,
    kind: str,
    name: str | None = Query(default=None, max_length=128),
    changes: list[str] = Query(default=[], max_length=100),
    packages: list[str] = Query(default=[], max_length=20),
) -> dict[str, Any]:
    """What the host saw when it last looked, such as which backups there are.

    ``name`` says at which one, for a look at a single thing such as a tool. ``changes`` are
    the settings someone may change, for a look at what that does, and ``packages`` those that
    someone may install.

    It looks only while someone asks here, so the first answer can be empty.
    """
    auth = require_scope(request, "admin")
    if not store.looks(kind):
        raise NotFoundError("The lakehouse's computer does not look at that.")
    root = project_root()
    state = await asyncio.to_thread(store.helper_state, root)
    details = {
        **({} if name is None else {"name": name}),
        **({"changes": changes} if changes else {}),
        **({"packages": packages} if packages else {}),
    }
    try:
        answer, looking = await asyncio.to_thread(store.look, root, kind, details, auth["subject"])
    except UnknownHostJob as exc:
        raise UnprocessableInputError(str(exc)) from exc
    return {
        "helper": helper_wire(state),
        "seen_at": answer.finished_at if answer else None,
        "looking": looking,
        "said": answer.said if answer else None,
        "result": answer.result if answer else None,
    }


_HELPER_STARTS_WITHIN = 30.0


def can_start_helper() -> bool:
    """Whether the API is on the lakehouse's computer itself, where the helper has to run."""
    return ApiDeploymentSettings().on_host


def _start_helper(root: Path) -> str | None:
    """Start it as someone in the project's folder would. Why it did not work, or None."""
    api = ServiceDiscovery().get_service("phlo-api")
    # Without what is the API's own, which the helper's commands would take for theirs, and
    # without the project's settings and secrets. They read those from its files, where a
    # change counts at once; what the API started with would win over them.
    own = {
        JOB_ENV,
        *((api.dev or {}).get("environment") or {} if api else {}),
        *load_project_env(root, include_os=False),
    }
    environment = {name: value for name, value in os.environ.items() if name not in own}
    try:
        done = subprocess.run(
            [sys.executable, "-m", "phlo", "helper", "start", "--json"],
            cwd=root,
            env=environment,
            capture_output=True,
            text=True,
            timeout=_HELPER_STARTS_WITHIN,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("host_helper_not_started", error=str(exc))
        return "It did not start in time."
    if done.returncode == 0:
        return None
    logger.warning("host_helper_not_started", said=done.stderr[-2000:])
    try:
        return " ".join(json.loads(done.stderr[done.stderr.index("{") :])["errors"])
    except (ValueError, KeyError, TypeError):
        return "Its log in .phlo/host-jobs says why."


@router.post("/host-helper", response_model=HostHelper)
async def v1_host_helper_start(request: Request) -> dict[str, Any]:
    """Start the process on the host that does what pages ask for.

    Only an API that runs on that computer itself can. One in a container cannot reach it.
    """
    auth = require_scope(request, "admin")
    enforce_rate_limit(auth["subject"], "host_jobs.ask")
    if not can_start_helper():
        raise ConflictError(
            "The API runs in a container, so it cannot start anything on the lakehouse's computer. "
            "Run `phlo helper start` there."
        )
    root = project_root()
    audit_operation(
        operation="host_helper.start", target="helper", dry_run=False, auth=auth, payload={}
    )
    if why := await asyncio.to_thread(_start_helper, root):
        raise ConflictError(f"phlo's helper did not start. {why}")
    return helper_wire(await asyncio.to_thread(store.helper_state, root))


async def require_helper() -> None:
    """Refuse when the lakehouse's computer takes no requests now."""
    state = await asyncio.to_thread(store.helper_state, project_root())
    if state is None or not state.is_there:
        # Kept, it would run whenever the helper comes back, long after anyone expects it.
        raise ConflictError(
            "Nothing on the lakehouse's computer is taking requests. "
            "Run `phlo helper start` there, then try again."
        )


async def ask_host(
    auth: dict[str, Any], kind: str, details: dict[str, Any], *, seal: bool = True
) -> dict[str, Any]:
    """Ask the host for something on the list, for someone who may.

    ``seal`` is off where the caller puts a fuller event in the audit log itself.
    """
    enforce_rate_limit(auth["subject"], "host_jobs.ask")
    await require_helper()
    root = project_root()
    try:
        listed, fitting = checked(kind, details)
    except UnknownHostJob as exc:
        raise UnprocessableInputError(str(exc)) from exc
    # Written down first, so nothing starts that the audit log does not have.
    await asyncio.to_thread(
        audit_operation,
        operation=f"host_jobs.{listed.name}",
        target=fitting.names_it or "project",
        dry_run=False,
        auth=auth,
        payload=shown(fitting),
        result={"outcome": "asked"},
        seal=seal and not listed.looks,
    )
    asked_by = auth.get("name", auth["subject"])
    job = await asyncio.to_thread(store.ask, root, kind, details, asked_by)
    return job_wire(job, await asyncio.to_thread(store.helper_state, root))


async def finished_on_host(
    job_id: str, *, then: str, code: str, seconds: float = _CHANGES_WITHIN
) -> store.Job:
    """Wait until the host is done with a request. ``then`` says where to look for it later."""
    root = project_root()
    until = asyncio.get_running_loop().time() + seconds
    while asyncio.get_running_loop().time() < until:
        job = await asyncio.to_thread(store.find, root, job_id)
        if job is not None and job.state in store.OVER:
            return job
        await asyncio.sleep(_LOOKS_EVERY)
    raise BackendUnavailableError(
        f"The host is busy with something else, and makes this change after that. {then}",
        code=code,
    )


@router.post("/host-jobs", response_model=HostJob, status_code=202)
async def v1_host_job_ask(request: Request, body: NewHostJob) -> dict[str, Any]:
    """Ask the host for something on the list. It starts within a second or so.

    What hands out a shell or a password is only for the lakehouse's own computer.
    """
    auth = require_scope(request, "admin")
    kind = KINDS.get(body.kind)
    if kind is not None and kind.own_route:
        raise UnprocessableInputError(f"{kind.title}: this has a route of its own. Use that one.")
    if kind is not None and kind.only_here:
        await _require_this_computer(request, auth)
    if body.kind == "settings.set":
        require_factor_to_change_it(request, body.details.get("changes"))
    return await ask_host(auth, body.kind, body.details)


async def _require_this_computer(request: Request, auth: dict[str, Any]) -> None:
    if why := await asyncio.to_thread(why_not_from_here, request, auth, project_root()):
        raise ForbiddenError(f"This works only at the lakehouse's own computer. {why}")


@router.get("/host-jobs/{job_id}", response_model=HostJobWithLines)
async def v1_host_job(
    request: Request, job_id: str, last: int = Query(default=200, ge=1, le=2000)
) -> dict[str, Any]:
    """One request: how it is going, and what the command says."""
    auth = require_scope(request, "admin")
    root = project_root()
    job = await asyncio.to_thread(store.find, root, job_id) if _ID.fullmatch(job_id) else None
    if job is None:
        raise NotFoundError("There is no such request.")
    if job.kind in KINDS and KINDS[job.kind].private:
        await _require_this_computer(request, auth)
    helper = await asyncio.to_thread(store.helper_state, root)
    printed = await asyncio.to_thread(store.lines, root, job.id, last)
    going = await asyncio.to_thread(how_far, root, job)
    return {**job_wire(job, helper, going), "lines": printed}


@router.post("/host-jobs/{job_id}/stop", response_model=HostJob, status_code=202)
async def v1_host_job_stop(request: Request, job_id: str) -> dict[str, Any]:
    """Stop a request that waits, or one that can put right what it began.

    The command hears it as Ctrl-C, and ends within some seconds.
    """
    auth = require_scope(request, "admin")
    enforce_rate_limit(auth["subject"], "host_jobs.stop")
    root = project_root()
    job = await asyncio.to_thread(store.find, root, job_id) if _ID.fullmatch(job_id) else None
    if job is None:
        raise NotFoundError("There is no such request.")
    if not await asyncio.to_thread(can_stop, root, job):
        raise ConflictError(
            "This is over already."
            if job.state in store.OVER
            else "This cannot be stopped half way. It ends by itself."
        )
    audit_operation(
        operation="host_jobs.stop",
        target=job.kind,
        dry_run=False,
        auth=auth,
        payload={"id": job_id},
    )
    await asyncio.to_thread(store.ask_to_stop, root, job.id)
    helper = await asyncio.to_thread(store.helper_state, root)
    return job_wire(job, helper, await asyncio.to_thread(how_far, root, job))
