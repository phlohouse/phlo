"""Which of a project's tools are in containers, and what its processes need to reach them.

For a project whose own services are processes; ``container_tools`` changes and runs them.
"""

from __future__ import annotations

import re
import socket
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from phlo.cli.commands.services import utils
from phlo.cli.commands.services.running import running_services
from phlo.cli.infrastructure.utils import get_project_name
from phlo.plugins.compose.beside_processes import (
    containers_in,
    is_process,
    lasting,
    names,
    rendered,
)
from phlo.plugins.compose.native import NativeProcessManager
from phlo.plugins.discovery._service_definition import ServicePort
from phlo.plugins.discovery.services import ServiceDefinition, ServiceDiscovery
from phlo.secret_rotation import RotationStack
from phlo.upgrade.engine import subprocess_runner

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping
    from pathlib import Path

__all__ = [
    "containers_in",
    "handed_to",
    "handed_to_processes",
    "is_process",
    "lasting",
    "names",
    "reached_from_here",
    "rendered",
    "running",
    "stack",
    "telemetry_environment",
    "with_addresses_here",
]

_ROLE_VALUE = re.compile(r"\{\{\s*([a-z][a-z0-9_]*)\.([A-Za-z0-9_]+)\??\s*\}\}")


def running(root: Path) -> list[str]:
    """The tools whose container runs; none when no engine answers."""
    if not (mine := names(root)):
        return []
    return sorted(set(mine) & set(running_services(root / ".phlo", get_project_name())))


def stack(root: Path) -> RotationStack | None:
    """The Compose stack of the project's tools, or None when it has none in a container."""
    return RotationStack(root, subprocess_runner) if names(root) else None


def handed_to_processes(root: Path, env: Mapping[str, str]) -> Callable[[str], dict[str, str]]:
    """What the project's tools in containers give a process, by its name: address, password."""
    if not (found := rendered(root)):
        return lambda _name: {}
    known = ServiceDiscovery().discover()
    tools = [known[name] for name in names(root)]
    chosen = utils._get_env_overrides(utils.project_settings(root))
    expand = NativeProcessManager(root)._expand_env_vars

    def handed(name: str) -> dict[str, str]:
        given = handed_to(known[name], tools, found, env) if name in known else {}
        # What phlo.yaml sets itself wins.
        return {key: expand(value, dict(env)) for key, value in given.items() if key not in chosen}

    return handed


def reached_from_here(root: Path, env: Mapping[str, str]) -> dict[str, str]:
    """The settings with each address of a tool's container as a process here reaches it.

    A setting's default can name the container, as the address that other containers use.
    """
    if not (found := rendered(root)):
        return dict(env)
    known = ServiceDiscovery().discover()
    tools = [known[name] for name in names(root)]
    return with_addresses_here(env, tools, found)


def with_addresses_here(
    env: Mapping[str, str], tools: Iterable[ServiceDefinition], rendered: Mapping[str, Any]
) -> dict[str, str]:
    """The settings in ``env``, with each tool's address as a process of this computer reaches it."""
    tools = list(tools)
    return {key: _here(value, tools, rendered, env) for key, value in env.items()}


def telemetry_environment(root: Path) -> dict[str, str]:
    """What a command of this project needs to send its telemetry where the services do.

    Without containers, `phlo run` runs the assets itself, and not in a service that got
    these settings when it started. Empty when no tool of the project takes telemetry, and when
    that tool is not running: a command would wait for it before it ends.
    """
    if not (found := rendered(root)):
        return {}
    known = ServiceDiscovery().discover()
    tools = [known[name] for name in names(root)]
    if not any("telemetry" in tool.client_settings for tool in tools):
        return {}
    env = with_addresses_here(utils._load_native_env_overrides(root), tools, found)
    expand = NativeProcessManager(root)._expand_env_vars
    values = {
        key: expand(_here(value, tools, found, env), env)
        for key, value in _client_settings(["telemetry"], tools).items()
    }
    return values if _answers(values.get("OTEL_EXPORTER_OTLP_ENDPOINT", "")) else {}


def _answers(address: str) -> bool:
    """Whether something listens at this address."""
    parts = urlsplit(address)
    try:
        with socket.create_connection((parts.hostname or "", parts.port or 0), timeout=1):
            return True
    except OSError:
        return False


def _client_settings(kinds: Iterable[str], tools: Iterable[ServiceDefinition]) -> dict[str, str]:
    """The settings these tools have for their clients of these kinds, as the tools wrote them."""
    kinds, values = list(kinds), {}
    for tool in tools:
        for kind in kinds:
            settings = tool.client_settings.get(kind, {})
            values.update(settings.get("environment", {}))
            values.update(settings.get("secret_env", {}))
    return {key: str(value) for key, value in values.items()}


def handed_to(
    process: ServiceDefinition,
    tools: Iterable[ServiceDefinition],
    rendered: Mapping[str, Any],
    env: Mapping[str, str],
) -> dict[str, str]:
    """The settings these tools have for ``process``, with their addresses on this computer."""
    roles: dict[str, dict[str, str]] = {}
    tools = list(tools)
    for tool in tools:
        roles.update(tool.provides)
    values = _client_settings(process.client_of, tools)
    environment = process.compose.get("environment")
    for key, value in (environment if isinstance(environment, dict) else {}).items():
        asked = _ROLE_VALUE.findall(str(value))
        if asked and all(name in roles.get(role, {}) for role, name in asked):
            values[key] = _ROLE_VALUE.sub(lambda m: roles[m.group(1)][m.group(2)], str(value))
    return {key: _here(value, tools, rendered, env) for key, value in values.items()}


def _here(
    value: str,
    tools: Iterable[ServiceDefinition],
    rendered: Mapping[str, Any],
    env: Mapping[str, str],
) -> str:
    """The value with each address of a tool's container as its port of this computer."""

    def published(name: str, container_port: str) -> str | None:
        for entry in rendered.get(name, {}).get("ports") or ():
            port = ServicePort.parse(entry)
            here = env.get(port.env_var or "") or port.host_port
            # Without a fixed port, only the engine knows which one it took.
            if port.container_port == int(container_port) and here:
                return f"127.0.0.1:{here}"
        return None

    for tool in tools:
        value = re.sub(
            rf"(?<![\w.-]){re.escape(tool.name)}:(\d+)\b",
            lambda match, name=tool.name: published(name, match.group(1)) or match.group(0),
            value,
        )
    return value
