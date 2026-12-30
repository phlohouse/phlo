"""The tools that run in containers beside a project's own services, which are processes.

A project without containers has ``.phlo/docker-compose.yml`` only for such tools, their
helpers and the small containers that let them reach a process under its service name.
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, Any

from phlo.config.project import runs_without_containers
from phlo.plugins.discovery.services import ServiceDefinition, ServiceDiscovery
from phlo.yaml_reader import load_yaml

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from pathlib import Path


def is_process(service: ServiceDefinition) -> bool:
    """Whether the service can run without a container."""
    return bool(service.dev.get("command"))


def never_in_container(service: ServiceDefinition) -> bool:
    """Whether the service is a process on this kind of computer, also beside containers."""
    return is_process(service) and sys.platform in (service.dev.get("not_in_containers_on") or ())


def containers_in(services: Iterable[ServiceDefinition]) -> list[ServiceDefinition]:
    """Those that only run in a container."""
    return [service for service in services if not is_process(service)]


def is_job(rendered: Mapping[str, Any]) -> bool:
    """Whether a service only runs once, to prepare something for another."""
    return str(rendered.get("restart")) == "no"


def _belongs(service: ServiceDefinition | None) -> bool:
    """Whether a rendered service is a tool, a tool's helper or the way to a process."""
    return service is not None and (
        is_process(service) or service.tool is not None or not service.default
    )


class Tools:
    """What the project's Compose file has beside its processes, read once.

    ``known`` is what ``ServiceDiscovery().discover()`` says, when the caller asked that already.
    """

    def __init__(self, root: Path, known: Mapping[str, ServiceDefinition] | None = None) -> None:
        self.rendered = _rendered(root, known)
        # The tools and helpers the project has in containers, without ways to processes.
        self.names: list[str] = []
        if self.rendered:
            known = ServiceDiscovery().discover() if known is None else known
            self.names = sorted(name for name in self.rendered if not is_process(known[name]))

    @property
    def lasting(self) -> list[str]:
        """The ones that stay up, so not the jobs that prepare them."""
        return [name for name in self.names if not is_job(self.rendered[name])]


def _rendered(root: Path, known: Mapping[str, ServiceDefinition] | None = None) -> dict[str, Any]:
    compose_file = root / ".phlo" / "docker-compose.yml"
    if not compose_file.is_file() or not runs_without_containers(root):
        return {}
    found = (load_yaml(compose_file.read_text(encoding="utf-8")) or {}).get("services") or {}
    known = ServiceDiscovery().discover() if known is None else known
    return found if all(_belongs(known.get(name)) for name in found) else {}


def rendered(root: Path) -> dict[str, Any]:
    """The Compose services of the project's tools; none for a stack of containers.

    A project that moved here from containers can still have that stack's file.
    """
    return _rendered(root)


def names(root: Path) -> list[str]:
    """The tools and helpers the project has in containers, without ways to processes."""
    return Tools(root).names


def lasting(root: Path) -> list[str]:
    """The ones that stay up, so not the jobs that prepare them."""
    return Tools(root).lasting
