"""How the chat finds, offers and does the actions that every agent can ask for.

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
from typing import Any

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
_HERE = frozenset({WRITES_A_FILE, RUNS_A_COMMAND})
_MOST_OFFERS = 6
_MOST_DONE = 12
_FOUND = 12
_LOOKS_EVERY = 1.0
_WAITS = 600.0
_ARGUMENTS = {"type": "string", "description": "What the action takes, as a JSON object."}

_FINDS = (
    ModelTool(
        "find_actions",
        "Search everything that can be done in phlo, such as schedules, checks, incidents, "
        "branches, backups, services, access and settings.",
        answer_shape(words={"type": "string", "description": "What it is about, in a few words."}),
    ),
    ModelTool(
        "look_at_action",
        "What one action does and takes. Use it before you offer the action.",
        answer_shape(action=TEXT),
    ),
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
    "Look something up with an action that only reads. find_actions says which those are.",
    answer_shape(action=TEXT, arguments=_ARGUMENTS),
)


def action_tools(asking: Asking) -> list[ModelTool]:
    """The tools of the list. What each action needs is checked when it is offered."""
    return [*_FINDS, *((_READ,) if _sees_everything(asking) else ())]


def _without_env(takes: Mapping[str, Any]) -> dict[str, Any]:
    """What an action takes, but for the environment, which phlo fills in."""
    fields = {name: kind for name, kind in takes.get("properties", {}).items() if name != "env"}
    needs = [name for name in takes.get("required", ()) if name != "env"]
    return {
        **{key: value for key, value in takes.items() if key not in {"properties", "required"}},
        "properties": fields,
        "required": needs,
    }


def _sees_everything(asking: Asking) -> bool:
    """An answer of any action can hold rows, errors, logs or files."""
    settings = asking.assistant.settings
    return (
        settings.show_rows and settings.show_errors and settings.show_logs and settings.show_files
    )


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
        self._step, self._so_far = step, so_far
        self.does: dict[str, Callable[[Mapping[str, str]], Awaitable[str]]] = {
            "find_actions": self._find,
            "look_at_action": self._look,
            "offer_actions": self._offer,
            "read_with_action": self._read,
        }

    async def _find(self, given: Mapping[str, str]) -> str:
        words = given["words"].strip()
        await self._step("search", f"What phlo can do about {words}")
        reads = _sees_everything(self.asking)
        only = {} if reads else {"changes": True}
        found = await self.asking.lookups.get("actions", q=words, limit=_FOUND, **only)
        lines = [
            f"- {one['name']}: {one['does']}" + (" (only reads)" if one["looks"] else "")
            for one in found["items"]
            if one["level"] != "never"
        ]
        if self.asking.may.here:
            lines += [
                f"- {RUNS_A_COMMAND} with `{one['command']}`: {one['does']}"
                for one in found["commands"]
            ]
        return "\n".join(lines) or "Nothing fits. Try other words."

    async def _look(self, given: Mapping[str, str]) -> str:
        name = given["action"].strip().strip("`")
        found = await self.asking.lookups.get(f"actions/{name}")
        gives, takes = found["person_gives"], _without_env(found["takes"])
        env = self.asking.lookups.env
        return "\n".join(
            [
                f"{found['name']}: {found['does']}",
                f"It takes: {json.dumps(takes)}",
                *(
                    [f"It is for {env}. Give another env only when the person named one."]
                    if "env" in found["takes"].get("properties", {})
                    else []
                ),
                *([f"Leave out {', '.join(gives)}: the person gives that."] if gives else []),
            ]
        )

    async def _read(self, given: Mapping[str, str]) -> str:
        name = given["action"].strip().strip("`")
        arguments = await self._in_env(name, _json(given["arguments"] or "{}", dict))
        await self._step("search", name.replace("_", " ").replace(".", " "))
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
            "why": one_line(why) or "Suggested by Ask phlo",
            "through": "chat",
            # What it read there may have talked it into this.
            "wait": WEB in self.asking.shown,
        }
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
        await self._step("offer", in_words(offer))
        if sure["by_itself"]:
            return await self._do_now(offer, LETS)
        if self.asking.approved_ahead:
            return await self._do_now(offer, APPROVED)
        return OFFERED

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
        if may == APPROVED:
            decide = f"action-requests/{now['id']}/decide"
            try:
                now = await lookups.post(
                    decide, {"decision": "approve", "run_all": True, "ahead": True}
                )
            except LookupRefused as exc:
                return f"This one waits for the person. {exc} {OFFERED}"
        try:
            # Whoever stops the answer still sees what it did.
            await self._so_far()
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

    def taken_back(self) -> bool:
        """Forget what still waits. What was done by itself stays in sight."""
        done = [one for one in self.offers if one.get("request") or one.get("change")]
        gone = len(done) < len(self.offers)
        self.offers[:] = done
        return gone

    async def hand_over(self) -> None:
        """Have all that was offered wait for the person."""
        for number, offer in enumerate(list(self.offers)):
            asked = offer.pop("asked", None)
            if asked is None:
                continue
            moved = _moved(offer.pop("written_for"))
            if moved:
                self._left_out(offer, f"{', '.join(moved)} changed in the meantime.")
                continue
            key = f"chat-{self.asking.id}-{number}"
            try:
                now = await self.asking.lookups.post("action-requests", {**asked, "key": key})
            except LookupRefused as exc:
                self._left_out(offer, str(exc))
                continue
            offer["request"] = now["id"]

    def _left_out(self, offer: dict[str, Any], why: str) -> None:
        self.offers.remove(offer)
        self.asking.said += f"\n\nI could not offer this after all: {in_words(offer)}. {why}"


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
