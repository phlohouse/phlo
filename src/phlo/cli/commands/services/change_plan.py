"""What adding or removing a service would change, worked out before anything is changed.

``phlo services add`` and ``phlo services remove`` use the same plan for ``--check`` and
for the change itself, so what someone read is what happens.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import click

from phlo.cli.commands.services.ports import (
    _is_host_port_available,
    _load_environment,
    _requested_host_ports,
)
from phlo.cli.commands.services.required_env import provided_values, unset_required
from phlo.cli.commands.services.utils import (
    PlannedStack,
    get_enabled_disabled_service_names,
    normalize_services_enabled_disabled_config,
    plan_stack,
)
from phlo.cli.output import user_error
from phlo.config.project_file import FileChange, read_project_files
from phlo.config.project_secrets import parse_dotenv
from phlo.logging import get_logger
from phlo.plugins.compose.artifacts import host_identity_home
from phlo.plugins.compose.beside_processes import is_job
from phlo.plugins.discovery.services import ServiceDefinition, disabled_with_dependents
from phlo.yaml_reader import load_yaml

logger = get_logger(__name__)

# What a Compose file says about a service that its container does not have.
_NOT_IN_CONTAINERS = frozenset({"profiles", "depends_on"})


@dataclass(frozen=True, slots=True)
class Part:
    """One service a change touches."""

    name: str
    description: str


@dataclass(frozen=True, slots=True)
class Need:
    """A setting only a person can fill in, without which a service does not start."""

    service: str
    setting: str
    description: str


@dataclass(frozen=True, slots=True)
class TakenPort:
    """A port the change needs that another program on this computer already uses."""

    service: str
    port: int


@dataclass(slots=True)
class ServiceChange:
    """Everything one change does to the project and its running services."""

    starts: list[Part] = field(default_factory=list)
    # Jobs that run once, before what starts.
    prepares: list[Part] = field(default_factory=list)
    stops: list[Part] = field(default_factory=list)
    # Running services that start again, because their settings change with it.
    restarts: list[Part] = field(default_factory=list)
    packages: list[str] = field(default_factory=list)
    # Packages that the project has already, and gets in another version.
    moves_packages: list[str] = field(default_factory=list)
    # Those the project no longer has: for a tool that is only a package.
    removes_packages: list[str] = field(default_factory=list)
    passwords: list[str] = field(default_factory=list)
    needs: list[Need] = field(default_factory=list)
    taken_ports: list[TakenPort] = field(default_factory=list)
    # Why this computer cannot run a container now, when the change needs one.
    no_containers: str | None = None
    # What changes in phlo.yaml and the files it includes.
    settings: list[FileChange] = field(default_factory=list)
    # False when a package has to be installed before the rest can be known.
    complete: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def port_taken(self) -> click.ClickException:
        """The error for a change that needs a port another program uses."""
        port = self.taken_ports[0]
        return user_error(
            f"{port.service} needs port {port.port}, which another program on this computer "
            "uses. Nothing was changed.",
            run="phlo services ports",
            reason_code="port_in_use",
        )


def with_added(
    config: Mapping[str, Any],
    names: Iterable[str],
    services: Mapping[str, ServiceDefinition],
) -> dict[str, Any]:
    """The configuration with these services enabled, and with none that they need disabled."""
    changed = copy.deepcopy(dict(config))
    enabled, disabled = normalize_services_enabled_disabled_config(changed)
    names = set(names)
    again = {
        name
        for name in get_enabled_disabled_service_names(changed)[1]
        if names & disabled_with_dependents(services.values(), [name])
    }
    for name in again:
        own = changed["services"].get(name)
        if isinstance(own, dict) and own.get("enabled") is False:
            own["enabled"] = True
    changed["services"]["enabled"] = sorted({*enabled, *names})
    changed["services"]["disabled"] = sorted(set(disabled) - again)
    return changed


def with_removed(config: Mapping[str, Any], names: Iterable[str]) -> dict[str, Any]:
    """The configuration with these services disabled."""
    changed = copy.deepcopy(dict(config))
    enabled, disabled = normalize_services_enabled_disabled_config(changed)
    names = set(names)
    changed["services"]["enabled"] = sorted(set(enabled) - names)
    changed["services"]["disabled"] = sorted({*disabled, *names})
    return changed


def chosen(services: Mapping[str, ServiceDefinition], config: Mapping[str, Any]) -> set[str]:
    """The services this project runs: the defaults and those phlo.yaml enables.

    What they need is not in it, and neither is a service of a profile, which runs only
    when someone starts that profile.
    """
    enabled, disabled = get_enabled_disabled_service_names(dict(config))
    blocked = disabled_with_dependents(services.values(), disabled)
    defaults = {name for name, service in services.items() if service.default}
    return (defaults | (set(enabled) & set(services))) - blocked


def needed_by(
    rendered: Mapping[str, Mapping[str, Any]], names: Iterable[str], *, besides: Iterable[str] = ()
) -> set[str]:
    """These services and everything they need to run, directly or not.

    Read from a rendered stack, where a role a service needs is bound to its provider.
    What only ``besides`` need is left out: those run already.
    """
    besides = set(besides)
    found: set[str] = set()
    queue = list(names)
    while queue:
        name = queue.pop()
        if name in found or name in besides or name not in rendered:
            continue
        found.add(name)
        queue.extend(rendered[name].get("depends_on") or ())
    return found


def going_with(
    services: Mapping[str, ServiceDefinition],
    rendered: Mapping[str, Mapping[str, Any]],
    names: Iterable[str],
    *,
    chosen: Iterable[str],
    running: Iterable[str],
) -> tuple[list[str], list[str]]:
    """What leaves with ``names``: those in use that need them, and what only they needed.

    That is a setup job, a proxy, or a tool that came along, such as Prometheus with Grafana.
    It stays when someone chose it too, or when something that stays needs it. That it runs
    is no reason to stay: it runs because of what leaves.
    """
    names = list(names)
    chosen, running = set(chosen), set(running)
    needing = disabled_with_dependents(services.values(), names) - set(names)
    dependents = sorted(needing & (chosen | running))
    out = {*names, *dependents}
    needed = needed_by(rendered, out) - out
    kept = needed_by(rendered, (chosen | running - needed) - out)
    left_alone = sorted(
        name for name in needed - kept if name in services and not services[name].default
    )
    return dependents, left_alone


def _parts(services: Mapping[str, ServiceDefinition], names: Iterable[str]) -> list[Part]:
    return [
        Part(name, services[name].description if name in services else "") for name in sorted(names)
    ]


def changed_services(before: PlannedStack, after: PlannedStack) -> set[str]:
    """Services whose containers Compose makes again, going from one stack to the other.

    It keeps a container when only its profiles, or what it waits for, are different.
    """
    was, will = (
        {
            name: {key: value for key, value in spec.items() if key not in _NOT_IN_CONTAINERS}
            for name, spec in stack.rendered().items()
        }
        for stack in (before, after)
    )
    env_was, env_will = (
        {**parse_dotenv(stack.env), **parse_dotenv(stack.env_local)} for stack in (before, after)
    )
    # A password the project lacks is made up anew each time: only a known one can change.
    settings = {
        name
        for name in env_was.keys() & env_will.keys()
        if env_was[name] != env_will[name] and name in parse_dotenv(before.env)
    } | (env_was.keys() ^ env_will.keys())
    return {
        name
        for name in was.keys() & will.keys()
        if was[name] != will[name]
        or any(re.search(rf"\$\{{{re.escape(key)}\b", repr(will[name])) for key in settings)
    }


def plan_change(
    discovery: Any,
    config: dict[str, Any],
    changed: dict[str, Any],
    phlo_dir: Path,
    *,
    starting: Iterable[str] = (),
    stopping: Iterable[str] = (),
    running: Iterable[str] = (),
    packages: Iterable[str] = (),
) -> tuple[ServiceChange, PlannedStack]:
    """Compare the stack of ``config`` with that of ``changed``; nothing is written."""
    services = discovery.discover()
    running, stopping = set(running), set(stopping)
    after = plan_stack(discovery, copy.deepcopy(changed), phlo_dir)
    before = plan_stack(discovery, copy.deepcopy(config), phlo_dir)
    rendered = after.rendered()
    new = needed_by(rendered, starting, besides=running)
    restarts = (changed_services(before, after) & running) - new - stopping
    packages = list(packages)
    if packages:
        restarts |= {
            name for name in running if host_identity_home(rendered.get(name)) is not None
        } - stopping
    change = ServiceChange(
        starts=_parts(services, (name for name in new if not is_job(rendered[name]))),
        prepares=_parts(services, (name for name in new if is_job(rendered[name]))),
        stops=_parts(services, stopping & running),
        restarts=_parts(services, restarts),
        packages=packages,
        settings=read_project_files(phlo_dir.parent).changed(changed),
    )
    if new:
        add_what_is_missing(change, after, changed, phlo_dir, new)
    return change, after


def add_what_is_missing(
    change: ServiceChange,
    after: PlannedStack,
    config: dict[str, Any],
    phlo_dir: Path,
    starting: set[str],
) -> None:
    known = _load_environment(phlo_dir, config)
    made = {name: value for name, value in parse_dotenv(after.env_local).items() if value}
    env = {**parse_dotenv(after.env), **made, **known}
    new = [service for service in after.services if service.name in starting]
    change.passwords = sorted(
        name
        for service in new
        for name, spec in service.env_vars.items()
        if isinstance(spec, dict) and spec.get("secret") and name in made and not known.get(name)
    )
    missing = unset_required(new, env, provided_values(load_yaml(after.compose)))
    for service in new:
        for name in missing.get(service.name, []):
            about = service.env_vars[name].get("description") or ""
            change.needs.append(Need(service.name, name, about))
    waiting = set(missing)
    rendered = {name: spec for name, spec in after.rendered().items() if name in starting - waiting}
    _, ports = _requested_host_ports(rendered, {}, env)
    change.taken_ports = [
        TakenPort(service, port)
        for service, port, _ in ports
        if port and not _is_host_port_available(port)
    ]
