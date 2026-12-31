"""How the chat offers and does the actions that every agent can ask for.

It goes through the same list and the same requests as a program with the API's address
(:mod:`phlo_api.actions`). An offer is checked at once, so that the model hears why it
cannot be. It becomes a request that waits for the person when the answer is there, and
one that the project lets run by itself is done while the model waits.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable, Mapping
from contextlib import suppress
from functools import partial
from typing import Any
from uuid import uuid4

from phlo import project_files
from phlo.capabilities.model_providers import ModelTool

from phlo_api.actions import kept
from phlo_api.api.operation_controls import project_root
from phlo_api.assistant.asking import (
    ERROR_TEXT,
    FILE_DATA,
    OUTPUT,
    ROWS,
    TEXT,
    WEB,
    Asking,
    Stopped,
    answer_shape,
)
from phlo_api.assistant.lookups import LookupRefused
from phlo_api.assistant.outcomes import how_it_went, in_words
from phlo_api.assistant.phlo_itself import LOOK_AT_PHLO, look_at_phlo, sees_everything

WRITES_A_FILE = "project_file_write"
RUNS_A_COMMAND = "command_run"
LOADS = "runs.many"
WHY = {
    "type": "string",
    "description": "One short sentence for the person: what this does for them.",
}
LETS = "This project lets you do this without asking"
APPROVED = "The person approved all actions of this chat"
OFFERED = (
    "The page now shows this to the person with a button. Nothing has happened, and it only "
    "happens when they press it. You then hear how it went and can go on."
)
_DID_ALREADY = (
    "This was done just before phlo started again, so it was not done a second time. Go on with "
    "what comes after it. This is how it went:"
)
_UNSURE = (
    "phlo stopped while it did this, and cannot tell whether it was done. Look whether it was, and "
    "tell the person what you found."
)
_HERE = frozenset({WRITES_A_FILE, RUNS_A_COMMAND})
_MOST_OFFERS = 6
_MOST_DONE = 12
_LOOKS_EVERY = 1.0
_WAITS = 600.0
_ARGUMENTS = {"type": "string", "description": "What the action takes, as a JSON object."}

_TOOLS = (
    LOOK_AT_PHLO,
    ModelTool(
        "offer_actions",
        "Offer one action, or several that are done in order with one press of a button. For all "
        "that the other offers do not do, and for a plan whose steps belong together. "
        f"In a plan, {WRITES_A_FILE} changes a file, {LOADS} loads tables and {RUNS_A_COMMAND} "
        "runs a command.",
        answer_shape(
            title={"type": "string", "description": "What it does as a whole, in a few words."},
            steps={
                "type": "string",
                "description": 'A JSON list of {"action": name, "arguments": {}}. An argument can '
                'be {"$ref": "1.id"}, the field id of what step 1 answers.',
            },
            why=WHY,
        ),
    ),
)
_READ = ModelTool(
    "read_with_action",
    "Look something up with an action that only reads. Your list of phlo says which those are.",
    answer_shape(action=TEXT, arguments=_ARGUMENTS),
)


def action_tools(asking: Asking) -> list[ModelTool]:
    """The tools of the list. What each action needs is checked when it is offered."""
    return [*_TOOLS, *((_READ,) if sees_everything(asking) else ())]


class Acting:
    """The offers of one answer."""

    def __init__(
        self,
        asking: Asking,
        step: Callable[[str, str], Awaitable[None]],
        so_far: Callable[[], Awaitable[None]],
    ) -> None:
        self.asking = asking
        self.offers: list[dict[str, Any]] = []
        # What the answer that a restart cut off had done, until this one does something else.
        self.just_did: list[kept.Request] = []
        self.step, self._so_far = step, so_far
        self.does: dict[str, Callable[[Mapping[str, str]], Awaitable[str]]] = {
            "look_at_phlo": partial(look_at_phlo, asking),
            "offer_actions": self._offer,
            "read_with_action": self._read,
        }

    async def _read(self, given: Mapping[str, str]) -> str:
        name = given["action"].strip().strip("`")
        arguments = await self._in_env(name, _json(given["arguments"] or "{}", dict))
        listed = await self.asking.lookups.get(f"actions/{name}")
        await self.step("search", f"In this project: {listed['title']}")
        found = await self.asking.lookups.post(f"actions/{name}/look", {"arguments": arguments})
        self.asking.show(ROWS, ERROR_TEXT, OUTPUT, FILE_DATA)
        if not found["works"]:
            return found["said"] or "It did not work."
        return json.dumps(found["result"], default=str)

    async def _in_env(self, action: str, arguments: Any) -> dict[str, Any]:
        """The arguments for the environment that the chat is about, where they name none."""
        if not isinstance(arguments, dict):
            raise LookupRefused(f"The arguments of {action} are a JSON object.")
        takes = (await self.asking.lookups.get(f"actions/{action}"))["takes"]
        if "env" in takes.get("properties", {}):
            return {"env": self.asking.lookups.env, **arguments}
        return arguments

    async def _offer(self, given: Mapping[str, str]) -> str:
        steps = _json(given["steps"], list)
        for step in steps:
            if not isinstance(step, dict) or not isinstance(step.get("action"), str):
                raise LookupRefused('Each step is {"action": its name, "arguments": {}}.')
            if step["action"] in _HERE and not self.asking.may.here:
                raise LookupRefused(self.asking.may.why_not_here)
            if step["action"] == WRITES_A_FILE and not self.asking.assistant.settings.show_files:
                raise LookupRefused("You do not see the project's files, so do not change them.")
        plain = [
            {
                "action": one["action"],
                "arguments": await self._in_env(one["action"], one.get("arguments") or {}),
            }
            for one in steps
        ]
        return await self.offer(plain, given["why"], title=given["title"])

    async def offer(
        self,
        steps: list[dict[str, Any]],
        why: str,
        *,
        title: str = "",
        written_for: Mapping[str, str | None] | None = None,
        instead_of: dict[str, Any] | None = None,
    ) -> str:
        """Offer ``steps``, or do them now where the project lets an agent do so.

        ``written_for`` is what the files said that the steps were written for, where the caller
        read them earlier than now.
        """
        asked = {
            "steps": steps,
            "title": (one_line(title) or None) if len(steps) == 1 else one_line(title) or "A plan",
            "why": one_line(why) or "Suggested by Flo",
            "through": "chat",
            # What it read there may have talked it into this.
            "wait": self.asking.waits or WEB in self.asking.shown,
            # Sent again after a restart, it is still the same request.
            "key": f"chat-{uuid4().hex}",
        }
        did = next((one for one in self.just_did if _does(one, steps)), None)
        if did is not None and did.state == "done":
            return f"{_DID_ALREADY}\n{how_it_went(did, self.asking.assistant.settings)[0]}"
        # It may have been done, so a person looks at it first.
        unsure = did is not None and any(step.said == kept.CUT_OFF for step in did.steps)
        asked["wait"] = asked["wait"] or unsure
        if instead_of is None:
            same = next(
                (one for one in self.offers if one.get("asked", {}).get("steps") == steps), None
            )
            if same is not None:
                return OFFERED
            self.room()
        sure = await self.asking.lookups.post("action-requests", {**asked, "check": True})
        # An offer that is written again stays about the file that its first writing was for.
        read = {**(written_for or {}), **(instead_of or {}).get("written_for", {})}
        offer = {
            "kind": "request",
            "title": sure["title"],
            "why": asked["why"],
            "steps": [{key: step[key] for key in ("title", "target")} for step in sure["steps"]],
            "request": None,
            "asked": asked,
            "written_for": {path: read.get(path, now) for path, now in _files_now(steps).items()},
        }
        if instead_of is None:
            self.offers.append(offer)
        else:
            instead_of.clear()
            instead_of.update(offer)
            offer = instead_of
        await self.step("offer", in_words(offer))
        if sure["by_itself"]:
            return await self._do_now(offer, LETS)
        if self.asking.approved_ahead and not unsure:
            return await self._do_now(offer, APPROVED)
        return f"{_UNSURE} {OFFERED}" if unsure else OFFERED

    def room(self) -> None:
        if self.asking.approved_ahead:
            if len(self.offers) >= _MOST_DONE:
                raise LookupRefused(
                    "That is enough for one answer. Say what was done and what is left, so that "
                    "the person can have you go on."
                )
        elif len(self.offers) >= _MOST_OFFERS:
            raise LookupRefused("There are enough offers. Let the person do these first.")

    async def _do_now(self, offer: dict[str, Any], may: str) -> str:
        """Nobody has to look at this first, so the model hears at once how it went."""
        lookups = self.asking.lookups
        if moved := _moved(offer.pop("written_for")):
            self.offers.remove(offer)
            raise LookupRefused(f"{', '.join(moved)} changed in the meantime. Read it again.")
        now = await lookups.post("action-requests", offer.pop("asked"))
        offer["request"] = now["id"]
        # A restart that it causes must find it written down.
        await self._so_far()
        self.just_did.clear()
        if may == APPROVED:
            decide = f"action-requests/{now['id']}/decide"
            try:
                now = await lookups.post(
                    decide, {"decision": "approve", "run_all": True, "ahead": True}
                )
            except LookupRefused as exc:
                return f"This one waits for the person. {exc} {OFFERED}"
        return await self._followed(offer, now, may)

    async def _followed(self, offer: dict[str, Any], now: dict[str, Any], may: str) -> str:
        """Wait for a request that runs, and say how it went."""
        lookups = self.asking.lookups
        try:
            waited = 0.0
            while now["state"] == "running" and waited < _WAITS:
                await asyncio.sleep(_LOOKS_EVERY)
                waited += _LOOKS_EVERY
                await self.asking.doing(in_words(offer))
                now = await lookups.get(f"action-requests/{offer['request']}")
        except Stopped:
            with suppress(LookupRefused):
                await lookups.post(
                    f"action-requests/{offer['request']}/decide",
                    {"decision": "reject", "reason": "The chat was stopped."},
                )
            raise
        if now["state"] == "running":
            return f"{may}. It still runs."
        if now["state"] == "paused":
            return (
                f"{may}, but it stopped before a step that only the person can approve. The page "
                "shows them that step, and you hear how it went."
            )
        said, seen = how_it_went(_as_kept(now), self.asking.assistant.settings)
        self.asking.show(*seen)
        if now["state"] == "done":
            return f"{may}, so it was done.\n{said}"
        return f"{may}, but not all of it worked.\n{said}"

    async def after_restart(self, offer: dict[str, Any]) -> str:
        """How something went that the answer before a restart did, once it is over."""
        found = f"action-requests/{offer['request']}"
        now = await self.asking.lookups.get(found)
        if now["state"] == "pending":
            return "It waits for the person, and you hear how it went."
        if now["interrupted"]:
            try:
                now = await self.asking.lookups.post(f"{found}/decide", {"decision": "go_on"})
            except LookupRefused:
                # A page that is open on the request may have been first.
                now = await self.asking.lookups.get(found)
                if now["interrupted"]:
                    raise
        went = await self._followed(offer, now, "phlo did it")
        self.just_did.append(_as_kept(await self.asking.lookups.get(found)))
        return went

    async def carry_over(self, offer: dict[str, Any]) -> str | None:
        """Take in an offer that a restart came before, and do it where nobody has to look."""
        self.offers.append(offer)
        if self.asking.approved_ahead and "asked" in offer:
            return await self._do_now(offer, APPROVED)
        return None

    def taken_back(self) -> bool:
        """Forget what still waits. What was done by itself stays in sight."""
        done = [one for one in self.offers if one.get("request") or one.get("change")]
        gone = len(done) < len(self.offers)
        self.offers[:] = done
        return gone

    async def hand_over(self) -> None:
        """Have all that was offered wait for the person."""
        for offer in list(self.offers):
            asked = offer.pop("asked", None)
            if asked is None:
                continue
            moved = _moved(offer.pop("written_for"))
            if moved:
                self._left_out(offer, f"{', '.join(moved)} changed in the meantime.")
                continue
            try:
                now = await self.asking.lookups.post("action-requests", asked)
            except LookupRefused as exc:
                self._left_out(offer, str(exc))
                continue
            offer["request"] = now["id"]

    def _left_out(self, offer: dict[str, Any], why: str) -> None:
        self.offers.remove(offer)
        self.asking.said += f"\n\nI could not offer this after all: {in_words(offer)}. {why}"


def _does(request: kept.Request, steps: list[dict[str, Any]]) -> bool:
    """Whether a request is for exactly these steps."""

    def plain(action: str, arguments: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
        return action, {name: value for name, value in arguments.items() if name != "env"}

    return [plain(one.action, one.arguments) for one in request.steps] == [
        plain(one["action"], one["arguments"]) for one in steps
    ]


def _files_now(steps: list[dict[str, Any]]) -> dict[str, str | None]:
    """What the files that ``steps`` write say now."""
    root = project_root()
    paths = [one["arguments"]["path"] for one in steps if one["action"] == WRITES_A_FILE]
    return {path: project_files.read_if_there(root, path) for path in paths}


def _moved(written_for: Mapping[str, str | None]) -> list[str]:
    """The files that do not say any more what they said in ``written_for``."""

    def same(path: str, before: str | None) -> bool:
        try:
            return project_files.read_if_there(project_root(), path) == before
        except project_files.ProjectFileRefused:
            return False

    return [path for path, before in written_for.items() if not same(path, before)]


def one_line(text: str) -> str:
    return " ".join(text.split())[:300]


def _as_kept(view: Mapping[str, Any]) -> kept.Request:
    """The request behind what the API answers about it."""
    known = {name: view[name] for name in kept.Request.model_fields}
    return kept.Request.model_validate_json(json.dumps(known))


def _json(text: str, kind: type) -> Any:
    try:
        found = json.loads(text)
    except ValueError as exc:
        raise LookupRefused(f"That is not JSON: {exc}.") from exc
    if not isinstance(found, kind) or (kind is list and not found):
        raise LookupRefused(f"That has to be a JSON {'object' if kind is dict else 'list'}.")
    return found


__all__ = [
    "APPROVED",
    "LOADS",
    "OFFERED",
    "RUNS_A_COMMAND",
    "WHY",
    "WRITES_A_FILE",
    "Acting",
    "action_tools",
    "one_line",
]
