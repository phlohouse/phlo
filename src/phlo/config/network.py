"""Host resolution helpers for Docker ↔ host portability.

When phlo CLI commands run on the host machine, Docker-internal hostnames
(``postgres``, ``minio``, ``trino``, etc.) are unreachable.  These helpers
detect that situation and transparently fall back to ``localhost`` with the
appropriate exposed port.

Inside a container the same lookup failing means the service is down or
restarting, not that the caller is on the host: those names are never
rewritten there. A long-lived process (a code server, a sensor daemon)
resolves its settings once, so a rewrite while, say, Trino restarts would
point it at its own ``localhost`` for the rest of its life.
"""

from __future__ import annotations

import os
import socket
from functools import cache
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import structlog

from phlo.config.env import project_env_value

logger = structlog.get_logger(__name__)

_LOCALHOST = {"localhost", "127.0.0.1", "::1"}
# Set for everything that runs on a machine of `phlo host add`.
HOSTED_VARIABLE = "PHLO_HOSTED"
_CONTAINER_MARKERS = ("/.dockerenv", "/run/.containerenv")


@cache
def inside_container() -> bool:
    """Whether this process runs in a container (Docker, Podman or Kubernetes).

    A machine of ``phlo host add`` may be a container too, but it is no part of a stack: the
    services are beside phlo in it, as they are on someone's own computer.
    """
    from phlo.config.process import get_process_settings

    if get_process_settings().phlo_hosted:
        return False
    if os.environ.get("KUBERNETES_SERVICE_HOST"):
        return True
    return any(Path(marker).exists() for marker in _CONTAINER_MARKERS)


def _port_from_env(port_env_var: str | None, default: int) -> int:
    """Resolve a port override, falling back when the value is invalid."""
    if not port_env_var:
        return default
    env_value = project_env_value(port_env_var, str(default))
    try:
        return int(env_value) if env_value is not None else default
    except ValueError:
        logger.warning(
            "invalid_port_env_value",
            env_var=port_env_var,
            value=env_value,
            fallback_port=default,
        )
        return default


def resolve_host(
    host: str,
    port: int,
    *,
    port_env_var: str | None = None,
    service: tuple[str, int] | None = None,
) -> tuple[str, int]:
    """Resolve a service hostname, falling back to localhost if DNS fails.

    Returns an ``(host, port)`` tuple resolved to ``localhost`` when the original
    hostname cannot be reached from the current environment. ``port_env_var``
    optionally supplies the host-exposed port.

    ``service`` is the name of the stack's own service and the port it listens on
    in the stack's network. Settings hold the port published on the host, because
    the generated environment file does, and a container that talks to the service
    itself needs the other one. Another host keeps the port it was given.
    """
    if inside_container():
        return (host, service[1]) if service is not None and host == service[0] else (host, port)
    if host in _LOCALHOST:
        return host, port

    try:
        # DNS resolution doubles as the container-detection probe: a
        # hostname that only exists inside the Docker network fails to
        # resolve on the host, which is the signal to rewrite to localhost
        # with the exposed port.
        socket.gethostbyname(host)
        return host, port
    except socket.gaierror:
        resolved_port = _port_from_env(port_env_var, port)
        logger.debug(
            "host_resolved_to_localhost",
            original_host=host,
            original_port=port,
            resolved_port=resolved_port,
        )
        return "localhost", resolved_port


def resolve_url(url: str, *, port_env_var: str | None = None) -> str:
    """Resolve a service URL, falling back to localhost if the host is unreachable.

    ``port_env_var`` optionally supplies the host-exposed port used in the
    substituted URL.
    """
    if not url:
        return url

    parsed = urlsplit(url)
    host = parsed.hostname
    if not host or host in _LOCALHOST or inside_container():
        return url

    try:
        socket.gethostbyname(host)
        return url
    except socket.gaierror:
        original_port = parsed.port
        default_port = original_port or (443 if parsed.scheme == "https" else 80)
        resolved_port = _port_from_env(port_env_var, default_port)
        netloc = f"localhost:{resolved_port}" if resolved_port else "localhost"
        resolved = urlunsplit((parsed.scheme, netloc, parsed.path, parsed.query, parsed.fragment))
        logger.debug(
            "url_resolved_to_localhost",
            original_url=url,
            resolved_url=resolved,
        )
        return resolved
