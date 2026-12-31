"""Takes what an agent asks for, waits for a person, and does it as that person.

Who asks needs the right themselves, so nobody gets an agent to ask for what they may not
have. Who approves needs it too, and it is their sign-in, their signature and their name in
the audit log. What a person saw on the card is what is kept here, and nothing that a later
request says can change it.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from fastapi import HTTPException, Request
from phlo.config.project import get_default_environment
from phlo.exceptions import PhloConfigError
from phlo.hostjobs import store as host_store
from phlo.logging import get_logger

from phlo_api.actions import kept
from phlo_api.actions.back import way_back
from phlo_api.actions.before import differences, file_now
from phlo_api.actions.catalogue import SIGNED, Action, call_of, the_action
from phlo_api.actions.doing import Outcome, do, job_outcome
from phlo_api.actions.doing import kept as small
from phlo_api.actions.giving import as_arguments, what_is_missing, what_it_needs
from phlo_api.actions.levels import level_of, project_levels
from phlo_api.actions.sending import require_right, send
from phlo_api.actions.signing import signed, words_to_sign
from phlo_api.api.authentication import API_TOKENS, get_request_principal, name_of
from phlo_api.api.operation_controls import (
    audit_operation,
    enforce_rate_limit,
    project_root,
    require_scope,
)
from phlo_api.errors import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    PhloApiError,
    UnprocessableInputError,
)
from phlo_api.second_factor import lacks_factor, takes_factor

logger = get_logger(__name__)

MOST_STEPS = 12
_MOST_WAITING = 50
_TOUCHED_EVERY = 10.0
# Whoever waits for a job sees within this that it is over, unless the API stopped.
_NOTICED = timedelta(seconds=10)
# How long the person who approved it can read a token that phlo shows once.
_ONCE_SECONDS = 600.0
REF = "$ref"
_WHAT_IT_IS_DONE_TO = (
    "name",
    "table",
    "model",
    "title",
    "path",
    "asset_id",
    "services",
    "tables",
    "command",
    "to",
    "backup",
    "changes",
    "packages",
)

_working: set[asyncio.Task[None]] = set()
_once: dict[tuple[str, int], tuple[float, str, Any]] = {}


@dataclass(frozen=True)
class Asked:
    """One thing that an agent wants done."""

    action: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Given:
    """What only a person can add to the step that comes next."""

    # Why they sign it, in their own words.
    words: str | None = None
    secrets: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Someone:
    subject: str
    name: str


def store() -> kept.RequestStore:
    return kept.RequestStore(project_root())


def someone(request: Request) -> Someone:
    principal = get_request_principal(request)
    if principal is None:
        return Someone("development:anonymous", "Someone")
    return Someone(principal.subject, name_of(principal) or principal.subject)


def sees_all(request: Request) -> bool:
    """Whether they may look at what others asked for: those who could do any of it."""
    for scope in ("lakehouse:operate", "project:write"):
        with suppress(HTTPException):
            require_scope(request, scope)
            return True
    return False


def require_person(request: Request) -> Someone:
    """Refuse a program: it cannot approve what a program asked for."""
    principal = get_request_principal(request)
    if principal is not None and (
        principal.principal_type != "user" or principal.issuer == API_TOKENS
    ):
        raise ForbiddenError("Only a person who signed in can decide about this, in Observatory.")
    return someone(request)


# -- asking --------------------------------------------------------------------------------


async def ask(
    request: Request,
    steps: Sequence[Asked],
    *,
    title: str | None,
    why: str,
    through: str,
    key: str | None,
    check: bool = False,
    wait: bool = False,
) -> kept.Request:
    """Keep what is asked for. It starts at once when the project lets all of it run.

    With ``check`` nothing is kept or started: it says what would become of it.
    With ``wait`` a person decides, whatever the project lets an agent do.
    """
    who, waiting = someone(request), store()
    enforce_rate_limit(who.subject, "agent_requests.ask")
    if not check and await asyncio.to_thread(waiting.waiting, who.subject) >= _MOST_WAITING:
        raise ConflictError(
            f"{_MOST_WAITING} of your requests wait for a person already. They decide first."
        )
    levels = await asyncio.to_thread(project_levels, project_root())
    found, alone = [], not wait
    for number, one in enumerate(steps, 1):
        action = the_action(request.app, one.action)
        if action.looks:
            # It would be read with the rights of whoever approves, and shown to whoever asks.
            raise UnprocessableInputError(
                f"{action.name} only reads. Do it yourself first, and ask with what it says."
            )
        level = level_of(action, levels)
        if level == "never":
            raise ForbiddenError(
                f"This project never lets an agent do this: {action.title}. A person can.",
                code="never_for_agents",
            )
        step = await _step(request, number, action, one.arguments)
        found.append(step)
        needs_a_person = step.sign_with is not None or bool(step.secrets)
        alone = alone and level == "auto" and not needs_a_person
    now = datetime.now(UTC)
    new = kept.Request(
        id=uuid4().hex,
        title=title or found[0].title,
        why=why,
        asked_by=who.subject,
        asked_name=who.name,
        through=through,
        asked_at=now,
        state="running" if alone else "pending",
        steps=found,
        by_itself=alone,
    )
    if check:
        return new
    _write_down(request, "asked", new)
    request_kept = await asyncio.to_thread(waiting.add, new, key)
    if alone and request_kept.id == new.id:
        _start(request, new.id, Given())
    return request_kept


async def _step(
    request: Request,
    number: int,
    action: Action,
    arguments: Mapping[str, Any],
    *,
    filled: bool = False,
) -> kept.Step:
    """One step as the card shows it, once it is sure that it could be done.

    ``filled`` says that the results of earlier steps are in the arguments already.
    """
    given = dict(arguments)
    if theirs := sorted(given.keys() & {SIGNED, *action.secret_names}):
        raise UnprocessableInputError(
            f"Leave out {', '.join(theirs)}: the person gives that when they approve."
        )
    if "env" in action.takes and "env" not in given:
        given["env"] = usual_environment()
    refers = [] if filled else _refers(given)
    if refers and action.runs in {"file", "command"}:
        raise UnprocessableInputError(
            f"{action.name}: write it out, because a person has to see all of it."
        )
    for text in refers:
        before = text.partition(".")[0]
        if not before.isdigit() or not 1 <= int(before) < number:
            raise UnprocessableInputError(
                f"{action.name}: {text!r} is not the result of an earlier step, such as 1.id."
            )
    sure = action.kind is not None or not refers
    if sure and not refers:
        call = call_of(action, given, key=f"agent-{uuid4().hex}")
    else:
        # What it will be is not known yet, so only the right to do such a thing is.
        call = _roughly(action, given)
    await _allowed(request, action, call)
    was, changes, foretold, words = None, [], None, None
    gives = list(action.secrets)
    if not refers:
        gives, to = await what_it_needs(request, action, given)
        if action.runs == "file":
            was, changes = await file_now(given)
        else:
            changes = to or await differences(request, action, given)
        if action.can_try:
            foretold = await _tried(request, action, given)
        words = await words_to_sign(request, action, given)
    return kept.Step(
        number=number,
        action=action.name,
        title=title_of(action, given),
        target=target_of(action, given),
        area=action.area,
        arguments=given,
        ends=action.ends or (action.runs == "file" and given["content"] is None),
        sign_with=words,
        secrets=gives,
        changes=changes,
        foretold=foretold,
        filled=not refers,
        was=was,
    )


def usual_environment() -> str:
    try:
        return get_default_environment()
    except (OSError, ValueError, StopIteration, PhloConfigError) as exc:
        raise UnprocessableInputError("Say which environment, as env.") from exc


async def _allowed(request: Request, action: Action, call: Any) -> None:
    try:
        await require_right(request, action, call)
    except HTTPException as exc:
        if exc.status_code != 403:
            raise
        raise ForbiddenError(f"You may not do this yourself: {action.title}.") from exc


async def _tried(request: Request, action: Action, given: Mapping[str, Any]) -> Any:
    """What the route says it would do. It refuses now what it would refuse later."""
    call = call_of(action, given, key=f"agent-try-{uuid4().hex}", dry_run=True)
    answer = await send(request, call)
    if not answer.ok:
        raise UnprocessableInputError(f"{action.title}: {answer.why_not}")
    return small(answer.body)


def _roughly(action: Action, given: Mapping[str, Any]) -> Any:
    """The request with something in place of what an earlier step will give."""
    from phlo_api.actions.catalogue import Call

    plain = {name: ("later" if _refers(value) else value) for name, value in given.items()}
    if unknown := sorted(given.keys() - action.takes):
        raise UnprocessableInputError(f"{action.name} takes no {', '.join(unknown)}.")
    query = [("env", str(plain["env"]))] if "env" in plain else []
    named = {key: str(value) for key, value in plain.items() if f"{{{key}" in action.path}
    path = action.path or "/api/v1/host-jobs"
    return Call(action.method, path, named, query, {}, plain)


def _refers(value: Any) -> list[str]:
    """The results of earlier steps that a value uses."""
    if isinstance(value, dict):
        if set(value) == {REF}:
            return [str(value[REF])]
        return [text for one in value.values() for text in _refers(one)]
    if isinstance(value, list):
        return [text for one in value for text in _refers(one)]
    return []


def title_of(action: Action, given: Mapping[str, Any]) -> str:
    """What the card and its button say, where the arguments decide what it is."""
    if action.name == "schedule_action":
        return "Turn a schedule on" if given.get("action") == "resume" else "Turn a schedule off"
    if action.name == "wap_approval":
        approves = given.get("decision") == "approved"
        return "Put held data live" if approves else "Reject held data"
    if action.name == "change_review":
        return "Approve a change" if given.get("approved") else "Ask for something different"
    if action.name == "csv_upload_archive":
        return "Put a CSV file away" if given.get("archived", True) else "Bring a CSV file back"
    if action.name == "problem_take" and given.get("to"):
        return "Hand a problem over"
    if action.name == "problem_watch" and not given.get("watching", True):
        return "Stop hearing about a problem"
    if action.runs == "file" and given.get("content") is None:
        return "Delete a file of the project"
    return action.title


def target_of(action: Action, given: Mapping[str, Any]) -> str | None:
    """What it is done to, in a few words."""
    in_path = [name for name in given if name != "env" and f"{{{name}" in action.path]
    names = [name for name in in_path if name != "action"] or [
        name for name in _WHAT_IT_IS_DONE_TO if name in given
    ][:1]
    said = [
        ", ".join(map(str, value)) if isinstance(value, list) else str(value)
        for name in names
        if (value := given[name]) and not isinstance(value, dict)
    ]
    whole = " · ".join(said)
    if action.name == "branch_merge":
        whole = f"{given.get('branch_name')} into {given.get('target')}"
    return (whole if len(whole) <= 200 else f"{whole[:199]}…") or None


# -- deciding ------------------------------------------------------------------------------


async def approve(
    request: Request, request_id: str, given: Given, *, run_all: bool, ahead: bool = False
) -> kept.Request:
    """Start a request that waits, or go on with one that stopped before a step.

    ``ahead`` says that they approved it before they could see it. Then what takes a person
    each time is refused, and goes on waiting.
    """
    who = require_person(request)
    now = await _open(request, request_id)
    if now.state not in {"pending", "paused"}:
        raise _over(now)
    coming = now.next_step
    if coming is None:
        raise _over(now)
    if not ahead:
        _has_all(request, coming, given)
    elif given.words or given.secrets:
        raise UnprocessableInputError("What was approved ahead takes no signature or password.")
    if ahead:
        for step in now.steps:
            if step.state == "waiting":
                _can_be_ahead(request, the_action(request.app, step.action), step)
    await _may_do_the_rest(request, now)

    def start(one: kept.Request) -> None:
        one.state, one.interrupted = "running", False
        one.decided_by, one.decided_name = who.subject, who.name
        one.decided_at = datetime.now(UTC)
        one.run_all = one.run_all or run_all
        one.ahead = ahead

    _write_down(request, "approved_ahead" if ahead else "approved", now)
    started = await asyncio.to_thread(store().change, request_id, start, only={now.state})
    if started is None:
        raise ConflictError("Someone decided about this just now, in another window.")
    _start(request, request_id, given)
    return started


async def _may_do_the_rest(request: Request, now: kept.Request) -> None:
    for step in now.steps:
        if step.state == "waiting":
            action = the_action(request.app, step.action)
            call = (
                _roughly(action, step.arguments)
                if _refers(step.arguments)
                else call_of(action, step.arguments, key="agent")
            )
            await _allowed(request, action, call)


async def go_on(request: Request, request_id: str) -> kept.Request:
    """Do the steps that are left, once the API is back from the restart that cut them off.

    Whoever approved them does not have to do so again, and nobody else can say it for them.
    """
    who = require_person(request)
    now = await _open(request, request_id)
    if now.state != "paused" or not now.interrupted:
        raise _over(now)
    if who.subject != (now.asked_by if now.by_itself else now.decided_by):
        raise ForbiddenError("Only whoever approved this can have it go on.")
    await _may_do_the_rest(request, now)

    def start(one: kept.Request) -> None:
        one.state, one.interrupted = "running", False

    _write_down(request, "went_on", now)
    started = await asyncio.to_thread(store().change, request_id, start, only={"paused"})
    if started is None:
        raise ConflictError("It goes on already.")
    _start(request, request_id, Given())
    return started


def _can_be_ahead(request: Request, action: Action, step: kept.Step) -> None:
    if step.sign_with is not None:
        why = "it takes their signature"
    elif step.secrets:
        why = f"it takes something only they can give ({', '.join(one.label for one in step.secrets)})"
    elif action.reviews:
        why = "it is a review"
    elif takes_factor(action.name, step.arguments) and lacks_factor(request):
        why = "it takes a sign-in with a second factor from the last five minutes"
    else:
        return
    raise ForbiddenError(f"A person has to look at this first, because {why}: {action.title}.")


async def turn_down(request: Request, request_id: str, reason: str | None) -> kept.Request:
    """Reject a request that waits, or end one between two steps.

    What runs now goes on to its own end, because half a step helps nobody.
    """
    who = require_person(request)
    now = await _open(request, request_id)
    if now.state == "running":
        if now.next_step is None:
            raise ConflictError("Its last step runs already, so there is nothing left to stop.")

        def end_early(one: kept.Request) -> None:
            one.ends_early, one.reason = True, reason

        _write_down(request, "stopped", now)
        asked = await asyncio.to_thread(store().change, request_id, end_early, only={"running"})
        if asked is None:
            raise ConflictError("It ended just now.")
        return asked
    if now.state not in {"pending", "paused"}:
        raise _over(now)
    state = "rejected" if now.state == "pending" else "stopped"

    def refuse(one: kept.Request) -> None:
        one.decided_by, one.decided_name = who.subject, who.name
        one.decided_at = datetime.now(UTC)
        kept.end(one, state, reason)

    _write_down(request, state, now)
    ended = await asyncio.to_thread(store().change, request_id, refuse, only={now.state})
    if ended is None:
        raise ConflictError("Someone decided about this just now, in another window.")
    return ended


async def take_back(request: Request, request_id: str) -> kept.Request:
    """Undo a request, as a new one that the same click approves."""
    who = require_person(request)
    now = await _open(request, request_id)
    back = way_back(now)
    if now.state in kept.OPEN or back is None:
        raise ConflictError("phlo cannot undo this by itself.")
    steps = [
        await _step(request, number, the_action(request.app, name), arguments)
        for number, (name, arguments) in enumerate(back, 1)
    ]
    at = datetime.now(UTC)
    new = kept.Request(
        id=uuid4().hex,
        title=f"Undo: {now.title}",
        why=f"{who.name} took it back.",
        asked_by=who.subject,
        asked_name=who.name,
        through="observatory",
        asked_at=at,
        state="running",
        steps=steps,
        decided_by=who.subject,
        decided_name=who.name,
        decided_at=at,
        run_all=True,
        undoes=now.id,
    )

    def mark(one: kept.Request) -> None:
        if one.undone_by is not None:
            raise ConflictError("Someone undid this already.")
        one.undone_by = new.id

    await asyncio.to_thread(store().change, now.id, mark)
    _write_down(request, "undone", new)
    await asyncio.to_thread(store().add, new, None)
    _start(request, new.id, Given())
    return new


async def _open(request: Request, request_id: str) -> kept.Request:
    found = await seen(request, request_id)
    if found is None:
        raise NotFoundError("There is no such request.")
    return found


async def seen(request: Request, request_id: str) -> kept.Request | None:
    """A request, for whoever asked for it or could do such things."""
    found = await asyncio.to_thread(store().find, request_id)
    if found is None:
        return None
    if found.asked_by != someone(request).subject and not sees_all(request):
        return None
    return await asyncio.to_thread(settled, found)


def all_of(subject: str | None) -> list[kept.Request]:
    """The latest requests of one person, or of everyone, as they really are."""
    return [settled(one) for one in store().recent(asked_by=subject, limit=1000)]


def settled(request: kept.Request) -> kept.Request:
    """How it really is, when the API stopped but the lakehouse's computer went on.

    Some jobs start the API again themselves, such as the one that saves a key.
    """
    cut = next((step for step in request.steps if step.job and _was_left(step)), None)
    if cut is None or cut.job is None:
        return request
    root = project_root()
    job = host_store.find(root, cut.job)
    if job is None:
        return request
    if job.state not in host_store.OVER:
        helper = host_store.helper_state(root)
        if cut.state == "failed" and helper is not None and helper.is_there:
            return _still_going(request, cut.number)
        return request
    if cut.state == "running" and datetime.now(UTC) - (job.finished_at or job.asked_at) < _NOTICED:
        return request
    outcome = job_outcome(job)

    def correct(one: kept.Request) -> None:
        step = one.step(cut.number)
        if not _was_left(step):
            return
        _ended(step, outcome)
        one.finished_at = step.finished_at = job.finished_at
        if not outcome.done:
            kept.end(one, "failed", None)
            return
        _wait_again(one)
        coming = one.next_step
        if coming is None:
            one.state = "done"
        elif one.ends_early:
            kept.end(one, "stopped", None)
        else:
            one.state, one.finished_at = "paused", None
            one.interrupted = not _stops_before(one, coming)

    return store().change(request.id, correct) or request


def _was_left(step: kept.Step) -> bool:
    return step.state == "running" or (step.state == "failed" and step.said == kept.CUT_OFF)


def _wait_again(one: kept.Request) -> None:
    for step in one.steps:
        if step.state == "skipped":
            step.state = "waiting"


def _still_going(request: kept.Request, number: int) -> kept.Request:
    going = request.model_copy(deep=True)
    step = going.step(number)
    step.state, step.said, step.finished_at = "running", "On the lakehouse's computer", None
    going.state, going.finished_at = "running", None
    _wait_again(going)
    return going


def _over(request: kept.Request) -> ConflictError:
    said = {
        "running": "This is being done now.",
        "expired": "Nobody decided about this in a week, so it has to be asked again.",
    }
    return ConflictError(said.get(request.state, "This was decided already."))


def _has_all(request: Request, step: kept.Step, given: Given) -> None:
    if step.sign_with is not None and not (given.words or step.sign_with).strip():
        raise UnprocessableInputError("Say in a few words why you sign this.")
    action = the_action(request.app, step.action)
    if strangers := sorted(given.secrets.keys() - {one.name for one in step.secrets}):
        raise UnprocessableInputError(f"This step takes no {', '.join(strangers)}.")
    if step.filled and (missing := what_is_missing(step.secrets, given.secrets)):
        raise UnprocessableInputError(f"Fill this in first: {', '.join(missing)}.")
    if action.secrets and step.filled:
        # The same check as the job itself makes, with what was typed.
        from phlo.hostjobs.kinds import UnknownHostJob, checked

        assert action.kind is not None
        try:
            checked(action.kind, {**step.arguments, **as_arguments(step.secrets, given.secrets)})
        except UnknownHostJob as exc:
            raise UnprocessableInputError(str(exc)) from exc


def _write_down(request: Request, what: str, about: kept.Request) -> None:
    who = someone(request)
    audit_operation(
        operation=f"agent_requests.{what}",
        target=about.id,
        dry_run=False,
        auth={"subject": who.subject, "scopes": []},
        payload={
            "actions": [step.action for step in about.steps],
            "asked_by": about.asked_by,
            "through": about.through,
        },
        result={"outcome": what},
    )


# -- doing it ------------------------------------------------------------------------------


def _start(request: Request, request_id: str, given: Given) -> None:
    task = asyncio.create_task(_carry_out(request, request_id, given))
    _working.add(task)
    task.add_done_callback(_working.discard)


async def _carry_out(request: Request, request_id: str, given: Given) -> None:
    beat = asyncio.create_task(_keep_alive(request_id))
    try:
        await _steps(request, request_id, given)
    # reason: nobody awaits this, so whatever goes wrong has to end up on the card.
    except Exception:
        logger.exception("agent_request_failed", request_id=request_id)
        await _change(request_id, _broke)
    finally:
        beat.cancel()


def _broke(one: kept.Request) -> None:
    for step in one.steps:
        if step.state == "running":
            _ended(step, Outcome(False, "Something went wrong in phlo. The API's log says what."))
    kept.end(one, "failed", None)


async def _keep_alive(request_id: str) -> None:
    while True:
        await asyncio.sleep(_TOUCHED_EVERY)
        await asyncio.to_thread(store().touch, request_id)


async def _change(request_id: str, change: Any) -> kept.Request:
    changed = await asyncio.to_thread(store().change, request_id, change)
    if changed is None:
        raise RuntimeError(f"Request {request_id} is gone")
    return changed


async def _steps(request: Request, request_id: str, given: Given) -> None:
    now = await asyncio.to_thread(store().find, request_id)
    first = True
    while now is not None and (step := now.next_step) is not None:
        if not step.filled:
            now = await _fill(request, now, step)
            if now.state != "running":
                return
            # What was approved did not show this yet, so it may have to be asked about.
            step, first = now.step(step.number), False
        if not first and _stops_before(now, step):
            await _change(request_id, _pause)
            return

        def begin(one: kept.Request, number: int = step.number) -> None:
            if one.ends_early:
                kept.end(one, "stopped", None)
                return
            that = one.step(number)
            that.state, that.started_at = "running", datetime.now(UTC)

        now = await _change(request_id, begin)
        if now.state != "running":
            return
        outcome = await _one(request, now, step, given if first else Given())
        first = False

        def finish(one: kept.Request, number: int = step.number, went: Outcome = outcome) -> None:
            _ended(one.step(number), went)
            if not went.done:
                kept.end(one, "failed", None)
            elif one.next_step is None:
                kept.end(one, "done", None)
            elif one.ends_early:
                kept.end(one, "stopped", None)

        now = await _change(request_id, finish)
        if now.state != "running":
            return


async def _fill(request: Request, now: kept.Request, step: kept.Step) -> kept.Request:
    """Put the results of earlier steps in, and look at the step again with those."""
    try:
        given = _filled(step.arguments, now)
        action = the_action(request.app, step.action)
        sure = await _step(request, step.number, action, given, filled=True)
        if now.by_itself and (sure.sign_with is not None or sure.secrets):
            raise ForbiddenError("Only a person can do this step.")
    except PhloApiError as exc:
        why = exc.message
    else:
        return await _change(now.id, lambda one: one.steps.__setitem__(step.number - 1, sure))

    def fail(one: kept.Request) -> None:
        _ended(one.step(step.number), Outcome(False, why))
        kept.end(one, "failed", None)

    return await _change(now.id, fail)


def _pause(one: kept.Request) -> None:
    one.state = "paused"


def _stops_before(now: kept.Request, step: kept.Step) -> bool:
    if now.by_itself:
        return False
    return step.sign_with is not None or bool(step.secrets) or (step.ends and not now.run_all)


def _ended(step: kept.Step, outcome: Outcome) -> None:
    step.state = "done" if outcome.done else "failed"
    step.said, step.result = outcome.said, outcome.result
    step.finished_at = datetime.now(UTC)


async def _one(request: Request, now: kept.Request, step: kept.Step, given: Given) -> Outcome:
    action = the_action(request.app, step.action)

    async def tell(said: str, job: str | None) -> None:
        def say(one: kept.Request) -> None:
            that = one.step(step.number)
            that.said, that.job = said, job or that.job

        await _change(now.id, say)

    try:
        arguments = step.arguments
        if step.sign_with is not None:
            words = given.words or step.sign_with
            arguments = await signed(request, action, arguments, words)
    except PhloApiError as exc:
        return Outcome(False, exc.message)
    secrets = as_arguments(step.secrets, given.secrets)
    outcome = await do(request, action, {**arguments, **secrets}, was=step.was, tell=tell)
    if action.gives_secret and outcome.done:
        _show_once(now, step, outcome.result)
        return Outcome(True, f"Only {now.decided_name} can read the answer, for ten minutes.")
    return outcome


def _filled(value: Any, now: kept.Request) -> Any:
    """The arguments with the results of earlier steps in them."""
    if isinstance(value, dict):
        if set(value) == {REF}:
            return _result_at(str(value[REF]), now)
        return {name: _filled(one, now) for name, one in value.items()}
    if isinstance(value, list):
        return [_filled(one, now) for one in value]
    return value


def _result_at(text: str, now: kept.Request) -> Any:
    number, *path = text.split(".")
    found = now.step(int(number)).result
    for part in path:
        if isinstance(found, dict) and part in found:
            found = found[part]
        elif isinstance(found, list) and part.isdigit() and int(part) < len(found):
            found = found[int(part)]
        else:
            has = ", ".join(found) if isinstance(found, dict) else json.dumps(found)[:200]
            raise UnprocessableInputError(f"Step {number} gave no {'.'.join(path)}. It has {has}.")
    return found


def _show_once(now: kept.Request, step: kept.Step, result: Any) -> None:
    for old, (until, _, _) in list(_once.items()):
        if until < time.monotonic():
            del _once[old]
    if now.decided_by is not None:
        until = time.monotonic() + _ONCE_SECONDS
        _once[now.id, step.number] = (until, now.decided_by, result)


def shown_once(request: Request, about: kept.Request) -> dict[int, Any]:
    """The answers that only the person who approved it can read, by step."""
    subject = someone(request).subject
    return {
        number: result
        for (request_id, number), (until, theirs, result) in _once.items()
        if request_id == about.id and theirs == subject and until > time.monotonic()
    }
