"""What became of the things that the chat offered, in words for the model and the person."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from typing import Any

from phlo.config_schema import AssistantConfig
from phlo.hostjobs import store

from phlo_api.actions import kept, requests
from phlo_api.api.operation_controls import project_root
from phlo_api.assistant.asking import ERROR_TEXT, OUTPUT

_LINES = 60
_LONGEST = 6000
KINDS = frozenset({"request", "models", "descriptions", "web"})
_STATES = {
    "done": "done",
    "failed": "did not work",
    "rejected": "they said no",
    "stopped": "stopped before the end",
    "expired": "nobody pressed it for a week",
}


def in_words(offer: Mapping[str, Any]) -> str:
    """What an offer does, such as "Run a command: python shop.py open"."""
    match offer["kind"]:
        case "request":
            steps = offer["steps"]
            about = steps[0]["target"] if len(steps) == 1 else None
            return f"{offer['title']}: {about}" if about else offer["title"]
        case "descriptions":
            tables = offer["tables"]
            return f"Describe {tables[0]['table'] if len(tables) == 1 else f'{len(tables)} tables'}"
        case "web":
            return f"Look up on the web: {offer['question']}"
        case _:
            return f"Change {', '.join(file['path'] for file in offer['files'])}"


def offered(offer: Mapping[str, Any]) -> str:
    """One line for the model about an offer of an earlier answer."""
    if offer["kind"] == "request":
        now = _request(offer)
        if now is None or now.state in {"pending", "expired"}:
            became = "They did not press it."
        elif now.state == "rejected":
            became = "They said no." + (f" Why: {now.reason}" if now.reason else "")
        else:
            became = f"They pressed it. It is {now.state}."
    elif offer.get("dismissed"):
        became = "They said no."
    elif offer["kind"] == "web":
        became = "They pressed it." if offer["done"] else "They did not press it."
    else:
        became = "They pressed it." if offer["job"] or offer["change"] else "They did not press it."
    return f"(You offered: {in_words(offer)}. {became})"


def _request(offer: Mapping[str, Any]) -> kept.Request | None:
    if offer["request"] is None:
        return None
    found = requests.store().find(offer["request"])
    return requests.settled(found) if found is not None else None


async def outcome_of(
    offer: Mapping[str, Any], settings: AssistantConfig
) -> tuple[str, str, list[str]] | None:
    """How it went: a line for the chat, what the model hears, and what that shows it.

    None while it is not over.
    """
    did = in_words(offer)
    if offer["kind"] == "request":
        now = await asyncio.to_thread(_request, offer)
        if now is None or now.state in kept.OPEN:
            return None
        return (f"{did}: {_STATES[now.state]}", *how_it_went(now, settings))
    if offer["job"] is None:
        if not offer["change"] or offer["change"] == "asked":
            return None
        return (
            f"{did}: kept as a change",
            f"It is change {offer['change']} now, not live yet.",
            [],
        )
    root = project_root()
    job = await asyncio.to_thread(store.find, root, offer["job"])
    if job is None or job.state not in store.OVER:
        return None
    worked = job.state == "done"
    lines = await asyncio.to_thread(store.lines, root, job.id, _LINES)
    printed = "\n".join(lines) or None
    said, seen = _said(job.said, printed, settings, worked=worked)
    return f"{did}: {_STATES['done' if worked else 'failed']}", said, seen


def how_it_went(now: kept.Request, settings: AssistantConfig) -> tuple[str, list[str]]:
    """Each step of a request, with as much of its answer as the settings let the model see."""
    if now.state == "rejected":
        return f"They said no. {f'Why: {now.reason}' if now.reason else ''}".strip(), []
    parts, seen = [], []
    for step in now.steps:
        about = f"{step.number}. {step.title}" + (f" ({step.target})" if step.target else "")
        if step.state == "skipped":
            parts.append(f"{about}: left out")
            continue
        worked = step.state == "done"
        result = step.result
        if result is not None and not isinstance(result, str):
            result = json.dumps(result, default=str)
        said, shown = _said(step.said, result, settings, worked=worked)
        parts.append(f"{about}: {_STATES['done' if worked else 'failed']}\n{said}".strip())
        seen += [one for one in shown if one not in seen]
    if now.reason:
        parts.append(f"The person said: {now.reason}")
    return "\n".join(parts)[-_LONGEST:], seen


def _said(
    said: str | None, answer: str | None, settings: AssistantConfig, *, worked: bool
) -> tuple[str, list[str]]:
    """An error, and what was printed or answered, where a setting lets the model see them."""
    parts, seen = [], []
    if said and settings.show_errors:
        parts.append(said)
        seen.append(ERROR_TEXT)
    if answer and settings.show_logs and (worked or settings.show_errors):
        parts.append(f"What it said at the end:\n{answer[-_LONGEST:]}")
        seen.append(OUTPUT)
    if (said or answer) and not parts:
        parts.append("What it said is not shown to you.")
    return "\n".join(parts), seen


__all__ = ["KINDS", "how_it_went", "in_words", "offered", "outcome_of"]
