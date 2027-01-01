"""Host port allocation, proxy-only stripping, and downstream URL propagation.

Applies project-wide port offsets or free-port discovery to service ``*_PORT``
defaults before Compose and ``.env`` files are rendered, tracks claimed host
ports per project under ``XDG_STATE_HOME/phlo/ports`` so stopped lakehouses
avoid collisions, keeps downstream settings (API CORS origins and observer
endpoints) aligned with overridden ports, and removes direct host bindings for
ingress-routed web UI pages in proxy-only stacks while keeping data services
reachable from the host.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import os
import socket
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from phlo.config.project import get_enabled_disabled_service_names
from phlo.infrastructure.utils import host_label
from phlo.plugins.compose.gateway import API_SERVICE, INGRESS_ROLE
from phlo.plugins.discovery._service_definition import (
    ServiceDefinition,
    ServicePort,
    ServicePortRangeError,
)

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


def _registry_folder() -> Path:
    chosen = os.environ.get("XDG_STATE_HOME", "").strip()
    return (Path(chosen) if chosen else Path.home() / ".local" / "state") / "phlo" / "ports"


def _registry_entry(project_root: Path) -> Path:
    digest = hashlib.sha256(str(project_root.resolve()).encode()).hexdigest()[:16]
    return _registry_folder() / f"{digest}.json"


def claimed_ports_by_other_projects(project_root: Path | None) -> set[int]:
    """Return host ports claimed by other existing projects in the user-level registry."""
    folder = _registry_folder()
    if not folder.is_dir():
        return set()
    own_root = str(project_root.resolve()) if project_root is not None else None
    claimed: set[int] = set()
    for path in folder.glob("*.json"):
        with contextlib.suppress(OSError, ValueError, TypeError):
            payload = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(payload, dict):
                continue
            recorded_root = payload.get("root")
            if not isinstance(recorded_root, str) or recorded_root == own_root:
                continue
            if not Path(recorded_root).is_dir():
                continue
            for value in payload.get("ports") or ():
                if isinstance(value, int) and 1 <= value <= _MAX_PORT:
                    claimed.add(value)
    return claimed


def record_project_ports(project_root: Path, ports: Iterable[int]) -> None:
    """Persist this project's claimed host ports in the user-level port registry."""
    entry = _registry_entry(project_root)
    entry.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    payload = {
        "root": str(project_root.resolve()),
        "ports": sorted({port for port in ports if 1 <= port <= _MAX_PORT}),
    }
    entry.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    with contextlib.suppress(OSError):
        entry.chmod(0o600)


def active_services(
    services: Sequence[ServiceDefinition],
    enabled_services: Collection[str] | None = None,
) -> list[ServiceDefinition]:
    """Return services in use: always-on services (no profile), enabled ones and what those need.

    Starting a service also starts the services it depends on, whatever their profile.
    """
    if enabled_services is None:
        return list(services)
    known = {service.name: service for service in services}
    waiting = [name for name, one in known.items() if not one.profile or name in enabled_services]
    used: set[str] = set()
    while waiting:
        name = waiting.pop()
        if name in known and name not in used:
            used.add(name)
            waiting.extend(known[name].depends_on)
    return [service for service in services if service.name in used]


def collect_effective_host_ports(
    services: Sequence[ServiceDefinition],
    env_overrides: Mapping[str, Any],
    *,
    enabled_services: Collection[str] | None = None,
) -> set[int]:
    """Return all resolved host TCP ports for the active services and env overrides."""
    resolved: set[int] = set()
    for service in active_services(services, enabled_services):
        for port in _service_ports(service):
            if port.env_var and port.env_var in env_overrides:
                explicit = _parse_int_port(env_overrides[port.env_var])
                if explicit is not None:
                    resolved.add(explicit)
                    continue
            if port.host_port is not None:
                resolved.add(port.host_port)
    return resolved


def _ports_config(config: Mapping[str, Any] | None) -> Mapping[str, Any]:
    raw = (config or {}).get("ports")
    return raw if isinstance(raw, Mapping) else {}


def ports_proxy_only(
    config: Mapping[str, Any] | None, services: Sequence[ServiceDefinition]
) -> bool:
    """Return whether the stack strips direct host ports for ingress-routed web pages.

    A stack's file also holds the ingress while nobody turned it on. Without one that
    runs, the pages keep their ports: nothing else would lead to them.
    """
    enabled, _ = get_enabled_disabled_service_names(dict(config or {}))
    return proxy_only_requested(config) and _has_ingress(active_services(services, enabled))


def proxy_only_requested(config: Mapping[str, Any] | None) -> bool:
    """Return whether phlo.yaml asks for it, with or without an ingress."""
    return bool(_ports_config(config).get("proxy_only", False))


def ports_auto_enabled(config: Mapping[str, Any] | None) -> bool:
    """Return whether the project persists auto-allocated host ports."""
    return bool(_ports_config(config).get("auto", False))


def _has_ingress(services: Sequence[ServiceDefinition]) -> bool:
    return any(INGRESS_ROLE in service.provides for service in services)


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
    other_project_ports: set[int],
    is_available: Callable[[int], bool],
) -> dict[str, str]:
    """Assign offset/auto host ports and return newly allocated ``env_var -> port`` values."""
    reserved: set[int] = set(other_project_ports)
    for service in services:
        for port in _service_ports(service):
            if port.env_var and port.env_var in overrides:
                explicit = _parse_int_port(overrides[port.env_var])
                if explicit is not None:
                    reserved.add(explicit)

    allocated: dict[str, str] = {}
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
            if auto or candidate != port.host_port:
                overrides[port.env_var] = str(candidate)
                if auto:
                    allocated[port.env_var] = str(candidate)
    return allocated


def _apply_observer_endpoint(
    service_names: set[str],
    overrides: dict[str, Any],
) -> None:
    if "phlo-observer" not in service_names or "OBSERVE_HTTP_ENDPOINT" in overrides:
        return
    observer_port = overrides.get("PHLO_OBSERVER_PORT", 10010)
    overrides["OBSERVE_HTTP_ENDPOINT"] = f"http://localhost:{observer_port}/v1/events"


def _apply_ingress_domain(
    has_ingress: bool,
    overrides: dict[str, Any],
    *,
    project_name: str | None,
    isolate_domain: bool,
) -> None:
    if not has_ingress or not isolate_domain or not project_name:
        return
    if overrides.get("TRAEFIK_DOMAIN"):
        return
    slug = host_label(project_name)
    overrides["TRAEFIK_DOMAIN"] = f"{slug}.phlo.localhost"


def _apply_api_cors_origins(
    service_names: set[str],
    has_ingress: bool,
    overrides: dict[str, Any],
    *,
    project_name: str | None,
    shared_names: bool,
) -> None:
    if API_SERVICE not in service_names or overrides.get("PHLO_API_CORS_ORIGINS"):
        return
    obs_port = str(overrides.get("OBSERVATORY_PORT", "3001"))
    api_port = str(overrides.get("PHLO_API_PORT", "4000"))
    custom_ports = obs_port != "3001" or api_port != "4000"
    if not (custom_ports or has_ingress or shared_names):
        return

    origins = list(_DEFAULT_CORS_ORIGINS)
    for port in (obs_port, api_port):
        origins.append(f"http://localhost:{port}")
        origins.append(f"http://127.0.0.1:{port}")
    if has_ingress:
        domain = str(overrides.get("TRAEFIK_DOMAIN") or "phlo.localhost")
        obs_host = str(overrides.get("OBSERVATORY_HOST") or f"observatory.{domain}")
        api_host = str(overrides.get("PHLO_API_HOST") or f"api.{domain}")
        ingress_port = str(overrides.get("TRAEFIK_HTTP_PORT", "80"))
        suffix = "" if ingress_port == "80" else f":{ingress_port}"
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
            slug = host_label(project_name)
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
    project_root: Path | None = None,
    port_offset: int | None = None,
    auto_ports: bool | None = None,
    shared_names: bool | None = None,
    observer_enabled: bool | None = None,
    enabled_services: Collection[str] | None = None,
    is_port_available: Callable[[int], bool] | None = None,
    allocated_ports_out: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Return env overrides with allocated host ports and derived service URLs.

    Explicitly configured ``*_PORT`` values in ``env_overrides`` are preserved.
    When ``auto_ports`` is enabled, only active services (always-on services
    plus ``enabled_services``) are probed and written into ``allocated_ports_out``
    so callers never save ports for unused profile services in ``phlo.yaml``,
    and ports claimed by other projects in ``XDG_STATE_HOME`` are avoided even
    when those projects are stopped.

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
        target_services = active_services(services, enabled_services) if auto else services
        other_ports = claimed_ports_by_other_projects(project_root) if auto else set()
        allocated = _allocate_service_ports(
            target_services,
            overrides,
            offset=offset,
            auto=auto,
            other_project_ports=other_ports,
            is_available=probe,
        )
        if allocated_ports_out is not None:
            allocated_ports_out.update(allocated)

    service_names = {service.name for service in services}
    has_ingress = _has_ingress(services)
    _apply_ingress_domain(
        has_ingress,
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
        has_ingress,
        overrides,
        project_name=project_name,
        shared_names=use_shared_names,
    )
    return overrides


def _ingress_routed_container_ports(config: Mapping[str, Any]) -> set[int]:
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
    """Remove direct host port bindings for browser-only ingress-routed web pages.

    Any service called directly by host commands (orchestrators, query engines,
    catalogs, object stores, APIs, and any service without
    ``web_page.browser_only: true``) keeps its direct host bindings.
    """
    rendered = compose.get("services")
    if not isinstance(rendered, dict):
        return
    if not any(
        INGRESS_ROLE in service.provides and service.name in rendered for service in services
    ):
        return
    for service in services:
        if (
            INGRESS_ROLE in service.provides
            or service.internal
            or service.web_page is None
            or not service.web_page.browser_only
        ):
            continue
        svc_config = rendered.get(service.name)
        if not isinstance(svc_config, dict) or not svc_config.get("ports"):
            continue
        routed_ports = _ingress_routed_container_ports(svc_config)
        page_port = service.web_page.port
        if page_port not in routed_ports:
            continue
        kept = []
        for entry in svc_config["ports"]:
            try:
                parsed = ServicePort.parse(entry)
            except (ServicePortRangeError, ValueError):
                kept.append(entry)
                continue
            if parsed.container_port != page_port:
                kept.append(entry)
        if kept:
            svc_config["ports"] = kept
        else:
            svc_config.pop("ports", None)
