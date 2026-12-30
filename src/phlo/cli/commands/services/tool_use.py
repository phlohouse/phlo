"""Whether a tool can do its work in this lakehouse, by what the lakehouse is made of."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import click

from phlo.capabilities.resolver import FAMILY_DEFAULT_CAPABILITIES
from phlo.cli.output import user_error
from phlo.config.project_file import read_project_document
from phlo.plugins.discovery.services import ServiceDiscovery
from phlo.plugins.registry_client import list_registry_plugins

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping

    from phlo.plugins.discovery.tool_card import ToolCard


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


def say_use(names: Iterable[str], *, added: bool) -> None:
    """Say what someone gets from the tools, and what they do before each is of use."""
    for card in cards_of(names).values():
        click.echo(f"\n{card.title}" if added else f"{card.title}: {card.does}")
        if card.shows:
            click.echo(f"What you {'see' if added else 'will see'}: {card.shows}")
        if card.first:
            click.echo(f"What to do {'first' if added else 'once it is in'}: {card.first}")
        if card.first_command:
            click.echo(f"  {card.first_command}")
        if card.guide:
            click.echo(f"How to use {card.title}: {card.guide}")
        if not added:
            click.echo("")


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
