"""Where a person's browser finds the web page of each service that has one."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass, replace
from typing import Any

from phlo.connect.context import ConnectContext
from phlo.connect.ingress import only_address, published_ingress, through_sign_in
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
    # Whether the project's ingress is the only way to it: the port is the ingress's then, and
    # public_url holds the name, which that port goes by.
    by_ingress: bool = False


def web_addresses(
    context: ConnectContext,
    known: Mapping[str, ServiceDefinition],
    processes: Collection[str] = (),
) -> dict[str, WebAddress]:
    """The page of each service of the project that this computer can open, by service.

    ``processes`` are the services that run on this computer without a container.
    """
    context = replace(context, services={**context.services, **_as_processes(known, processes)})
    found = {}
    for name in context.services:
        service = known.get(name)
        if service is None or (page := service.web_page) is None:
            continue
        own = context.published_port(name, page.port)
        published = own or through_sign_in(context, name, page.port)
        public = context.env.get(page.public_url or "", "").strip()
        named = None
        if published is None:
            named = only_address(context, known, name, page.port)
            published = published_ingress(context, known) if named else None
        if published is None:
            continue
        if named and not public:
            public = named + page.path.removesuffix("/")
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
            by_ingress=named is not None,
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
