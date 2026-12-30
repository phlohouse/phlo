"""When write-audit-publish can be offered: the project's catalogue keeps branches.

What decides it is what the installed catalogue provider declares, so any package
that implements branches and publishing from them counts, on every stack.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

    from phlo.cli.templates.stacks import ProjectStack

WAP_OFFER = (
    "Write-audit-publish is off. To check new data before anyone sees it:\n"
    "  uv run phlo settings set wap.enabled=true"
)


def catalog_branches(name: str | None = None) -> bool | None:
    """Whether catalogue ``name``, or the project's own, keeps branches.

    None when no installed package provides that catalogue, so nobody can tell.
    """
    catalog = _catalog(name)
    return None if catalog is None else catalog[1]


def stack_branches(stack: ProjectStack) -> bool:
    """Whether the catalogue ``stack`` gives a project keeps branches, as its package declares.

    Where the package is not installed yet (the project installs it), the stack says.
    """
    declared = catalog_branches(stack.capabilities["catalog"])
    return stack.branches if declared is None else declared


def _catalog(name: str | None) -> tuple[str, bool] | None:
    from phlo.application.discovery import discover_resources
    from phlo.capabilities.resolver import resolve_capability

    discover_resources()
    found = resolve_capability("catalog", name)
    if found is None:
        return None
    return found.name, found.support.supports_refs and found.support.supports_promote


def offered_by(root: Path) -> str | None:
    """The catalogue that makes write-audit-publish possible here, while it is off."""
    from phlo.config.project import load_wap_config

    if load_wap_config(root).enabled:
        return None
    catalog = _catalog(None)
    return catalog[0] if catalog is not None and catalog[1] else None
