"""Whether a tool can do its work in this lakehouse, by what the lakehouse is made of."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from pathlib import Path
from typing import Any

from phlo.capabilities.resolver import FAMILY_DEFAULT_CAPABILITIES
from phlo.cli.output import user_error
from phlo.config.project_file import read_project_document
from phlo.plugins.discovery.tool_card import ToolCard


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
