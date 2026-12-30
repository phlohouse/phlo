"""The project's ``host:`` and the plugin that knows that kind of host."""

from __future__ import annotations

from typing import TYPE_CHECKING

from phlo.capabilities.hosts import HostError, HostPlan, ProjectHost
from phlo.config.project import load_project_model

if TYPE_CHECKING:
    from pathlib import Path


def known_hosts() -> dict[str, ProjectHost]:
    """The kinds of host that installed packages bring, by name."""
    from phlo.application.discovery import discover_capabilities
    from phlo.capabilities.registry import get_capability_registry

    discover_capabilities()
    return {spec.name: spec.provider for spec in get_capability_registry().list("project_host")}


def host_named(name: str) -> ProjectHost:
    """One of them, or an error that names those there are."""
    hosts = known_hosts()
    if name not in hosts:
        raise HostError(
            f"No installed package provides the host {name}",
            hint=f"use one of these: {', '.join(sorted(hosts)) or 'none is installed'}",
        )
    return hosts[name]


def planned(root: Path) -> tuple[ProjectHost, HostPlan] | None:
    """The project's host and its machine there, or None when it runs in this folder."""
    config = load_project_model(root).host
    if config is None:
        return None
    return host_named(config.provider), HostPlan(
        name=config.name,
        region=config.region,
        size=config.size,
        memory_mb=config.memory_mb,
        disk_gb=config.disk_gb,
    )
