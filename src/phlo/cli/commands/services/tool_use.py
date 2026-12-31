"""Whether a tool can do its work in this lakehouse, by what the lakehouse is made of."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

from phlo.capabilities.resolver import FAMILY_DEFAULT_CAPABILITIES
from phlo.cli import show
from phlo.cli.output import user_error
from phlo.config.project_file import read_project_document
from phlo.plugins.discovery.services import ServiceDiscovery
from phlo.plugins.discovery.tool_card import ToolCard
from phlo.plugins.registry_client import list_registry_plugins


def cards_of(names: Iterable[str]) -> dict[str, ToolCard]:
    """The tools among ``names``, also those whose package is not in the project.

    A name is that of the service, or what someone types to add it.
    """
    known = ServiceDiscovery().discover()
    known |= {
        service.tool.add_as: service
        for service in known.values()
        if service.tool and service.tool.add_as
    }
    published = {
        plugin.name: replace(plugin.tool, guide=plugin.tool.guide or plugin.homepage)
        for plugin in list_registry_plugins()
        if plugin.tool
    }
    cards = {
        name: known[name].tool if name in known else published.get(name)
        for name in dict.fromkeys(names)
    }
    return {name: card for name, card in cards.items() if card}


def with_brought(names: Iterable[str]) -> list[str]:
    """``names`` and the tools that come with them, each once."""
    found = list(dict.fromkeys(names))
    # The list grows while it is read, so that what a brought tool brings comes too.
    for name in found:
        for card in cards_of([name]).values():
            found.extend(one for one in card.brings if one not in found)
    return found


def titles_of(names: Iterable[str]) -> list[str]:
    """What people call these services and tools."""
    names = list(names)
    cards, known = cards_of(names), ServiceDiscovery().discover()
    return [
        cards[name].title if name in cards else known[name].known_as if name in known else name
        for name in names
    ]


def describe_tools(names: Iterable[str]) -> None:
    """Say what each tool is for, to someone who has not added it."""
    for card in cards_of(names).values():
        show.heading(card.title, card.does)
        show.facts([*_use(card), ("First", _first(card))])
        show.line()


def say_use(names: Iterable[str]) -> None:
    """Add to the result what someone gets from the tools, and what makes each of use."""
    cards = cards_of(names)
    for card in cards.values():
        # The one tool that someone asked for is named above; of several, each says which it is.
        of = f"{card.title}: " if len(cards) > 1 else ""
        for label, value in _use(card):
            if value:
                show.fact(label, f"{of}{value}")
        if card.first and not card.first_command:
            show.fact("First", f"{of}{card.first}")
        if card.first_command:
            show.then(card.first_command, (card.first or card.title).rstrip(":"))


def _use(card: ToolCard) -> list[tuple[str, str | None]]:
    return [("Shows", card.shows), ("Guide", card.guide)]


def _first(card: ToolCard) -> str | None:
    return "\n".join(text for text in (card.first, card.first_command) if text) or None


def why_no_use(
    card: ToolCard, config: Mapping[str, Any], *, containers: bool, added: Collection[str] = ()
) -> str | None:
    """Why the tool has nothing to do here, or None when it works.

    ``containers`` is whether the lakehouse's own services run in containers, and ``added``
    are the services that someone chose, which can be such a provider too.
    """
    picked = {
        **FAMILY_DEFAULT_CAPABILITIES,
        **((config.get("capabilities") or {}).get("defaults") or {}),
    }
    lacks = [
        name for kind, name in card.needs.items() if picked.get(kind) != name and name not in added
    ]
    if lacks:
        return card.no_use_without_needs or (
            f"It needs {' and '.join(lacks)}, which this lakehouse does not have."
        )
    return None if containers else card.no_use_without_containers


def refuse_no_use(card: ToolCard, *, containers: bool, added: Collection[str] = ()) -> None:
    """Refuse a tool that has nothing to do in this project."""
    config = read_project_document(Path.cwd())
    why = why_no_use(card, config, containers=containers, added=added)
    if why is None:
        return
    if containers or why_no_use(card, config, containers=True, added=added):
        details, reason = "The tools that work here: phlo services tools", "tool_of_no_use"
    else:
        details, reason = (
            "To run this project's services in containers, set infrastructure.container_backend "
            "to docker or podman in phlo.yaml, then run phlo services init.",
            "containers_required",
        )
    raise user_error(
        f"{card.title} does not work in this lakehouse. {why}",
        details=[details],
        reason_code=reason,
    )
