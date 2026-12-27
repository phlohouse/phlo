"""The commands of phlo, asked of phlo itself once, because packages add their own."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from typing import Any

from phlo.logging import get_logger

from phlo_api.api.operation_controls import project_root

logger = get_logger(__name__)

_WITHIN = 60.0
_known: list[dict[str, Any]] = []
_lock = asyncio.Lock()


async def all_commands() -> list[dict[str, Any]]:
    """Every command, with what it does and takes."""
    async with _lock:
        if not _known:
            _known.extend(await asyncio.to_thread(_read))
    return _known


async def commands_for(words: str) -> list[dict[str, Any]]:
    """The commands that fit, the best first."""
    wanted = {word for word in words.casefold().split() if len(word) > 1}
    scored = []
    for one in await all_commands():
        path = set(one["command"].casefold().split()[1:])
        told = one["does"].casefold()
        score = sum(3 if word in path else word in told for word in wanted)
        if score:
            scored.append((score, one))
    return [one for _, one in sorted(scored, key=lambda pair: -pair[0])[:8]]


def _read() -> list[dict[str, Any]]:
    try:
        # In a process of its own: every package's commands would stay in this one's memory.
        done = subprocess.run(
            [sys.executable, "-m", "phlo", "commands", "--json"],
            cwd=project_root(),
            capture_output=True,
            text=True,
            timeout=_WITHIN,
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
