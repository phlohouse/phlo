"""The tools that run in containers beside a project's own services, which are processes.

A project without containers has ``.phlo/docker-compose.yml`` only for such tools, their
helpers and the small containers that let them reach a process under its service name.
"""

from __future__ import annotations

import sys
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from phlo.config.project import runs_without_containers
from phlo.plugins.discovery.services import ServiceDefinition, ServiceDiscovery
from phlo.yaml_reader import load_yaml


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


def rendered(root: Path) -> dict[str, Any]:
    """The Compose services of the project's tools; none for a stack of containers.

    A project that moved here from containers can still have that stack's file.
    """
    compose_file = root / ".phlo" / "docker-compose.yml"
    if not compose_file.is_file() or not runs_without_containers(root):
        return {}
    found = (load_yaml(compose_file.read_text(encoding="utf-8")) or {}).get("services") or {}
    known = ServiceDiscovery().discover()
    return found if all(_belongs(known.get(name)) for name in found) else {}


def names(root: Path) -> list[str]:
    """The tools and helpers the project has in containers, without ways to processes."""
    if not (found := rendered(root)):
        return []
    known = ServiceDiscovery().discover()
    return sorted(name for name in found if not is_process(known[name]))


def lasting(root: Path) -> list[str]:
    """The ones that stay up, so not the jobs that prepare them."""
    found = rendered(root)
    return [name for name in names(root) if not is_job(found[name])]
