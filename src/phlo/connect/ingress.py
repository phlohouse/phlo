"""The address that an ingress such as Traefik gives to a port of a service.

With ``ports.proxy_only`` a web page has no port of its own on this computer, so the name
that the ingress serves is the only way to it. That name is in the service's labels.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.config.project_secrets import parse_dotenv
from phlo.plugins.compose.gateway import GATEWAY_SERVICE, INGRESS_ROLE, entrypoint_port
from phlo.yaml_reader import load_yaml

if TYPE_CHECKING:
    from phlo.connect.context import ConnectContext, PublishedPort
    from phlo.plugins.discovery._service_definition import ServiceDefinition

#: Where every ingress listens in its container.
INGRESS_PORT = 80
_ROUTERS = "traefik.http.routers."
_SERVICES = "traefik.http.services."
_HOST = re.compile(r"Host\(`([^`]+)`\)")
_PLACEHOLDER = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^${}]*))?\}")


def interpolate(value: str, env: Mapping[str, str]) -> str:
    """Resolve nested Compose ``${VAR:-default}`` placeholders, innermost first."""
    while (
        resolved := _PLACEHOLDER.sub(
            lambda match: env.get(match.group(1)) or match.group(2) or "", value
        )
    ) != value:
        value = resolved
    return value


def routes(labels: object, env: Mapping[str, str], port: int) -> dict[str, str]:
    """The address of each container port that these labels give a name, by port.

    ``port`` is where the ingress answers on this computer.
    """
    if not isinstance(labels, Mapping) or str(labels.get("traefik.enable")).lower() != "true":
        return {}
    said = {str(key): str(value) for key, value in labels.items()}
    found: dict[str, str] = {}
    for key, rule in said.items():
        if not (key.startswith(_ROUTERS) and key.endswith(".rule")):
            continue
        router = key.removeprefix(_ROUTERS).removesuffix(".rule")
        if (named := _HOST.search(interpolate(rule, env))) is None:
            continue
        address = f"http://{named[1]}" + ("" if port == 80 else f":{port}")
        target = said.get(f"{_ROUTERS}{router}.service", router)
        if leads_to := said.get(f"{_SERVICES}{target}.loadbalancer.server.port"):
            found[leads_to] = address
        elif target == "api@internal":
            found[str(INGRESS_PORT)] = address
    return found


def published_ingress(
    context: ConnectContext, known: Mapping[str, ServiceDefinition]
) -> PublishedPort | None:
    """Where the project's ingress answers on this computer, if it has one."""
    for name in context.services:
        serves = name in known and INGRESS_ROLE in known[name].provides
        if serves and (published := context.published_port(name, INGRESS_PORT)):
            return published
    return None


def through_sign_in(context: ConnectContext, name: str, port: int) -> PublishedPort | None:
    """The port at which the sign-in in front of the lakehouse publishes the page."""
    gateway = context.services.get(GATEWAY_SERVICE)
    listens = entrypoint_port(gateway, name, port) if gateway else None
    return context.published_port(GATEWAY_SERVICE, listens) if listens else None


def only_address(
    context: ConnectContext, known: Mapping[str, ServiceDefinition], name: str, port: int
) -> str | None:
    """The ingress's address for a port that is published in no other way."""
    if context.published_port(name, port) or through_sign_in(context, name, port):
        return None
    ingress = published_ingress(context, known)
    if ingress is None:
        return None
    labels: Any = context.services.get(name, {}).get("labels")
    return routes(labels, context.env, ingress.port).get(str(port))


def public_url_settings(
    rendered: str,
    services: Iterable[ServiceDefinition],
    env: Mapping[str, Any],
    phlo_dir: Path,
    *,
    proxy_only: bool,
) -> dict[str, str]:
    """The public URL setting of each page that only the ingress serves, unless it has one.

    Links from Observatory and the redirects of the tool itself come from that setting, and
    would else lead to a port that is not open. ``rendered`` is the stack's Compose file.
    """
    if not proxy_only:
        return {}
    from phlo.connect.context import ConnectContext

    known = {service.name: service for service in services}
    values = {key: str(value) for key, value in env.items() if value is not None}
    overrides = phlo_dir / "overrides" / ".env"
    if overrides.is_file():
        values.update(parse_dotenv(overrides.read_text(encoding="utf-8")))
    context = ConnectContext(
        project_root=phlo_dir.parent,
        env=values,
        services=(load_yaml(rendered) or {}).get("services") or {},
    )
    return {
        page.public_url: address
        for name, service in known.items()
        if (page := service.web_page)
        and page.public_url
        and name in context.services
        and not values.get(page.public_url)
        and (address := only_address(context, known, name, page.port))
    }
