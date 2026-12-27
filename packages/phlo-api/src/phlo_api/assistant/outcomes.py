"""What became of the things that the chat offered, in words for the model and the person."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any

from phlo.config_schema import AssistantConfig
from phlo.hostjobs import store

from phlo_api.api.operation_controls import project_root

_LINES = 60
_LONGEST = 6000


def in_words(offer: Mapping[str, Any]) -> str:
    """What an offer does, such as "Run `python shop.py open`"."""
    match offer["kind"]:
        case "command":
            return f"Run `{offer['command']}`"
        case "load":
            first, last = offer["first_day"], offer["last_day"]
            days = f" for {first}" + (f" to {last}" if last != first else "") if first else ""
            onwards = " and what is built from them" if offer["onwards"] else ""
            return f"Load {', '.join(offer['tables'])}{onwards}{days}"
        case "descriptions":
            tables = offer["tables"]
            return f"Describe {tables[0]['table'] if len(tables) == 1 else f'{len(tables)} tables'}"
        case _:
            return f"Change {', '.join(file['path'] for file in offer['files'])}"


def offered(offer: Mapping[str, Any]) -> str:
    """One line for the model about an offer of an earlier answer."""
    pressed = offer["job"] or offer["change"]
    return f"(You offered: {in_words(offer)}. {'They pressed it.' if pressed else 'They did not.'})"


async def outcome_of(
    offer: Mapping[str, Any], settings: AssistantConfig
) -> tuple[str, str, list[str]] | None:
    """How it went: a line for the chat, what the model hears, and whether that shows
    an error or a log. None while it is not over."""
    did = in_words(offer)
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
    words = f"{did}: {'done' if worked else 'did not work'}"
    lines = await asyncio.to_thread(store.lines, root, job.id, _LINES)
    said, seen = [], []
    if job.said and settings.show_errors:
        said.append(job.said)
        seen.append("error")
    if lines and settings.show_logs and (worked or settings.show_errors):
        said.append("What it printed at the end:\n" + "\n".join(lines))
        seen.append("log")
    if (job.said or lines) and not said:
        said.append("What it said is not shown to you.")
    return words, "\n".join(said)[-_LONGEST:], seen


__all__ = ["in_words", "offered", "outcome_of"]
