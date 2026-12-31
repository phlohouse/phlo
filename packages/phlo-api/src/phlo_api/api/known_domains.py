"""Where the project's tables belong, to place metrics, reports and data products."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from fastapi import Request
from phlo.domains import Placed, domains, same_domain
from phlo.project_layout import folder_of

from phlo_api.errors import BackendUnavailableError, BadGatewayError
from phlo_api.v1_contract import Environment


def shared_by(domains: Iterable[str | None]) -> str | None:
    """The one domain that all of them name, or None."""
    found = set(domains)
    return found.pop() if len(found) == 1 else None


@dataclass(frozen=True)
class KnownDomains:
    """Where the project's tables belong, to place what is made from them."""

    by_asset: Mapping[str, str] = field(default_factory=dict)
    by_table: Mapping[str, str] = field(default_factory=dict)

    def of_tables(self, tables: Iterable[str]) -> str | None:
        """The domain that all these tables are in, each by ``schema.table`` or its asset."""
        return shared_by(
            self.by_table.get(".".join(table.lower().split(".")[-2:])) or self.by_asset.get(table)
            for table in tables
        )

    def of_file(self, path: str, tables: Iterable[str]) -> str | None:
        """The domain whose folder a file is in, or else that of the tables that it reads."""
        folder = folder_of(path)
        placed = domains([Placed(key=path, folder=folder)]).get(path)
        if placed is None:
            return self.of_tables(tables)
        # As people write it, where they do.
        return next((name for name in self.by_asset.values() if same_domain(name, placed)), placed)


async def known_domains(request: Request, env: Environment) -> KnownDomains:
    """The domains of the project's assets, or none while the orchestrator does not answer."""
    from phlo_api.api import v1_assets  # It reads metrics, which are placed by this.

    reading = Request({**request.scope, "method": "GET", "query_string": f"env={env}".encode()})
    try:
        nodes = await v1_assets._asset_nodes(reading, env)
    except (BackendUnavailableError, BadGatewayError):
        return KnownDomains()
    placed = [(node, node[v1_assets._DOMAIN]) for node in nodes if node[v1_assets._DOMAIN]]
    return KnownDomains(
        by_asset={
            "/".join(v1_assets._key_path(node.get("assetKey"))): domain for node, domain in placed
        },
        by_table={
            relation.lower(): domain
            for node, domain in placed
            if (relation := v1_assets._declared_relation(node.get("metadataEntries") or []))
        },
    )
