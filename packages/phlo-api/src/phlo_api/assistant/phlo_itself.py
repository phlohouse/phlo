"""What the chat knows of phlo itself: every action, tool, command and setting, and phlo in Python.

The names stand in its instructions, so that it never has to search for what phlo can do.
What one of them takes is a look at phlo itself, and never at the web.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
from collections import defaultdict
from collections.abc import Mapping
from typing import Any

from phlo.capabilities.model_providers import ModelTool
from phlo.cli.commands.services.tools import offered

from phlo_api.actions.commands import all_commands
from phlo_api.api.operation_controls import project_root
from phlo_api.assistant.asking import Asking, answer_shape
from phlo_api.assistant.lookups import LookupRefused
from phlo_api.assistant.python_names import NOT_THERE
from phlo_api.assistant.setting_names import about_setting, setting_names

_WITHIN = 60.0
_MOST_ACTIONS = 500
_ENVIRONMENT = ("PATH", "HOME", "VIRTUAL_ENV", "PYTHONPATH", "SYSTEMROOT")
_PYTHON = re.compile(r"phlo(\.[A-Za-z]\w*)*")

LOOK_AT_PHLO = ModelTool(
    "look_at_phlo",
    "What something of phlo does and takes: an action, a command such as `phlo backup create`, a "
    "setting such as `phlo.yaml schedules` or `phlo.yaml schedules.cron`, or a name in Python such "
    "as `phlo.ingest` or `phlo.ingest.dlt`. Use it before you offer an action or a command, change "
    "a setting, or write code that uses phlo.",
    answer_shape(
        name={"type": "string", "description": "The action, command, setting or Python name."}
    ),
)


def sees_everything(asking: Asking) -> bool:
    """An answer of any action can hold rows, errors, logs or files."""
    settings = asking.assistant.settings
    return (
        settings.show_rows and settings.show_errors and settings.show_logs and settings.show_files
    )


async def tools_in_words(asking: Asking) -> list[str]:
    """The tools of phlo, those that the project has and those that it could get."""
    tools = await asyncio.to_thread(offered, project_root())
    has = [tool.name for tool in tools if tool.added]
    could = [tool for tool in tools if not tool.added and tool.no_use is None]
    not_here = [tool for tool in tools if not tool.added and tool.no_use is not None]
    how = (
        "for offer_install"
        if asking.may.loads
        else f"which you cannot offer to add. {asking.may.why_not_here}"
    )
    return [
        f"Tools that the project has: {', '.join(has) or 'none'}",
        f"Tools that it could get, {how}:",
        *(f"- {tool.name}: {tool.title}. {tool.does}" for tool in could),
        *(
            ["Tools that do not work in this lakehouse:"]
            + [f"- {tool.name}: {tool.no_use}" for tool in not_here]
            if not_here
            else []
        ),
    ]


async def what_phlo_does(asking: Asking) -> str:
    """Everything that can be done, by name, for the chat's instructions."""
    listed = (await asking.lookups.get("actions", limit=_MOST_ACTIONS))["items"]
    offered = [one for one in listed if one["level"] != "never"]
    parts = [
        "Everything that phlo can do is listed here, so you never have to search for it.",
        "Actions that change something, for offer_actions:",
        *(f"- {one['name']}: {one['title']}" for one in offered if not one["looks"]),
    ]
    if sees_everything(asking):
        reads = defaultdict(list)
        for one in offered:
            if one["looks"]:
                reads[one["area"]].append(one["name"])
        parts += [
            "Actions that only read, for read_with_action:",
            *(f"- {area}: {', '.join(names)}" for area, names in sorted(reads.items())),
        ]
    parts += await tools_in_words(asking)
    parts.append(f"Settings in phlo.yaml: {', '.join(setting_names())}")
    if asking.may.here:
        groups = defaultdict(list)
        for one in await all_commands():
            _, _, path = one["command"].partition(" ")
            group, _, rest = path.partition(" ")
            groups[group].append(rest)
        parts += [
            "Commands, for offer_command:",
            *(
                f"- phlo {group}" + (f": {', '.join(filter(None, rest))}" if any(rest) else "")
                for group, rest in groups.items()
            ),
        ]
    return "\n".join(parts)


async def look_at_phlo(asking: Asking, given: Mapping[str, str]) -> str:
    """What one action, command, setting or Python name does and takes."""
    name = " ".join(given["name"].strip("` @()").split())
    if name.partition(" ")[0] == "phlo.yaml":
        return about_setting(name.removeprefix("phlo.yaml").strip())
    if name.startswith("phlo "):
        return await _command(name)
    if _PYTHON.fullmatch(name):
        return await asyncio.to_thread(_python, name)
    return await _action(asking, name)


async def _command(name: str) -> str:
    known = await all_commands()
    fits = [one for one in known if f"{name} ".startswith(f"{one['command']} ")]
    if fits:
        one = max(fits, key=lambda one: len(one["command"]))
        return f"{one['command']}: {one['does']}\nIt takes: {', '.join(one['takes']) or 'nothing'}"
    inside = [one for one in known if one["command"].startswith(f"{name} ")]
    if inside:
        return "\n".join(f"- {one['command']}: {one['does']}" for one in inside)
    raise LookupRefused(f"phlo has no command `{name}`.")


def _python(name: str) -> str:
    try:
        done = subprocess.run(
            [sys.executable, "-m", "phlo_api.assistant.python_names", name],
            cwd=project_root(),
            capture_output=True,
            text=True,
            timeout=_WITHIN,
            # It needs no setting and no password of the API.
            env={name: os.environ[name] for name in _ENVIRONMENT if name in os.environ},
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise LookupRefused(f"{name} could not be looked at.") from exc
    if done.returncode == NOT_THERE:
        raise LookupRefused(f"There is no {name} here: {done.stderr.strip().splitlines()[-1]}")
    if done.returncode:
        raise LookupRefused(f"{name} could not be looked at.")
    return done.stdout


async def _action(asking: Asking, name: str) -> str:
    found = await asking.lookups.get(f"actions/{name}")
    gives, takes = found["person_gives"], _without_env(found["takes"])
    env = asking.lookups.env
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


def _without_env(takes: Mapping[str, Any]) -> dict[str, Any]:
    """What an action takes, but for the environment, which phlo fills in."""
    fields = {name: kind for name, kind in takes.get("properties", {}).items() if name != "env"}
    needs = [name for name in takes.get("required", ()) if name != "env"]
    return {
        **{key: value for key, value in takes.items() if key not in {"properties", "required"}},
        "properties": fields,
        "required": needs,
    }


__all__ = ["LOOK_AT_PHLO", "look_at_phlo", "sees_everything", "what_phlo_does"]
