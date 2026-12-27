"""One backfill: how far it is day by day, what failed in it, and stopping all of it."""

from __future__ import annotations

from collections import Counter
from time import monotonic

from fastapi import APIRouter, HTTPException, Query, Request
from phlo.orchestrators.backfill_stops import note_stop
from pydantic import AwareDatetime, Field

from phlo_api.activity import (
    ActivityRun,
    BackfillProgress,
    Hours,
    RunState,
    Scene,
    history,
    read_scene,
)
from phlo_api.api import operation_controls, v1_jobs
from phlo_api.api.v1 import _target
from phlo_api.api.v1_activity import problem_words
from phlo_api.api.v1_run_story import launched_by
from phlo_api.backfills import Entry, Part, entries
from phlo_api.errors import ConflictError, NotFoundError, PhloApiError
from phlo_api.observatory_api import run_action_contract
from phlo_api.v1_contract import Environment, WireModel

router = APIRouter(tags=["v1 activity"])

_MONTH = 720
# A request that stops hundreds of runs answers before a proxy gives up on it.
_STOPS_FOR_SECONDS = 15.0


class BackfillPart(WireModel):
    """One day or other partition of a backfill."""

    partition: str
    state: RunState
    # Its latest run, if it has one yet.
    run_id: str | None
    reason: str | None


class BackfillTable(WireModel):
    """A table that a backfill builds once and not for each day."""

    asset_id: str
    state: RunState
    run_id: str


class BackfillReason(WireModel):
    id: str
    title: str
    count: int = Field(ge=1)


class BackfillDetail(WireModel):
    env: Environment
    observed_at: AwareDatetime
    run: ActivityRun
    progress: BackfillProgress
    # Someone stopped it, and what was running then is not over yet.
    stopping: bool
    launched_by: str | None
    parts: list[BackfillPart]
    rest: list[BackfillTable]
    # Why days failed that still lack their data, the most common first.
    reasons: list[BackfillReason]
    retry_run_ids: list[str]
    # It was stopped, and a command that did not hear of that still starts its days.
    goes_on_regardless: bool


class BackfillCancelRequest(WireModel):
    idempotency_key: str = Field(min_length=1, max_length=200)
    confirmed: bool = False


class BackfillCancelResult(WireModel):
    env: Environment
    backfill_id: str
    # How many runs this request stopped, and how many are left for the next one.
    stopped: int = Field(ge=0)
    left: int = Field(ge=0)
    problem: str | None


async def _find(
    request: Request, env: Environment, backfill_id: str, hours: int, allowed: frozenset[str]
) -> tuple[Scene, Entry]:
    target = _target(request, env, allowed_query=allowed)
    scene = await read_scene(request, env, target, hours, allowed)
    for entry in entries(scene):
        if entry.whole is not None and entry.id == backfill_id:
            return scene, entry
    raise NotFoundError("There is no such load in the chosen time.")


def _part(part: Part, entry: Entry) -> BackfillPart:
    shown = max(part.runs, key=lambda seen: seen.run.created_at, default=None)
    failed = {seen.run.run_id for seen in entry.failed}
    why = [seen for seen in part.runs if seen.run.run_id in failed and seen.why]
    return BackfillPart(
        partition=part.partition,
        state="cancelled" if shown is None and entry.given_up else part.state,
        run_id=shown.run.run_id if shown else None,
        reason=why[0].why[0].title if why else None,
    )


@router.get("/run-activity/backfills/{backfill_id}", response_model=BackfillDetail)
async def v1_backfill(
    request: Request, backfill_id: str, env: Environment = Query(), hours: Hours = _MONTH
) -> BackfillDetail:
    """One load of many days, with how each day of it went."""
    scene, entry = await _find(request, env, backfill_id, hours, frozenset({"env", "hours"}))
    progress = entry.progress()
    if progress is None:
        raise NotFoundError("There is no such load in the chosen time.")
    titles: dict[str, str] = {}
    counts: Counter[str] = Counter()
    for seen in entry.failed:
        for reason in {reason.id: reason for reason in seen.why}.values():
            titles[reason.id] = reason.title
            counts[reason.id] += 1
    return BackfillDetail(
        env=env,
        observed_at=scene.observed_at,
        run=entry.summary(scene),
        progress=progress,
        stopping=entry.stopping,
        launched_by=launched_by(entry.runs[-1].run),
        parts=[_part(part, entry) for part in entry.parts],
        rest=[
            BackfillTable(asset_id=asset, state=state, run_id=seen.run.run_id)
            for asset, (state, seen) in entry.rest.items()
        ],
        reasons=[
            BackfillReason(id=reason_id, title=titles[reason_id], count=count)
            for reason_id, count in counts.most_common()
        ],
        # A day that is being loaded again needs no other try.
        retry_run_ids=[seen.run.run_id for seen in entry.failed if seen.state == "failed"],
        goes_on_regardless=entry.goes_on_regardless and not entry.over,
    )


@router.post("/run-activity/backfills/{backfill_id}/cancel", response_model=BackfillCancelResult)
async def v1_backfill_cancel(
    request: Request, backfill_id: str, payload: BackfillCancelRequest, env: Environment = Query()
) -> BackfillCancelResult:
    """Stop a load of many days: what waits for its turn first, and then what runs.

    Hundreds of runs can take longer than one request, so ask again while some are left.
    """
    auth = operation_controls.require_scope(request, "lakehouse:operate")
    operation_controls.enforce_rate_limit(auth["subject"], "backfill_cancel")
    v1_jobs._require_single_replica_actions()
    run_action_contract.require_idempotency_key(payload.idempotency_key)
    if not payload.confirmed:
        raise HTTPException(status_code=422, detail="Stopping a load requires confirmation.")
    _, entry = await _find(request, env, backfill_id, _MONTH, frozenset({"env"}))
    if entry.unstarted and not entry.given_up:
        # A command starts its days one after the other. Told to stop, it cancels its run itself.
        try:
            note_stop(operation_controls.project_root(), backfill_id)
        except OSError as exc:
            raise ConflictError(
                "The command that starts these days could not be told to stop. "
                "Press Ctrl-C where it runs."
            ) from exc
        return BackfillCancelResult(
            env=env,
            backfill_id=backfill_id,
            stopped=len(entry.unfinished),
            left=0,
            problem=None,
        )
    left = [seen.run for seen in entry.unfinished if seen.run.status != "CANCELING"]
    stopped, problem = 0, None
    until = monotonic() + _STOPS_FOR_SECONDS
    while left and problem is None and monotonic() < until:
        run = left.pop(0)
        try:
            outcome = await v1_jobs._act_on_run(
                request,
                run.run_id,
                v1_jobs.RunActionRequest(
                    idempotency_key=f"{payload.idempotency_key}:{run.run_id}"[:256],
                    expected_status=run.status,
                    dry_run=False,
                    confirmed=True,
                ),
                env,
                "cancel",
                auth,
            )
            refused = outcome.status != "accepted"
            words = "The orchestrator did not stop it."
        except (HTTPException, PhloApiError) as exc:
            refused, words = True, problem_words(exc)
        if not refused:
            stopped += 1
            continue
        # It started or ended meanwhile, or went with another run of its launch.
        now, _ = await v1_jobs._run_detail(request, env, run.run_id, 1)
        if now.status == run.status:
            problem = words
        elif now.status in {"QUEUED", "STARTING", "STARTED"}:
            left.append(now)
    # The page reads the load again at once.
    history(_target(request, env, allowed_query=frozenset({"env"}))).stale()
    return BackfillCancelResult(
        env=env, backfill_id=backfill_id, stopped=stopped, left=len(left), problem=problem
    )
