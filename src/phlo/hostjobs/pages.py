"""What Observatory's own pages need, which a page must not take away.

Someone who stops one of these from a page could not start it again there. The command
line can still stop them.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from phlo.config.project import runs_without_containers
from phlo.plugins.compose import beside_processes
from phlo.plugins.discovery.services import ServiceDefinition, ServiceDiscovery
from phlo.yaml_reader import load_yaml

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping
    from pathlib import Path


def needs_in_containers(root: Path) -> dict[str, set[str]]:
    """What each container waits for, with what this project chose, such as its object store."""
    if runs_without_containers(root):
        found = beside_processes.rendered(root)
    else:
        try:
            text = (root / ".phlo" / "docker-compose.yml").read_text(encoding="utf-8")
        except OSError:
            return {}
        found = (load_yaml(text) or {}).get("services") or {}
    return {name: set(service.get("depends_on") or ()) for name, service in found.items()}


def carriers(
    known: Mapping[str, ServiceDefinition], in_containers: Mapping[str, set[str]]
) -> set[str]:
    """The services that bring the pages to people, and what those cannot work without."""
    found: set[str] = set()
    waiting = [name for name, service in known.items() if service.carries_pages]
    while waiting:
        name = waiting.pop()
        if name in found or not (name in known or name in in_containers):
            continue
        found.add(name)
        chosen = in_containers.get(name, set())
        if service := known.get(name):
            waiting.extend([*service.depends_on, *(service.dev.get("depends_on") or ())])
            # What it only uses, such as the object store, it runs without.
            chosen = {
                need for need in chosen if need not in known or not _only_used(service, known[need])
            }
        waiting.extend(chosen)
    return found


def _only_used(service: ServiceDefinition, by: ServiceDefinition) -> bool:
    """Whether one service has another only for roles that it also works without."""
    return bool(by.provides.keys() & set(service.uses)) and not (
        by.provides.keys() & set(service.requires)
    )


def why_not_stop(root: Path, services: Collection[str]) -> str | None:
    """Why a page does not stop these, or None when it may."""
    known = ServiceDiscovery().discover()
    needed = sorted(carriers(known, needs_in_containers(root)).intersection(services))
    if not needed:
        return None
    return (
        f"These pages need {' and '.join(needed)}, so nobody could start it again from here. "
        f"Run `phlo services stop --service {','.join(needed)}` in the project's folder."
    )
