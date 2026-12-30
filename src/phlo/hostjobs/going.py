"""How a job is going, for a page: its steps with their times, and what usually follows.

A command notes only what it begins (:mod:`phlo.hostjobs.steps`). What comes next and how
long that takes is what the last job of the same kind did.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field

from phlo.hostjobs import store
from phlo.hostjobs.helper import can_stop
from phlo.hostjobs.kinds import KINDS, ATool, Services
from phlo.hostjobs.steps import Progress, ServiceNow, numbered

if TYPE_CHECKING:
    from pathlib import Path

StepState = Literal["worked", "running", "failed", "stopped", "coming", "not_reached"]
# A step that takes longer than it did is not done yet.
_NEARLY = 0.95
# What these do depends on the service, and a small one says nothing about a large one.
_EACH_ITS_OWN = (ATool, Services)


# What is sent always has each field, and the API's description says so.
_ALL_SENT = ConfigDict(json_schema_serialization_defaults_required=True)


class StepGoing(BaseModel):
    """One step: done, at hand, or still to come."""

    model_config = _ALL_SENT

    name: str
    about: str | None = None
    state: StepState
    started_at: datetime | None = None
    seconds: float | None = Field(default=None, ge=0)
    # How long it took the last time.
    usual_seconds: float | None = Field(default=None, ge=0)


class Going(BaseModel):
    """How far a job is."""

    model_config = _ALL_SENT

    steps: list[StepGoing] = []
    services: list[ServiceNow] = []
    fetched_bytes: int | None = None
    fetching_bytes: int | None = None
    # Whether these are all the steps, so that a page can count them.
    all_known: bool = False
    # Between 0 and 1. None when nothing says how much there is to do.
    share: float | None = None
    usual_seconds: float | None = None
    can_stop: bool = False
    # Someone asked for that, and it is not over yet.
    stopping: bool = False


def _seconds(start: datetime, end: datetime) -> float:
    return max((end - start).total_seconds(), 0.0)


def _before(root: Path, job: store.Job, jobs: list[store.Job]) -> store.Job | None:
    """The last job that did the same and worked."""
    kind = KINDS.get(job.kind)
    each_its_own = kind is not None and kind.details in _EACH_ITS_OWN
    did = [
        other
        for other in jobs
        if other.kind == job.kind and other.state == "done" and other.asked_at < job.asked_at
    ]
    same = [other for other in did if other.details == job.details]
    # One of before phlo noted steps says nothing.
    return next(
        (
            other
            for other in (same if each_its_own else [*same, *did])
            if store.progress(root, other.id).steps
        ),
        None,
    )


def _so_far(job: store.Job, noted: Progress, now: datetime) -> list[StepGoing]:
    ends = {"done": "worked", "failed": "failed", "running": "running", "waiting": "running"}
    found = []
    for step in noted.steps:
        over = step.ended_at is not None
        state = step.state if over else ends.get(job.state, "stopped")
        ended = step.ended_at or job.finished_at or now
        found.append(
            StepGoing.model_validate(
                {
                    "name": step.name,
                    # What it was doing last says nothing once it is done.
                    "about": None if state == "worked" else step.about,
                    "state": state,
                    "started_at": step.started_at,
                    "seconds": _seconds(step.started_at, ended),
                }
            )
        )
    return found


def _share(
    steps: list[StepGoing], fetched: int | None, fetching: int | None, *, timed: bool
) -> float | None:
    if len(steps) < 2:
        return None
    # Without times, each step counts as much as another.
    weights = [step.usual_seconds or 0.0 if timed else 1.0 for step in steps]
    whole = sum(weights)
    if whole <= 0:
        return None
    done = 0.0
    for step, weight in zip(steps, weights, strict=True):
        if step.state in {"worked", "failed", "stopped"}:
            done += weight
        elif step.state == "running":
            part = fetched / fetching if fetched and fetching else 0.0
            if timed and step.usual_seconds:
                part = max(part, (step.seconds or 0.0) / step.usual_seconds)
            done += weight * min(part, _NEARLY)
    return min(done / whole, 1.0)


def how_far(root: Path, job: store.Job, jobs: list[store.Job] | None = None) -> Going:
    """How a job is going now, or how it went.

    ``jobs`` are the latest ones, for a caller that has read them already.
    """
    now = datetime.now(UTC)
    noted = store.progress(root, job.id)
    steps = _so_far(job, noted, now)
    earlier = _before(root, job, store.recent(root) if jobs is None else jobs)
    last_time = _so_far(earlier, store.progress(root, earlier.id), now) if earlier else []
    last_names = numbered([step.name for step in last_time])
    took = {name: step.seconds for name, step in zip(last_names, last_time, strict=True)}
    begun = set(numbered([step.name for step in steps]))
    went_wrong = any(step.state == "failed" for step in steps)
    coming = (
        noted.coming
        if noted.planned
        else [name for name, time in last_names if (name, time) not in begun]
    )
    if job.state == "done" or (went_wrong and job.state == "running"):
        # After a failure it goes back, and nobody can say with how many steps.
        coming = []
    after: StepState = "not_reached" if job.state in store.OVER else "coming"
    steps = [*steps, *(StepGoing(name=name, state=after) for name in coming)]
    steps = [
        step.model_copy(update={"usual_seconds": took.get(name)})
        for name, step in zip(numbered([step.name for step in steps]), steps, strict=True)
    ]
    going = job.state == "running"
    all_known = job.state in store.OVER or (
        not went_wrong and (noted.planned or begun <= took.keys() and bool(took))
    )
    timed = bool(took) and all(step.usual_seconds is not None for step in steps)
    usual = (
        _seconds(earlier.started_at, earlier.finished_at)
        if earlier and earlier.started_at and earlier.finished_at
        else None
    )
    return Going(
        steps=steps,
        services=noted.services,
        fetched_bytes=noted.fetched_bytes if going else None,
        fetching_bytes=noted.fetching_bytes if going else None,
        all_known=all_known,
        share=_share(steps, noted.fetched_bytes, noted.fetching_bytes, timed=timed)
        if going and all_known
        else None,
        usual_seconds=usual,
        can_stop=can_stop(root, job),
        stopping=job.state not in store.OVER and store.asked_to_stop(root, job.id),
    )
