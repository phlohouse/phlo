"""The connect plan: the project's endpoints, and the recipe each tool can use.

See :mod:`phlo.connect` for the overview and ADR 0118.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from phlo.connect.clients import BUILTIN_CLIENTS
from phlo.connect.context import ConnectContext, load_context
from phlo.connect.model import (
    ClientRecipe,
    ConnectClient,
    ConnectEndpoint,
    ConnectEndpointProvider,
    RecipeUnavailable,
)

READER_USER = "phlo-reader"
# The phlo.yaml setting that turns the read-only identity on.
READER_SETTING = "connect.reader"
# The phlo.yaml setting that runs the read-only Iceberg catalogue.
CATALOG_SETTING = "connect.catalog"


@dataclass(frozen=True, slots=True)
class ClientEntry:
    """One tool: the recipe for this project, or why it cannot connect."""

    client: ConnectClient
    recipe: ClientRecipe | None = None
    unavailable: str | None = None


@dataclass(frozen=True, slots=True)
class ConnectPlan:
    """The project's endpoints and every known tool's way in."""

    endpoints: tuple[ConnectEndpoint, ...]
    clients: tuple[ClientEntry, ...]
    reader_requested: bool = False
    query_auth: bool = False
    problems: tuple[str, ...] = field(default_factory=tuple)

    def client(self, name: str) -> ClientEntry | None:
        lowered = name.strip().lower()
        return next((entry for entry in self.clients if entry.client.name == lowered), None)

    def endpoint(self, name: str) -> ConnectEndpoint | None:
        return next((item for item in self.endpoints if item.name == name), None)


def endpoint_providers() -> dict[str, ConnectEndpointProvider]:
    """Every installed endpoint provider, by capability name."""
    from phlo.application.discovery import discover_capabilities
    from phlo.capabilities.registry import get_capability_registry

    discover_capabilities(authentication=False)
    return {
        spec.name: spec.provider
        for spec in get_capability_registry().list("connect_endpoint")
        if isinstance(spec.provider, ConnectEndpointProvider)
    }


def known_clients() -> list[ConnectClient]:
    """Built-in recipes, with those a package registers added or replacing them."""
    from phlo.application.discovery import discover_capabilities
    from phlo.capabilities.registry import get_capability_registry

    discover_capabilities(authentication=False)
    clients = {client.name: client for client in BUILTIN_CLIENTS}
    for spec in get_capability_registry().list("connect_client"):
        if isinstance(spec.provider, ConnectClient):
            clients[spec.provider.name] = spec.provider
    return list(clients.values())


def build_plan(
    context: ConnectContext,
    providers: Mapping[str, ConnectEndpointProvider],
    clients: Iterable[ConnectClient],
) -> ConnectPlan:
    """Describe every endpoint and match every tool to the first it can use."""
    endpoints: list[ConnectEndpoint] = []
    problems: list[str] = []
    for name in sorted(providers):
        try:
            endpoint = providers[name].describe(context)
        except Exception as exc:  # one broken provider must not hide the others
            problems.append(f"{name}: {exc}")
            continue
        if endpoint is not None:
            endpoints.append(endpoint)
    # Within a protocol, read-only endpoints first: tools outside the stack get
    # the least access that serves them.
    endpoints.sort(
        key=lambda item: (
            _PROTOCOL_ORDER.get(item.protocol, len(_PROTOCOL_ORDER)),
            item.credential.access != "read",
        )
    )
    by_protocol: dict[str, ConnectEndpoint] = {}
    for endpoint in endpoints:
        by_protocol.setdefault(endpoint.protocol, endpoint)
    entries: list[ClientEntry] = []
    for client in clients:
        entries.append(_entry(client, by_protocol))
    return ConnectPlan(
        endpoints=tuple(endpoints),
        clients=tuple(entries),
        reader_requested=context.reader,
        query_auth=context.query_auth,
        problems=tuple(problems),
    )


def _entry(client: ConnectClient, by_protocol: Mapping[str, ConnectEndpoint]) -> ClientEntry:
    reasons: list[str] = []
    for protocol in client.protocols:
        endpoint = by_protocol.get(protocol)
        if endpoint is None:
            continue
        try:
            return ClientEntry(client, recipe=client.render(endpoint, by_protocol))
        except RecipeUnavailable as exc:
            reasons.append(str(exc))
    if not reasons:
        wanted = " or ".join(_PROTOCOL_TITLES.get(item, item) for item in client.protocols)
        reasons.append(f"this stack has no {wanted}")
    return ClientEntry(client, unavailable="; ".join(reasons))


# SQL first: it is what most tools use. Storage last: it only backs a catalogue.
_PROTOCOL_ORDER = {"trino": 0, "iceberg_rest": 1, "ducklake": 2, "s3": 3}


_PROTOCOL_TITLES = {
    "trino": "Trino SQL endpoint",
    "iceberg_rest": "Iceberg REST catalogue",
    "ducklake": "DuckLake catalogue",
    "s3": "object store",
}


def connect_plan(project_root: Path | str, *, show_paths_relative: bool = False) -> ConnectPlan:
    """The plan for the project at ``project_root``, from installed capabilities.

    ``show_paths_relative`` is for a caller whose paths the reader does not
    share (the API, in its container).
    """
    context = load_context(Path(project_root), show_paths_relative=show_paths_relative)
    return build_plan(context, endpoint_providers(), known_clients())
