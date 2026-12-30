"""Where a person's browser finds the web page of each service that has one."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from phlo.plugins.compose.gateway import GATEWAY_SERVICE, entrypoint_port

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping

    from phlo.connect.context import ConnectContext, PublishedPort
    from phlo.plugins.discovery.services import ServiceDefinition


@dataclass(frozen=True, slots=True)
class WebAddress:
    """A service's web page, on the computer that the lakehouse runs on."""

    title: str
    port: int
    path: str
    # http, or https where the service has a certificate of the project's own.
    scheme: str
    # Whether other computers can reach that port, or only this one.
    open_to_others: bool
    # The whole address, for a project that gave the page one of its own.
    public_url: str | None
    first: str | None
    password: str | None
    inside: bool
    # Whether it brings Observatory's own pages to people, and so is no other tool.
    own: bool


def web_addresses(
    context: ConnectContext,
    known: Mapping[str, ServiceDefinition],
    processes: Collection[str] = (),
) -> dict[str, WebAddress]:
    """The page of each service of the project whose port is published, by service.

    ``processes`` are the services that run on this computer without a container.
    """
    context = replace(context, services={**context.services, **_as_processes(known, processes)})
    found = {}
    for name in context.services:
        service = known.get(name)
        if service is None or (page := service.web_page) is None:
            continue
        own = context.published_port(name, page.port)
        published = own or _through_sign_in(context, name, page.port)
        if published is None:
            continue
        public = context.env.get(page.public_url or "", "").strip()
        certified = own is not None and context.tls and service.tls.get("certificate") is True
        found[name] = WebAddress(
            title=page.title,
            port=published.port,
            path=page.path,
            scheme="https" if certified else "http",
            open_to_others=not published.loopback_only,
            public_url=public if public.startswith(("http://", "https://")) else None,
            first=page.first,
            password=page.password,
            inside=page.inside,
            own=service.carries_pages,
        )
    return found


def _as_processes(
    known: Mapping[str, ServiceDefinition], processes: Collection[str]
) -> dict[str, dict[str, Any]]:
    """They have the ports that their containers would publish, for this computer only."""
    return {
        name: {"ports": [f"127.0.0.1:{port}" for port in known[name].compose.get("ports", [])]}
        for name in processes
        if name in known
    }


def _through_sign_in(context: ConnectContext, name: str, port: int) -> PublishedPort | None:
    """The port at which the sign-in in front of the lakehouse publishes the page."""
    gateway = context.services.get(GATEWAY_SERVICE)
    listens = entrypoint_port(gateway, name, port) if gateway else None
    return context.published_port(GATEWAY_SERVICE, listens) if listens else None
