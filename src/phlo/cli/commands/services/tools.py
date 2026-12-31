"""List the tools a lakehouse can have: those that are in, and those someone could add.

A tool is a service with a ``tool:`` block in its manifest, or a package that runs nothing
and has that block in the registry. The registry also carries the block of services whose
packages are not installed, so they are listed too.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import click

from phlo.capabilities.support_status import load_support_manifest
from phlo.cli import show
from phlo.cli.commands.services import package_tools, processes, tool_containers
from phlo.cli.commands.services.change_plan import chosen
from phlo.cli.commands.services.ports import _load_environment, _requested_host_ports
from phlo.cli.commands.services.running import broken_among, running_services, stopped_among
from phlo.cli.commands.services.tool_use import why_no_use
from phlo.cli.commands.services.utils import (
    _get_service_overrides,
    get_phlo_dir,
)
from phlo.cli.infrastructure.utils import get_project_name
from phlo.cli.output import echo_json, json_option, missing_phlo_project_error
from phlo.cli.templates.stacks import STACKS, can_run_here
from phlo.config.project import runs_without_containers
from phlo.config.project_file import read_project_document
from phlo.plugins.discovery.services import ServiceDefinition, ServiceDiscovery
from phlo.plugins.discovery.tool_card import ToolCard
from phlo.plugins.registry_client import RegistryPlugin, list_registry_plugins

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
    # What someone sees once it is in, and what they have to do first.
    shows: str | None
    first: str | None
    first_command: str | None
    keeps: str | None
    # Whether the project has it, and whether it runs now.
    added: bool
    running: bool
    # It starts and stops again, or says it is not healthy.
    failing: bool
    # Whether its package is in the project already.
    installed: bool
    # It runs in a container beside this lakehouse's own services, which run without any:
    # so it needs Docker or Podman, and they do not.
    in_container: bool
    # Why it is no use in this lakehouse, or None when it works here.
    no_use: str | None
    # The stacks to move to for one that is no use here.
    works_on: list[str]
    # How well phlo stands behind it: supported, preview or development_only.
    support: str | None
    # Where people use it, once it runs: a port of this computer, or a page of Observatory.
    port: int | None
    # Whether it has a web page of its own, also while it has no port yet.
    web_page: bool
    page: str | None
    # Nothing runs for it: the project gets its package, whose work the pipelines do.
    only_package: bool = False
    # Another package brought it, so it cannot be taken out by itself.
    comes_along: bool = False
    # The address of the page that says how to use it.
    guide: str | None = None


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
    if not card.web_page:
        return None
    page = [
        entry
        for entry in own.get("ports") or service.compose.get("ports") or []
        if str(entry).rsplit("/", 1)[0].endswith(f":{card.opens}")
    ]
    _, ports = _requested_host_ports({service.name: {"ports": page}}, {}, env)
    return ports[0][1] if ports else None


def _works_on(card: ToolCard) -> list[str]:
    """The stacks that always run in containers and have what the tool needs."""
    return [
        name
        for name, stack in STACKS.items()
        if card.needs.items() <= stack.capabilities.items() and not can_run_here(name)
    ]


@dataclass(frozen=True, slots=True)
class Offered:
    """One tool as the project's files know it, without a look at what runs."""

    # What to type after ``phlo services add``, and every other name it goes by.
    name: str
    names: frozenset[str]
    title: str
    does: str
    first: str | None
    added: bool
    # Why it is no use in this lakehouse, or None when it works here.
    no_use: str | None


def offered(root: Path) -> list[Offered]:
    """Every tool, from the project's files and the registry alone, so this is quick."""
    config = read_project_document(root)
    services = ServiceDiscovery().discover()
    published = {plugin.name: plugin for plugin in list_registry_plugins()}
    only_packages = package_tools.package_tools()
    containers = not runs_without_containers(root)
    enabled = (config.get("services") or {}).get("enabled") or []
    added = chosen(services, config) if containers else set(enabled)
    cards = {name: plugin.tool for name, plugin in published.items() if plugin.tool}
    cards |= {name: service.tool for name, service in services.items() if service.tool}
    found = []
    for service, card in sorted(cards.items(), key=lambda item: item[1].title.lower()):
        plugin = published.get(service)
        names = {service, card.add_as or service, card.title}
        if plugin:
            names |= {plugin.package, plugin.package.removeprefix("phlo-")}
        found.append(
            Offered(
                name=card.add_as or service,
                names=frozenset(name.casefold() for name in names),
                title=card.title,
                does=card.does,
                first=card.first,
                added=package_tools.is_installed(only_packages[service])
                if service in only_packages
                else service in added,
                no_use=why_no_use(card, config, containers=containers, added=enabled),
            )
        )
    return found


def tools_of(root: Path) -> list[Tool]:
    """Every tool, whether this project has it or not."""
    phlo_dir = root / ".phlo"
    config = read_project_document(root)
    services = ServiceDiscovery().discover()
    published = {plugin.name: plugin for plugin in list_registry_plugins()}
    containers = not runs_without_containers(root)
    running = set(running_services(phlo_dir, get_project_name()) if containers else _here(root))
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
    only_packages = package_tools.package_tools()
    cards = {name: card for name, card in cards.items() if name not in only_packages}
    cards |= {name: service.tool for name, service in services.items() if service.tool}
    here = sorted(added & cards.keys())
    looked_at = here if containers else sorted(set(here) & set(tool_containers.names(root)))
    failing = set(broken_among(get_project_name(), looked_at)) if looked_at else set()
    failing -= stopped_among(get_project_name(), failing)
    tools = [
        Tool(
            name=card.add_as or name,
            service=name,
            title=card.title,
            does=card.does,
            group=card.group,
            shows=card.shows,
            first=card.first,
            first_command=card.first_command,
            keeps=card.keeps,
            added=name in added,
            running=name in running,
            failing=name in failing,
            installed=name in services,
            in_container=not containers
            and not (name in services and tool_containers.is_process(services[name])),
            no_use=no_use,
            works_on=_works_on(card) if no_use else [],
            support=support.get(name),
            port=_port(services[name], card, overrides.get(name, {}), env)
            if name in services
            else None,
            web_page=card.web_page,
            page=card.page,
            guide=card.guide,
        )
        for name, card in sorted(cards.items(), key=lambda item: item[1].title.lower())
        for no_use in [why_no_use(card, config, containers=containers, added=enabled)]
    ]
    tools += [
        _package_tool(root, plugin, card, support.get(name), config, containers)
        for name, plugin in only_packages.items()
        if (card := plugin.tool)
    ]
    return sorted(tools, key=lambda tool: tool.title.lower())


def _package_tool(
    root: Path,
    plugin: RegistryPlugin,
    card: ToolCard,
    support: str | None,
    config: dict[str, Any],
    containers: bool,
) -> Tool:
    """How a tool that is only a package stands: it works as soon as the project has it."""
    installed = package_tools.is_installed(plugin)
    enabled = (config.get("services") or {}).get("enabled") or []
    no_use = why_no_use(card, config, containers=containers, added=enabled)
    return Tool(
        name=plugin.name,
        service=plugin.name,
        title=card.title,
        does=card.does,
        group=card.group,
        shows=card.shows,
        first=card.first,
        first_command=card.first_command,
        keeps=card.keeps,
        added=installed,
        running=installed,
        failing=False,
        installed=installed,
        in_container=False,
        no_use=no_use,
        works_on=_works_on(card) if no_use else [],
        support=support,
        port=None,
        web_page=False,
        page=card.page,
        only_package=True,
        comes_along=package_tools.comes_along(root, plugin),
        guide=card.guide or plugin.homepage,
    )


def _here(root: Path) -> list[str]:
    """What runs in a lakehouse without containers: processes, and its tools."""
    return [*processes.running(root), *tool_containers.running(root)]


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
        show.heading(label)
        for tool in (tool for tool in tools if tool.group == group):
            show.line(f"  {tool.name:<{width}}  {_state(tool):<9}  {tool.does}")
        show.line()
    for tool in (tool for tool in tools if tool.no_use):
        show.note(f"{tool.title} does not work here. {tool.no_use}")
    if any(tool.in_container and not tool.no_use for tool in tools):
        show.note("The other services run in a container here, which needs Docker or Podman.")
    if packages := [tool.title for tool in tools if tool.only_package]:
        show.note(f"These run nothing of their own: {', '.join(packages)}.")
    show.what_next([("phlo services add <name> --check", "see what adding one changes")])


def _state(tool: Tool) -> str:
    if tool.no_use and not tool.added:
        return "not here"
    if not tool.added:
        return ""
    if tool.only_package:
        return "added"
    return "failing" if tool.failing else "running" if tool.running else "stopped"
