"""Host port allocation, proxy-only stripping, and downstream URL propagation.

Applies project-wide port offsets or free-port discovery to service ``*_PORT``
defaults before Compose and ``.env`` files are rendered, keeps downstream
settings (API CORS origins and observer endpoints) aligned with overridden
ports, and removes direct host bindings for Traefik-routed HTTP ports in
proxy-only stacks.
"""

from __future__ import annotations

import errno
import socket
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from phlo.infrastructure.utils import compose_project_name
from phlo.plugins.discovery._service_definition import (
    ServiceDefinition,
    ServicePort,
    ServicePortRangeError,
)


def is_host_port_available(port: int) -> bool:
    """Return whether the local host can bind the given TCP port."""
    bind_targets: list[tuple[int, tuple[str, int]]] = [(socket.AF_INET, ("0.0.0.0", port))]
    if hasattr(socket, "AF_INET6"):
        bind_targets.append((socket.AF_INET6, ("::", port)))
    for family, address in bind_targets:
        try:
            with socket.socket(family, socket.SOCK_STREAM) as sock:
                if family == socket.AF_INET6 and hasattr(socket, "IPV6_V6ONLY"):
                    sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(address)
        except AttributeError:
            continue
        except OSError as exc:
            if exc.errno in {errno.EAFNOSUPPORT, errno.EADDRNOTAVAIL} and family != socket.AF_INET:
                continue
            return False
    return True


_DEFAULT_CORS_ORIGINS = (
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:3001",
    "http://127.0.0.1:3001",
    "http://localhost:3005",
    "http://127.0.0.1:3005",
    "http://localhost:4000",
    "http://127.0.0.1:4000",
)
_MAX_PORT = 65535


def _ports_config(config: Mapping[str, Any] | None) -> Mapping[str, Any]:
    raw = (config or {}).get("ports")
    return raw if isinstance(raw, Mapping) else {}


def ports_proxy_only(config: Mapping[str, Any] | None) -> bool:
    """Return whether the project strips direct host ports for Traefik-routed services."""
    return bool(_ports_config(config).get("proxy_only", False))


def _service_ports(service: ServiceDefinition) -> list[ServicePort]:
    parsed: list[ServicePort] = []
    for raw in service.compose.get("ports") or []:
        try:
            parsed.append(ServicePort.parse(raw))
        except (ServicePortRangeError, ValueError):
            continue
    return parsed


def _parse_int_port(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    text = str(value).strip()
    if not text.isdigit():
        return None
    number = int(text)
    return number if 1 <= number <= _MAX_PORT else None


def _next_free_port(
    start: int,
    reserved: set[int],
    is_available: Callable[[int], bool],
) -> int:
    for candidate in range(start, _MAX_PORT + 1):
        if candidate not in reserved and is_available(candidate):
            return candidate
    raise ValueError(f"no free host port available at or above {start}")


def _allocate_service_ports(
    services: Sequence[ServiceDefinition],
    overrides: dict[str, Any],
    *,
    offset: int,
    auto: bool,
    is_available: Callable[[int], bool],
) -> None:
    reserved: set[int] = set()
    for service in services:
        for port in _service_ports(service):
            if port.env_var and port.env_var in overrides:
                explicit = _parse_int_port(overrides[port.env_var])
                if explicit is not None:
                    reserved.add(explicit)

    for service in services:
        for port in _service_ports(service):
            if not port.env_var or port.host_port is None:
                continue
            if port.env_var in overrides:
                continue
            candidate = port.host_port + offset
            if candidate > _MAX_PORT:
                raise ValueError(
                    f"{service.name} ({port.env_var}) port {port.host_port} + offset {offset} "
                    f"exceeds {_MAX_PORT}"
                )
            if auto:
                candidate = _next_free_port(candidate, reserved, is_available)
            reserved.add(candidate)
            if candidate != port.host_port:
                overrides[port.env_var] = str(candidate)


def _apply_observer_endpoint(
    service_names: set[str],
    overrides: dict[str, Any],
) -> None:
    if "phlo-observer" not in service_names or "OBSERVE_HTTP_ENDPOINT" in overrides:
        return
    observer_port = overrides.get("PHLO_OBSERVER_PORT", 10010)
    overrides["OBSERVE_HTTP_ENDPOINT"] = f"http://localhost:{observer_port}/v1/events"


def _apply_traefik_domain(
    service_names: set[str],
    overrides: dict[str, Any],
    *,
    project_name: str | None,
    isolate_domain: bool,
) -> None:
    if "traefik" not in service_names or not isolate_domain or not project_name:
        return
    if overrides.get("TRAEFIK_DOMAIN"):
        return
    slug = compose_project_name(project_name)
    overrides["TRAEFIK_DOMAIN"] = f"{slug}.phlo.localhost"


def _apply_api_cors_origins(
    service_names: set[str],
    overrides: dict[str, Any],
    *,
    project_name: str | None,
    shared_names: bool,
) -> None:
    if "phlo-api" not in service_names or overrides.get("PHLO_API_CORS_ORIGINS"):
        return
    obs_port = str(overrides.get("OBSERVATORY_PORT", "3001"))
    api_port = str(overrides.get("PHLO_API_PORT", "4000"))
    has_traefik = "traefik" in service_names
    custom_ports = obs_port != "3001" or api_port != "4000"
    if not (custom_ports or has_traefik or shared_names):
        return

    origins = list(_DEFAULT_CORS_ORIGINS)
    for port in (obs_port, api_port):
        origins.append(f"http://localhost:{port}")
        origins.append(f"http://127.0.0.1:{port}")
    if has_traefik:
        domain = str(overrides.get("TRAEFIK_DOMAIN") or "phlo.localhost")
        obs_host = str(overrides.get("OBSERVATORY_HOST") or f"observatory.{domain}")
        api_host = str(overrides.get("PHLO_API_HOST") or f"api.{domain}")
        traefik_port = str(overrides.get("TRAEFIK_HTTP_PORT", "80"))
        suffix = "" if traefik_port == "80" else f":{traefik_port}"
        origins.append(f"http://{obs_host}{suffix}")
        origins.append(f"http://{api_host}{suffix}")
    if shared_names:
        origins.extend(
            [
                "http://observatory.phlo.localhost",
                "http://observatory.phlo.localhost:8880",
            ]
        )
        if project_name:
            slug = compose_project_name(project_name)
            origins.extend(
                [
                    f"http://observatory.{slug}.phlo.localhost",
                    f"http://observatory.{slug}.phlo.localhost:8880",
                ]
            )
    overrides["PHLO_API_CORS_ORIGINS"] = ",".join(dict.fromkeys(origins))


def apply_port_defaults(
    services: Sequence[ServiceDefinition],
    env_overrides: Mapping[str, Any],
    config: Mapping[str, Any] | None = None,
    *,
    project_name: str | None = None,
    port_offset: int | None = None,
    auto_ports: bool | None = None,
    shared_names: bool | None = None,
    observer_enabled: bool | None = None,
    is_port_available: Callable[[int], bool] | None = None,
) -> dict[str, Any]:
    """Return env overrides with allocated host ports and derived service URLs.

    Explicitly configured ``*_PORT`` values in ``env_overrides`` are preserved.
    Raises: ValueError when an offset pushes a port past 65535 or no free port
    exists for auto-allocation.
    """
    overrides = dict(env_overrides)
    cfg = _ports_config(config)
    offset = int(port_offset if port_offset is not None else cfg.get("offset", 0) or 0)
    auto = bool(auto_ports if auto_ports is not None else cfg.get("auto", False))
    use_shared_names = bool(
        shared_names if shared_names is not None else cfg.get("shared_names", False)
    )
    if offset < 0:
        raise ValueError("port offset must be 0 or greater")
    probe = is_port_available or is_host_port_available
    if offset > 0 or auto:
        _allocate_service_ports(services, overrides, offset=offset, auto=auto, is_available=probe)

    service_names = {service.name for service in services}
    _apply_traefik_domain(
        service_names,
        overrides,
        project_name=project_name,
        isolate_domain=offset > 0 or auto,
    )
    if observer_enabled is None or observer_enabled:
        _apply_observer_endpoint(
            service_names if observer_enabled is None else {"phlo-observer"},
            overrides,
        )
    _apply_api_cors_origins(
        service_names,
        overrides,
        project_name=project_name,
        shared_names=use_shared_names,
    )
    return overrides


def _traefik_routed_container_ports(config: Mapping[str, Any]) -> set[int]:
    labels = config.get("labels")
    if not isinstance(labels, Mapping):
        return set()
    if str(labels.get("traefik.enable", "")).lower() != "true":
        return set()
    routed: set[int] = set()
    for key, value in labels.items():
        key_str = str(key)
        if key_str.startswith("traefik.http.services.") and key_str.endswith(
            ".loadbalancer.server.port"
        ):
            port = _parse_int_port(value)
            if port is not None:
                routed.add(port)
    return routed


def strip_proxied_host_ports(
    compose: dict[str, Any],
    services: Sequence[ServiceDefinition],
) -> None:
    """Remove direct host port bindings for HTTP ports routed through Traefik.

    Non-HTTP ports (such as PostgreSQL, Kafka, or ClickHouse native TCP) and
    services without Traefik labels keep their host bindings.
    """
    rendered = compose.get("services")
    if not isinstance(rendered, dict) or "traefik" not in rendered:
        return
    for service in services:
        if service.name == "traefik":
            continue
        svc_config = rendered.get(service.name)
        if not isinstance(svc_config, dict) or not svc_config.get("ports"):
            continue
        routed_ports = _traefik_routed_container_ports(svc_config)
        if not routed_ports:
            continue
        kept = []
        for entry in svc_config["ports"]:
            try:
                parsed = ServicePort.parse(entry)
            except (ServicePortRangeError, ValueError):
                kept.append(entry)
                continue
            if parsed.container_port not in routed_ports:
                kept.append(entry)
        if kept:
            svc_config["ports"] = kept
        else:
            svc_config.pop("ports", None)
