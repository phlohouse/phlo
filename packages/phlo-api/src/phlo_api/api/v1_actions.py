"""What agents can do here, what they asked for, and a person's yes or no.

An agent searches the list, does what only reads, and asks for the rest. A person decides in
Observatory. The same routes serve MCP, the chat and any program with the API's address.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from collections.abc import Mapping
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Request
from phlo.config_schema import AgentLevel
from phlo.logging import get_logger
from pydantic import AwareDatetime, Field, StringConstraints

from phlo_api.actions import kept, requests
from phlo_api.actions.back import way_back
from phlo_api.actions.catalogue import Action, catalogue, found_by, the_action
from phlo_api.actions.doing import look
from phlo_api.actions.levels import level_of, may_be_auto, project_levels
from phlo_api.actions.signing import SIGNED_ACTIONS
from phlo_api.api.operation_controls import enforce_rate_limit, project_root, require_scope
from phlo_api.api.v1_host_jobs import HostJob, ask_host
from phlo_api.errors import ConflictError, NotFoundError, UnprocessableInputError
from phlo_api.v1_contract import WireModel

logger = get_logger(__name__)
router = APIRouter(tags=["v1 agents"])

_COMMANDS_WITHIN = 60.0
_commands: list[dict[str, Any]] = []
_commands_lock = asyncio.Lock()


class ActionView(WireModel):
    # Such as ``branch_merge`` or ``services.restart``.
    name: str
    title: str
    does: str
    area: str
    # It changes nothing, so it runs at once and nobody is asked.
    looks: bool
    level: AgentLevel
    # Whether the project can have it run without a person.
    may_be_auto: bool
    # It deletes, stops or replaces something.
    ends: bool
    # What the person gives when they approve: secrets by name, and maybe a signature.
    person_gives: list[str]


class ActionDetail(ActionView):
    # The arguments, as JSON Schema.
    takes: dict[str, Any]


class CommandView(WireModel):
    """A command of phlo, which ``command_run`` runs."""

    command: str
    does: str
    # Its arguments and options, as someone types them.
    takes: list[str]


class Actions(WireModel):
    items: list[ActionView]
    # Everything that fits, also what is not in ``items``.
    total: int
    areas: list[str]
    # Commands that fit, when someone searched and nothing else does it better.
    commands: list[CommandView]


class Looked(WireModel):
    """What an action that only reads found."""

    works: bool
    said: str | None
    result: Any


class Looking(WireModel):
    arguments: dict[str, Any] = Field(default_factory=dict)


class AskedStep(WireModel):
    action: str = Field(min_length=1, max_length=128)
    # ``{"$ref": "1.id"}`` stands for the ``id`` in the result of step 1.
    arguments: dict[str, Any] = Field(default_factory=dict)


class NewRequest(WireModel):
    steps: list[AskedStep] = Field(min_length=1, max_length=requests.MOST_STEPS)
    # What several steps do together. One step has a title of its own.
    title: str | None = Field(default=None, min_length=1, max_length=200)
    # What it is for, for the person who decides.
    why: str = Field(min_length=1, max_length=2000)
    through: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_-]{0,31}$")] = "api"
    # The same key gives the same request again.
    key: str | None = Field(default=None, min_length=1, max_length=200)
    # Only say what it would change and whether it would wait for a person. Nothing is kept.
    check: bool = False
    # Wait for a person, also where the project lets an agent do all of it.
    wait: bool = False


class StepInShort(WireModel):
    number: int
    title: str
    target: str | None
    area: str
    ends: bool
    state: kept.StepState


class RequestInShort(WireModel):
    id: str
    title: str
    why: str
    asked_name: str
    through: str
    asked_at: AwareDatetime
    state: kept.RequestState
    by_itself: bool
    ahead: bool
    decided_name: str | None
    decided_at: AwareDatetime | None
    finished_at: AwareDatetime | None
    reason: str | None
    # Why the step that failed did not work.
    said: str | None
    steps: list[StepInShort]


class Requests(WireModel):
    items: list[RequestInShort]
    # How many wait for a person, on this page or not.
    waiting: int


class RequestView(kept.Request):
    # What undoing it would do, in order. None when phlo has no way back.
    way_back: list[str] | None
    # Answers that only the person who approved it can read, and only now, by step.
    shown_once: dict[str, Any]


class Decision(WireModel):
    # ``approve`` also goes on with one that stopped before a step.
    decision: Literal["approve", "reject"]
    # Why not, for whoever asked.
    reason: str | None = Field(default=None, max_length=2000)
    # The words of the signature of the step that comes next, instead of the agent's.
    words: str | None = Field(default=None, min_length=1, max_length=4000)
    # The secrets of that step. They are passed on, and kept nowhere here.
    secrets: dict[str, str] = Field(default_factory=dict)
    # Do not stop before a later step only because it ends something.
    run_all: bool = False
    # You approved it before you could see it. What takes a person each time is refused then.
    ahead: bool = False


class NewLevels(WireModel):
    levels: dict[str, AgentLevel] = Field(min_length=1, max_length=500)


# -- the list ------------------------------------------------------------------------------


def _view(action: Action, levels: Mapping[str, AgentLevel]) -> dict[str, Any]:
    gives = [*action.secrets, *(["signature"] if action.name in SIGNED_ACTIONS else [])]
    return {
        "name": action.name,
        "title": action.title,
        "does": action.does,
        "area": action.area,
        "looks": action.looks,
        "level": "auto" if action.looks else level_of(action, dict(levels)),
        "may_be_auto": may_be_auto(action),
        "ends": action.ends,
        "person_gives": gives,
    }


@router.get("/actions", response_model=Actions)
async def v1_actions(
    request: Request,
    q: str = Query(default="", max_length=200),
    area: str | None = Query(default=None, max_length=64),
    changes: bool | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=500),
) -> dict[str, Any]:
    """Search everything that can be done in Observatory and with the phlo command."""
    levels = await asyncio.to_thread(project_levels, project_root())
    known = catalogue(request.app)
    fitting = [
        action
        for action in found_by(known.values(), q)
        if (area is None or action.area == area) and (changes is None or action.looks != changes)
    ]
    commands = await _commands_for(q) if q.strip() and changes is not False else []
    return {
        "items": [_view(action, levels) for action in fitting[:limit]],
        "total": len(fitting),
        "areas": sorted({action.area for action in known.values()}),
        "commands": commands,
    }


@router.get("/actions/{name}", response_model=ActionDetail)
async def v1_action(request: Request, name: str) -> dict[str, Any]:
    """Say what one action takes."""
    levels = await asyncio.to_thread(project_levels, project_root())
    action = the_action(request.app, name)
    return {**_view(action, levels), "takes": action.schema}


async def _commands_for(words: str) -> list[dict[str, Any]]:
    """The commands of phlo that fit, the best first."""
    wanted = {word for word in words.casefold().split() if len(word) > 1}
    scored = []
    for one in await _all_commands():
        path = set(one["command"].casefold().split()[1:])
        told = one["does"].casefold()
        score = sum(3 if word in path else word in told for word in wanted)
        if score:
            scored.append((score, one))
    return [one for _, one in sorted(scored, key=lambda pair: -pair[0])[:8]]


async def _all_commands() -> list[dict[str, Any]]:
    """Every command, asked of phlo itself once, because packages add their own."""
    async with _commands_lock:
        if not _commands:
            _commands.extend(await asyncio.to_thread(_read_commands))
    return _commands


def _read_commands() -> list[dict[str, Any]]:
    try:
        # In a process of its own: every package's commands would stay in this one's memory.
        done = subprocess.run(
            [sys.executable, "-m", "phlo", "commands", "--json"],
            cwd=project_root(),
            capture_output=True,
            text=True,
            timeout=_COMMANDS_WITHIN,
            check=True,
        )
        listed = json.loads(done.stdout)["data"]["commands"]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError) as exc:
        logger.warning("phlo_commands_not_listed", error=str(exc))
        return []
    return [
        {
            "command": one["command"],
            "does": one["description"],
            "takes": [
                (item["options"][-1] if item["options"] else str(item["name"]).upper())
                for item in one["parameters"]
            ],
        }
        for one in listed
        if one["kind"] == "command"
    ]


@router.post("/actions/{name}/look", response_model=Looked)
async def v1_action_look(request: Request, name: str, body: Looking) -> dict[str, Any]:
    """Do an action that only reads, with your own rights."""
    action = the_action(request.app, name)
    if not action.looks:
        raise ConflictError(
            f"{name} changes something, so ask for it: POST /api/v1/action-requests."
        )
    enforce_rate_limit(requests.someone(request).subject, "agent_requests.look")
    given = dict(body.arguments)
    if "env" in action.takes and "env" not in given:
        given["env"] = requests.usual_environment()
    outcome = await look(request, action, given)
    return {"works": outcome.done, "said": outcome.said, "result": outcome.result}


@router.put("/agents/levels", response_model=HostJob, status_code=202)
async def v1_agent_levels_put(request: Request, body: NewLevels) -> dict[str, Any]:
    """Say which actions an agent may do at once, has to ask for, or never does."""
    auth = require_scope(request, "admin")
    known = catalogue(request.app)
    for name, level in body.levels.items():
        action = known.get(name)
        if action is None or action.looks:
            raise UnprocessableInputError(f"There is no action called {name} to decide about.")
        if level == "auto" and not may_be_auto(action):
            raise UnprocessableInputError(f"{action.title}: a person always approves this.")
    levels = [f"{name}={level}" for name, level in sorted(body.levels.items())]
    return await ask_host(auth, "agents.set", {"levels": levels})


# -- requests ------------------------------------------------------------------------------


def _whole(request: Request, one: kept.Request) -> dict[str, Any]:
    back = None if one.state in kept.OPEN else way_back(one)
    known = catalogue(request.app)
    return {
        **one.model_dump(),
        "way_back": [requests.title_of(known[name], given) for name, given in back]
        if back
        else None,
        "shown_once": {
            str(number): result for number, result in requests.shown_once(request, one).items()
        },
    }


def _short(one: kept.Request) -> dict[str, Any]:
    failed = next((step.said for step in one.steps if step.state == "failed"), None)
    steps = [step.model_dump(include=set(StepInShort.model_fields)) for step in one.steps]
    kept_as_is = set(RequestInShort.model_fields) - {"steps", "said"}
    return {**one.model_dump(include=kept_as_is), "steps": steps, "said": failed}


@router.get("/action-requests", response_model=Requests)
async def v1_action_requests(
    request: Request,
    state: list[kept.RequestState] = Query(default=[]),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    """List what agents asked for, newest first: yours, or everyone's where you could do it."""
    whose = None if requests.sees_all(request) else requests.someone(request).subject
    mine = await asyncio.to_thread(requests.all_of, whose)
    found = [one for one in mine if not state or one.state in state]
    return {
        "items": [_short(one) for one in found[:limit]],
        "waiting": sum(one.state in {"pending", "paused"} for one in mine),
    }


@router.post("/action-requests", response_model=RequestView, status_code=202)
async def v1_action_request_create(request: Request, body: NewRequest) -> dict[str, Any]:
    """Ask for one action, or for several in order. A person approves it first, unless the
    project lets all of it run."""
    asked = [requests.Asked(step.action, step.arguments) for step in body.steps]
    if len(asked) > 1 and body.title is None:
        raise UnprocessableInputError("Say in a title what the steps do together.")
    new = await requests.ask(
        request,
        asked,
        title=body.title,
        why=body.why,
        through=body.through,
        key=body.key,
        check=body.check,
        wait=body.wait,
    )
    return _whole(request, new)


@router.get("/action-requests/{request_id}", response_model=RequestView)
async def v1_action_request(request: Request, request_id: str) -> dict[str, Any]:
    """Read one request: what it changes, what was decided, and how far it is."""
    found = await requests.seen(request, request_id)
    if found is None:
        raise NotFoundError("There is no such request.")
    return _whole(request, found)


@router.post("/action-requests/{request_id}/decide", response_model=RequestView, status_code=202)
async def v1_action_request_decide(
    request: Request, request_id: str, body: Decision
) -> dict[str, Any]:
    """Approve a request, which does it as you, or reject it."""
    if body.decision == "reject":
        return _whole(request, await requests.turn_down(request, request_id, body.reason))
    given = requests.Given(words=body.words, secrets=body.secrets)
    started = await requests.approve(
        request, request_id, given, run_all=body.run_all, ahead=body.ahead
    )
    return _whole(request, started)


@router.post("/action-requests/{request_id}/undo", response_model=RequestView, status_code=202)
async def v1_action_request_undo(request: Request, request_id: str) -> dict[str, Any]:
    """Take back what a request did, where phlo has a way."""
    return _whole(request, await requests.take_back(request, request_id))


__all__ = ["router"]
