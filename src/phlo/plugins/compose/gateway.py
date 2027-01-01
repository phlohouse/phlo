"""Publish the stack's web UIs through the sign-in gateway.

A service lists the container ports of its web UI or API under ``sign_in``.
When the generated stack includes the ``gateway`` service, each such port is
removed from the service and published by the gateway instead, on the same
host port, behind oauth2-proxy. A browser without a session is sent to the
sign-in page; a script may send the identity provider's access token. The
gateway's routes are generated here, so it needs no access to Docker.

Routes that the optional Traefik ingress serves from Docker labels get the
same sign-in middlewares, so neither entry point serves a route without it.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from typing import Any

from phlo.plugins.discovery._service_definition import ServiceDefinition, ServicePort
from phlo.yaml_writer import dump_yaml

GATEWAY_SERVICE = "gateway"
# A service with this role routes names to the services whose labels ask for it.
INGRESS_ROLE = "ingress"
SIGN_IN_SERVICE = "oauth2-proxy"
LOCAL_IDP_SERVICE = "dex"
API_SERVICE = "phlo-api"
ROUTES_CONFIG = "phlo-gateway-routes"
ROUTES_TARGET = "/etc/phlo-gateway/routes.yaml"
CALLBACK_PATH = "/oauth2/callback"
# Defined by the sign-in service's labels for the Traefik ingress.
INGRESS_MIDDLEWARES = ("phlo-api-login@docker", "phlo-api-auth@docker")

_PORT = re.compile(
    r"^(?:(?P<ip>\d{1,3}(?:\.\d{1,3}){3}|\[[^\]]+\]):)?(?P<host>.+):(?P<target>\d+)(?:/tcp)?$"
)


def gateway_ports(compose: dict[str, Any], services: list[ServiceDefinition]) -> list[dict]:
    """Return the published UI ports the gateway takes over, in service order.

    The gateway listens on the port's default host port number, so every
    entrypoint has a fixed container port while the host port stays
    configurable through the service's own variable.
    """
    published = []
    listening: set[int] = set()
    hosts: dict[str, str] = {}
    for service in services:
        config = compose["services"].get(service.name) or {}
        for port in config.get("ports") or []:
            match = _PORT.match(port) if isinstance(port, str) else None
            if match is None or int(match["target"]) not in service.sign_in:
                continue
            try:
                parsed = ServicePort.parse(f"{match['host']}:{match['target']}")
            except ValueError:
                continue
            # The gateway publishes every UI itself, so two UIs declared on the
            # same host port can never both be reached.
            host = f"{match['ip'] or ''}:{match['host']}"
            if host in hosts:
                raise ValueError(
                    f"{service.name} and {hosts[host]} both publish host port "
                    f"{match['host']}; give one of them its own port"
                )
            hosts[host] = service.name
            listen = parsed.host_port or int(match["target"])
            while listen in listening:
                listen += 1
            listening.add(listen)
            published.append(
                {
                    "service": service.name,
                    "target": int(match["target"]),
                    "host": match["host"],
                    "listen": listen,
                    "ip": match["ip"],
                    "declaration": port,
                    "entrypoint": f"{service.name}-{match['target']}",
                }
            )
    return published


def entrypoint_port(gateway: Mapping[str, Any], service: str, target: int) -> int | None:
    """The port on which a rendered gateway listens for a service's page, if it does."""
    start = f"--entrypoints.{service}-{target}.address=:"
    for argument in gateway.get("command") or []:
        if str(argument).startswith(start):
            return int(str(argument).removeprefix(start))
    return None


def callback_urls(ports: list[dict]) -> list[str]:
    """Return the sign-in callback URLs a browser can come back to."""
    return [
        f"http://{host}:{port['host']}{CALLBACK_PATH}"
        for port in ports
        for host in ("localhost", "127.0.0.1")
    ]


def routes_document(ports: list[dict]) -> dict[str, Any]:
    """Return the gateway's Traefik dynamic configuration."""
    routers: dict[str, Any] = {}
    targets: dict[str, Any] = {
        SIGN_IN_SERVICE: {"loadBalancer": {"servers": [{"url": "http://oauth2-proxy:4180"}]}}
    }
    for port in ports:
        name = port["entrypoint"]
        # Programs get a plain 401; a browser goes to the sign-in page.
        routers[name] = {
            "rule": "PathPrefix(`/`)",
            "entryPoints": [name],
            "middlewares": ["sign-in"],
            "service": name,
            "priority": 1,
        }
        routers[f"{name}-browser"] = {
            "rule": "PathPrefix(`/`) && HeaderRegexp(`Accept`, `text/html`)",
            "entryPoints": [name],
            "middlewares": ["sign-in-redirect", "sign-in"],
            "service": name,
            "priority": 2,
        }
        targets[name] = {
            "loadBalancer": {"servers": [{"url": f"http://{port['service']}:{port['target']}"}]}
        }
    routers["sign-in"] = {
        "rule": "PathPrefix(`/oauth2/`)",
        "entryPoints": [port["entrypoint"] for port in ports],
        "service": SIGN_IN_SERVICE,
        "priority": 100,
    }
    middlewares = {
        "sign-in": {
            "forwardAuth": {
                "address": "http://oauth2-proxy:4180/oauth2/auth",
                "trustForwardHeader": False,
                "authResponseHeaders": ["X-Auth-Request-Access-Token"],
                "addAuthCookiesToResponse": ["_oauth2_proxy"],
            }
        },
        # A browser without a session goes to the sign-in page and comes back.
        "sign-in-redirect": {
            "errors": {
                "status": ["401"],
                "statusRewrites": {"401": 302},
                "service": SIGN_IN_SERVICE,
                "query": "/oauth2/sign_in?rd={url}",
            }
        },
    }
    return {"http": {"routers": routers, "middlewares": middlewares, "services": targets}}


def apply_sign_in_gateway(
    compose: dict[str, Any],
    services: list[ServiceDefinition],
    *,
    publish_all_interfaces: bool = False,
) -> None:
    """Move every declared UI port behind the gateway, in place."""
    rendered = compose["services"]
    if SIGN_IN_SERVICE in rendered:
        for service in services:
            if INGRESS_ROLE in service.provides and service.name in rendered:
                _protect_ingress_routes(rendered, rendered[service.name])
    gateway = rendered.get(GATEWAY_SERVICE)
    if gateway is None:
        return
    if SIGN_IN_SERVICE not in rendered:
        raise ValueError("The sign-in gateway requires the oauth2-proxy service")
    ports = gateway_ports(compose, services)
    if not ports:
        raise ValueError("The sign-in gateway has no web UI or API to publish")
    for port in ports:
        config = rendered[port["service"]]
        config["ports"] = [item for item in config["ports"] if item != port["declaration"]]
        if not config["ports"]:
            del config["ports"]
    command = list(gateway.get("command") or [])
    published = list(gateway.get("ports") or [])
    for port in ports:
        command.append(f"--entrypoints.{port['entrypoint']}.address=:{port['listen']}")
        binding = f"{port['host']}:{port['listen']}"
        bind_ip = None if publish_all_interfaces else (port["ip"] or "127.0.0.1")
        published.append(f"{bind_ip}:{binding}" if bind_ip else binding)
    gateway["command"] = command
    gateway["ports"] = published
    document = dump_yaml(routes_document(ports), sort_keys=True)
    compose.setdefault("configs", {})[ROUTES_CONFIG] = {"content": document}
    gateway["configs"] = [
        *(gateway.get("configs") or []),
        {"source": ROUTES_CONFIG, "target": ROUTES_TARGET, "mode": 0o444},
    ]
    labels = gateway.setdefault("labels", {})
    # Compose does not recreate a container when only config content changes.
    labels["phlo.gateway-routes"] = hashlib.sha256(document.encode()).hexdigest()[:16]
    idp = rendered.get(LOCAL_IDP_SERVICE)
    if idp is not None:
        environment = idp.setdefault("environment", {})
        environment["PHLO_SIGN_IN_REDIRECT_URIS"] = ",".join(
            [*callback_urls(ports), *_declared_callbacks(rendered)]
        )
        # The API and Dagster load the identity provider's signing keys when
        # they start, so they wait for it.
        for name in _identity_consumers(rendered):
            config = rendered[name]
            depends_on = config.get("depends_on") or {}
            if isinstance(depends_on, list):
                depends_on = {item: {"condition": "service_started"} for item in depends_on}
            depends_on[LOCAL_IDP_SERVICE] = {"condition": "service_healthy"}
            config["depends_on"] = depends_on


def _declared_callbacks(rendered: dict[str, Any]) -> list[str]:
    """Callback URLs that services signing people in themselves declare (query engines)."""
    from phlo.plugins.compose.query_auth import CALLBACKS_LABEL

    callbacks: list[str] = []
    for config in rendered.values():
        labels = config.get("labels") if isinstance(config, dict) else None
        value = labels.get(CALLBACKS_LABEL) if isinstance(labels, dict) else None
        if isinstance(value, str):
            callbacks.extend(item for item in value.split(",") if item)
    return callbacks


def _identity_consumers(rendered: dict[str, Any]) -> list[str]:
    """Return the services that read the sign-in settings from the project overrides."""
    names = []
    for name, config in rendered.items():
        env_files = config.get("env_file") or []
        if isinstance(env_files, (str, dict)):
            env_files = [env_files]
        paths = [
            item.get("path", "") if isinstance(item, dict) else str(item) for item in env_files
        ]
        if name == API_SERVICE or any(path.endswith("overrides/.env") for path in paths):
            names.append(name)
    return names


def _protect_ingress_routes(rendered: dict[str, Any], ingress: dict[str, Any]) -> None:
    """Require sign-in on every router the ingress builds from Traefik's labels.

    The ingress also waits for the sign-in service, so a stack with sign-in
    never serves a route before it can be protected.
    """
    depends_on = ingress.get("depends_on") or {}
    if isinstance(depends_on, list):
        depends_on = {item: {"condition": "service_started"} for item in depends_on}
    depends_on.setdefault(SIGN_IN_SERVICE, {"condition": "service_started"})
    ingress["depends_on"] = depends_on
    for name, config in rendered.items():
        if name == SIGN_IN_SERVICE:
            continue
        labels = config.get("labels")
        if not isinstance(labels, dict):
            continue
        routers = {
            key.split(".")[3]
            for key in labels
            if str(key).startswith("traefik.http.routers.") and str(key).endswith(".rule")
        }
        for router in routers:
            key = f"traefik.http.routers.{router}.middlewares"
            current = [item for item in str(labels.get(key) or "").split(",") if item]
            bare = {item.split("@", 1)[0] for item in current}
            missing = [item for item in INGRESS_MIDDLEWARES if item.split("@", 1)[0] not in bare]
            if missing:
                labels[key] = ",".join([*missing, *current])
