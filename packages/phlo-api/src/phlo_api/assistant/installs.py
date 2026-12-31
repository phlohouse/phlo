"""How the chat offers what the project lacks: a tool of phlo, or a Python package.

Both are jobs of the lakehouse's computer, which installs them and restarts what has to
read them. That computer first looks at what would change, so the model hears at once of a
package that does not exist, and the person sees on the card what they say yes to.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Mapping
from typing import Any

from phlo.capabilities.model_providers import ModelTool
from phlo.cli.commands.services.tools import Offered, offered
from phlo.plugins.registry_client import list_registry_plugins

from phlo_api.api.operation_controls import project_root
from phlo_api.assistant.acting import WHY, Acting, one_line
from phlo_api.assistant.asking import answer_shape
from phlo_api.assistant.lookups import LookupRefused

ADDS_A_TOOL, ADDS_PACKAGES = "tools.add", "packages.add"
OFFER_INSTALL = ModelTool(
    "offer_install",
    "Offer to install what the project lacks, as a button for the person: a tool of phlo from your "
    "list, or Python packages that its code needs. phlo restarts what has to read it. "
    "Offer one tool at a time.",
    answer_shape(
        name={
            "type": "string",
            "description": "The tool as your list names it, such as reports. Or Python packages as "
            "PyPI names them, several with commas between them, such as beautifulsoup4, lxml>=5.",
        },
        why=WHY,
    ),
)
# What people type in a terminal to install something.
_BY_COMMAND = re.compile(
    r"(?:^|[;&|]\s*)(?:uv\s+run\s+)?(?:phlo\s+(?:packages\s+install|services\s+add)"
    r"|uv\s+add|(?:uv\s+|python3?\s+-m\s+)?pip3?\s+install)\s"
)


def installs_something(command: str) -> bool:
    """Whether a command does what an offer to install does better."""
    return _BY_COMMAND.search(command.strip()) is not None


async def offer_install(acting: Acting, given: Mapping[str, str]) -> str:
    """Offer a tool or Python packages, once it is sure that they can be had."""
    names = [name for part in given["name"].split(",") if (name := part.strip().strip("`"))]
    if not names:
        raise LookupRefused("Say what to install.")
    tools = await asyncio.to_thread(offered, project_root())
    fits = [tool for name in names for tool in tools if name.casefold() in tool.names]
    if not fits:
        return await _packages(acting, names, given["why"])
    if len(names) > 1:
        raise LookupRefused(
            f"{fits[0].title} is a tool of phlo. Offer it by itself, and the rest once it is in."
        )
    return await _tool(acting, fits[0], given["why"])


async def _tool(acting: Acting, tool: Offered, why: str) -> str:
    if tool.added:
        raise LookupRefused(f"The project has {tool.title} already.")
    if tool.no_use:
        raise LookupRefused(f"{tool.title} does not work in this lakehouse. {tool.no_use}")
    acting.room()
    change = await _look(acting, tool.title, f"{ADDS_A_TOOL}.look", {"name": tool.name})
    steps = [{"action": ADDS_A_TOOL, "arguments": {"name": tool.name}}]
    said = await acting.offer(steps, why, title=f"Add {tool.title}")
    first = f"\nWhat has to be done once it is in: {tool.first}" if tool.first else ""
    return f"{said}\n{_in_words(change)}{first}"


async def _packages(acting: Acting, names: list[str], why: str) -> str:
    asking = acting.asking
    if not asking.may.here:
        raise LookupRefused(f"You cannot offer Python packages. {asking.may.why_not_here}")
    wanted = {name.casefold() for name in names}
    for plugin in await asyncio.to_thread(list_registry_plugins):
        if plugin.type == "service" and wanted & {plugin.name, plugin.package}:
            raise LookupRefused(
                f"{plugin.name} is a part of a stack and no tool to add. "
                "Moving the project to a stack that has it is the action moves.go."
            )
    acting.room()
    named = ", ".join(names)
    change = await _look(acting, named, f"{ADDS_PACKAGES}.look", {"packages": names})
    if change["complete"] and not change["packages"] and not change["moves_packages"]:
        raise LookupRefused(f"The project has {named} already, so its code can use it.")
    steps = [{"action": ADDS_PACKAGES, "arguments": {"packages": names}}]
    said = await acting.offer(steps, why, title=f"Install {one_line(named)}")
    return f"{said}\n{_in_words(change)}"


async def _look(
    acting: Acting, what: str, action: str, arguments: Mapping[str, Any]
) -> dict[str, Any]:
    """What it would change, or why it cannot be."""
    await acting.step("search", f"What installing {one_line(what)} changes")
    looked = await acting.asking.lookups.post(f"actions/{action}/look", {"arguments": arguments})
    change = looked["result"]
    if not looked["works"] or not isinstance(change, dict):
        raise LookupRefused(looked["said"] or f"{what} cannot be installed.")
    if change["no_containers"]:
        raise LookupRefused(f"{what} needs Docker or Podman here. {change['no_containers']}")
    if change["taken_ports"]:
        port = change["taken_ports"][0]["port"]
        raise LookupRefused(f"{what} needs port {port}, which another program uses.")
    return change


def _in_words(change: Mapping[str, Any]) -> str:
    """The same as the page shows, in short for the model."""
    parts = [
        ("It installs", change["packages"]),
        ("It changes the version of", change["moves_packages"]),
        ("It starts", [one["name"] for one in change["starts"]]),
        ("It restarts", [one["name"] for one in change["restarts"]]),
        (
            "It waits for these settings, which only the person can give",
            [one["setting"] for one in change["needs"]],
        ),
    ]
    return " ".join(f"{label}: {', '.join(names)}." for label, names in parts if names)


__all__ = ["OFFER_INSTALL", "installs_something", "offer_install"]
