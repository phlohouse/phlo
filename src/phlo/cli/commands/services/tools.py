"""List the tools a lakehouse can have: those that are in, and those someone could add.

A tool is a service with a ``tool:`` block in its manifest. The registry carries the same
block for packages that are not installed, so they are listed too.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import click

from phlo.capabilities.support_status import load_support_manifest
from phlo.cli.commands.services.change_plan import chosen
from phlo.cli.commands.services.ports import _load_environment, _requested_host_ports
from phlo.cli.commands.services.running import broken_among, running_services
from phlo.cli.commands.services.utils import (
    PHLO_CONFIG_FILE,
    _get_service_overrides,
    _load_native_state,
    get_phlo_dir,
)
from phlo.cli.infrastructure.utils import get_project_name
from phlo.cli.output import echo_json, json_option, missing_phlo_project_error
from phlo.config.project import runs_without_containers
from phlo.plugins.discovery.services import ServiceDefinition, ServiceDiscovery
from phlo.plugins.discovery.tool_card import ToolCard
from phlo.plugins.registry_client import list_registry_plugins
from phlo.yaml_reader import load_yaml

GROUPS = {
    "look": "Look at data",
    "bring_in": "Bring data in",
    "find": "Find and describe data",
    "share": "Share data with programs",
    "run": "Run the lakehouse",
}


@dataclass(frozen=True, slots=True)
class Tool:
    """One tool, and how it stands in this lakehouse."""

    # What to type after ``phlo services add`` and ``remove``.
    name: str
    service: str
    title: str
    does: str
    group: str
    keeps: str | None
    # Whether the project has it, and whether it runs now.
    added: bool
    running: bool
    # It starts and stops again, or says it is not healthy.
    failing: bool
    # Whether its package is in the project already.
    installed: bool
    # It only runs in a container, and this lakehouse runs without any.
    needs_containers: bool
    # How well phlo stands behind it: supported, preview or development_only.
    support: str | None
    # Where people use it, once it runs: a port of this computer, or a page of Observatory.
    port: int | None
    page: str | None


def _support(packages: Mapping[str, str]) -> dict[str, str]:
    """How well phlo supports each service, by the package it comes in."""
    status = {item["name"]: item["target_status"] for item in load_support_manifest()["packages"]}
    return {name: status[package] for name, package in packages.items() if package in status}


def _package_of(source: Path) -> str:
    return (source if source.is_dir() else source.parent).name.replace("_", "-")


def _port(
    service: ServiceDefinition, card: ToolCard, own: dict[str, Any], env: dict[str, str]
) -> int | None:
    """The port of this computer that shows the tool's web page. ``own`` is from phlo.yaml."""
    if not card.opens or not card.opens.isdigit():
        return None
    page = [
        entry
        for entry in own.get("ports") or service.compose.get("ports") or []
        if str(entry).rsplit("/", 1)[0].endswith(f":{card.opens}")
    ]
    _, ports = _requested_host_ports({service.name: {"ports": page}}, {}, env)
    return ports[0][1] if ports else None


def tools_of(root: Path) -> list[Tool]:
    """Every tool, whether this project has it or not."""
    phlo_dir = root / ".phlo"
    config: dict[str, Any] = load_yaml((root / PHLO_CONFIG_FILE).read_text("utf-8")) or {}
    services = ServiceDiscovery().discover()
    published = {plugin.name: plugin for plugin in list_registry_plugins()}
    containers = not runs_without_containers(root)
    running = set(
        running_services(phlo_dir, get_project_name()) if containers else _native_running(root)
    )
    enabled = (config.get("services") or {}).get("enabled") or []
    added = running | (chosen(services, config) if containers else set(enabled))
    support = _support(
        {name: plugin.package for name, plugin in published.items()}
        # A manifest is in its package, and one package can have several.
        | {
            name: _package_of(service.source_path)
            for name, service in services.items()
            if service.source_path
        }
    )
    env = _load_environment(phlo_dir, config)
    overrides = _get_service_overrides(config)

    cards = {name: plugin.tool for name, plugin in published.items() if plugin.tool}
    cards |= {name: service.tool for name, service in services.items() if service.tool}
    here = sorted(added & cards.keys())
    failing = broken_among(get_project_name(), here) if containers and here else []
    return [
        Tool(
            name=card.add_as or name,
            service=name,
            title=card.title,
            does=card.does,
            group=card.group,
            keeps=card.keeps,
            added=name in added,
            running=name in running,
            failing=name in failing,
            installed=name in services,
            needs_containers=not containers
            and not (name in services and services[name].dev.get("command")),
            support=support.get(name),
            port=_port(services[name], card, overrides.get(name, {}), env)
            if name in services
            else None,
            page=card.opens if card.opens and card.opens.startswith("/") else None,
        )
        for name, card in sorted(cards.items(), key=lambda item: item[1].title.lower())
    ]


def _native_running(root: Path) -> list[str]:
    from phlo.cli.commands.services.processes import _running

    return list(_running(_load_native_state(root)))


@click.command("tools")
@json_option
def tools_cmd(output_json: bool) -> None:
    """List the tools you can add to this lakehouse, and those it has.

    Examples:
        phlo services tools
        phlo services tools --json
    """
    if not get_phlo_dir().exists():
        raise missing_phlo_project_error()
    tools = tools_of(Path.cwd())
    if output_json:
        echo_json({"tools": [asdict(tool) for tool in tools]})
        return
    width = max((len(tool.name) for tool in tools), default=0)
    for group, label in GROUPS.items():
        click.echo(label)
        for tool in (tool for tool in tools if tool.group == group):
            click.echo(f"  {tool.name:<{width}}  {_state(tool):<9}  {tool.does}")
        click.echo("")
    click.echo("See what adding one changes: phlo services add <name> --check")


def _state(tool: Tool) -> str:
    if tool.needs_containers:
        return "not here"
    if not tool.added:
        return ""
    return "failing" if tool.failing else "running" if tool.running else "stopped"
