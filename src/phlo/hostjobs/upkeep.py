"""phlo's own jobs and their times: looking for a newer phlo, and backups.

The helper on the host has the clock (:class:`Clock`). It is there on every stack and goes
on while a backup stops the services, so these jobs are never among the runs of the
orchestrator. Pages and commands read what is here with :func:`overview`.

A job whose time came while phlo was off runs once, some minutes after phlo is back.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError

from phlo import cron
from phlo.config.project import project_model_now
from phlo.config_schema import NEVER, ProjectConfig
from phlo.hosting.machine import on_host
from phlo.hostjobs import store
from phlo.logging import get_logger

logger = get_logger(__name__)

#: Who asked for a job whose time came.
ASKED_BY = "phlo"
_KEPT = store.RECORDS / "upkeep.json"
_EVERY = timedelta(seconds=10)
# How long phlo has to be back before it catches up. The services and the network start then.
_SETTLE = timedelta(minutes=5)
# More than this between two looks, and the computer slept.
_SLEPT = timedelta(minutes=2)


@dataclass(frozen=True, slots=True)
class UpkeepJob:
    """One thing that phlo does by itself for the project."""

    name: str
    title: str
    about: str
    # What the helper runs, of :mod:`phlo.hostjobs.kinds`.
    kind: str
    # When it runs, from phlo.yaml. None while it is off.
    cron: Callable[[ProjectConfig], str | None]
    # When it runs for someone who turns it on and names no time.
    usual: str
    # What it says of a time that worked, from what its command answered.
    outcome: Callable[[dict[str, Any]], str | None]
    # The first time does not wait for the clock.
    soon: bool = False


def _updates(config: ProjectConfig) -> str | None:
    return None if config.upkeep.updates == NEVER else config.upkeep.updates


def _found(result: dict[str, Any]) -> str | None:
    if result.get("newer"):
        return f"There is a newer phlo: {result.get('newest')}."
    return f"{result.get('now')} is the newest."


def _backed_up(result: dict[str, Any]) -> str | None:
    if result.get("status") == "skipped":
        return f"It was left out: {result.get('error')}"
    deleted = len((result.get("prune") or {}).get("local", {}).get("deleted") or [])
    return "The backup is whole." + (
        f" {deleted} old one{'' if deleted == 1 else 's'} deleted." if deleted else ""
    )


JOBS: tuple[UpkeepJob, ...] = (
    UpkeepJob(
        "updates",
        "Look for a phlo update",
        "Says when there is a newer phlo. It never installs one.",
        "upgrades.check",
        _updates,
        "0 7 * * *",
        _found,
        soon=True,
    ),
    UpkeepJob(
        "backups",
        "Back up the lakehouse",
        "Makes a backup, checks it and deletes the ones that are too old.",
        "backups.run",
        lambda config: config.backup.schedule,
        "0 2 * * *",
        _backed_up,
    ),
)


def find_job(name: str) -> UpkeepJob | None:
    """The job of that name."""
    return next((job for job in JOBS if job.name == name), None)


class LastTime(BaseModel):
    """How a job went the last time. It outlives the record of the helper's job."""

    job_id: str
    state: store.State
    started_at: datetime | None
    finished_at: datetime | None
    said: str | None = None
    # Of the last time that it worked, and the phlo that did it.
    result: Any = None
    version: str | None = None


class _Times(BaseModel):
    cron: str
    # Times before this do not count: the job was not on then.
    since: datetime | None
    started_for: datetime | None = None


class _Kept(BaseModel):
    times: dict[str, _Times] = Field(default_factory=dict)
    last: dict[str, LastTime] = Field(default_factory=dict)


def _read(root: Path) -> _Kept:
    with contextlib.suppress(OSError, ValidationError):
        return _Kept.model_validate_json((root / _KEPT).read_text("utf-8"))
    return _Kept()


def done_elsewhere(root: Path, config: ProjectConfig, job: UpkeepJob) -> str | None:
    """Why this computer leaves a job alone although it has a time."""
    if config.host is None:
        return None
    if job.name == "backups":
        return f"The machine {config.host.name} makes them."
    if on_host(root):
        return "This machine runs the phlo that was deployed to it."
    return None


class Clock:
    """Says which jobs are due. The helper asks it all the time and runs them."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._kept = _read(root)
        self._looked_at: datetime | None = None
        self._settled_at: datetime | None = None

    def due(self, now: datetime) -> list[tuple[UpkeepJob, datetime]]:
        """The jobs whose time came, each with that time."""
        before = self._looked_at
        if before is not None and timedelta(0) <= now - before < _EVERY:
            return []
        if before is None or not timedelta(0) <= now - before < _SLEPT:
            self._settled_at = now + _SETTLE
            before = now
        self._looked_at = now
        try:
            config = project_model_now(self.root)
        except ValueError:
            return []  # Someone is at work on phlo.yaml.
        found = []
        for job in JOBS:
            text = None if done_elsewhere(self.root, config, job) else job.cron(config)
            if text is None:
                if self._kept.times.pop(job.name, None):
                    self._write()
                continue
            slot = self._slot(job, text, ZoneInfo(config.timezone), now)
            if slot and (slot > before or self._settled_at is None or now >= self._settled_at):
                found.append((job, slot))
        return found

    def _slot(self, job: UpkeepJob, text: str, zone: ZoneInfo, now: datetime) -> datetime | None:
        """The time that was missed or has just come, or None when the job is up to date."""
        times = self._kept.times.get(job.name)
        if times is None or times.cron != text:
            first = job.soon and job.name not in self._kept.last
            times = _Times(cron=text, since=None if first else now)
            self._kept.times[job.name] = times
            self._write()
        slot = cron.parse(text).latest_instant(now, zone)
        last = self._kept.last.get(job.name)
        by_hand = last.started_at if last and last.state == "done" else None
        handled = [moment for moment in (times.since, times.started_for, by_hand) if moment]
        return None if handled and slot <= max(handled) else slot

    def started(self, job: UpkeepJob, slot: datetime) -> None:
        """Note that the job of this time began, so that it does not begin twice."""
        if times := self._kept.times.get(job.name):
            times.started_for = slot
            self._write()

    def finished(self, done: store.Job) -> None:
        """Keep how a job went, also when a person asked for it."""
        job = next((job for job in JOBS if job.kind == done.kind), None)
        if job is None:
            return
        # What was found stays true when the next look does not work.
        before = self._kept.last.get(job.name)
        found = done if done.state == "done" or before is None else before
        self._kept.last[job.name] = LastTime(
            job_id=done.id,
            state=done.state,
            started_at=done.started_at,
            finished_at=done.finished_at,
            said=done.said,
            result=found.result,
            version=found.version,
        )
        self._write()

    def _write(self) -> None:
        try:
            store.write_private(self.root / _KEPT, self._kept.model_dump_json(indent=2))
        except OSError:
            logger.warning("upkeep_not_written", exc_info=True)


# -- for pages and commands ------------------------------------------------------------


def is_wanted(root: Path) -> bool:
    """Whether a project without Observatory needs the helper too, to do these jobs."""
    config = project_model_now(root)
    return config.backup.schedule is not None and config.host is None


def overview(root: Path, now: datetime | None = None) -> dict[str, Any]:
    """Every job: when it runs, how it went, and a newer phlo if one was found."""
    now = now or datetime.now(UTC)
    config, kept = project_model_now(root), _read(root)
    zone = ZoneInfo(config.timezone)
    state = store.helper_state(root)
    there = bool(state and state.is_there)
    going = {
        job.kind: job
        for job in store.everything(root, 50)
        if there and job.state in ("waiting", "running")
    }
    jobs = []
    for job in JOBS:
        text, last = job.cron(config), kept.last.get(job.name)
        at_work = going.get(job.kind)
        jobs.append(
            {
                "name": job.name,
                "title": job.title,
                "about": job.about,
                "kind": job.kind,
                "cron": text,
                "usual": job.usual,
                "when": (cron.in_words(text) or f"on the schedule {text}") if text else None,
                "next_at": cron.parse(text).next_instant(now, zone) if text else None,
                "elsewhere": done_elsewhere(root, config, job),
                "going": at_work.id if at_work else None,
                "last": _last(job, last) if last else None,
            }
        )
    return {
        "running": there,
        "enabled": config.helper,
        "timezone": zone.key,
        "jobs": jobs,
        "update": _update(kept, state) if config.upkeep.updates != NEVER else None,
    }


def _last(job: UpkeepJob, last: LastTime) -> dict[str, Any]:
    worked = last.state == "done" and isinstance(last.result, dict)
    return {
        **last.model_dump(exclude={"result", "version"}),
        "said": job.outcome(last.result) if worked else last.said,
    }


def _update(kept: _Kept, state: store.HelperState | None) -> dict[str, Any] | None:
    """The newer phlo that was found. What an older phlo found is over, since it was replaced."""
    last = kept.last.get("updates")
    if not (last and state and last.version == state.version):
        return None
    found = last.result if isinstance(last.result, dict) else {}
    return {"now": found["now"], "newest": found["newest"]} if found.get("newer") else None
