"""Dagster as an event source for the environment feed.

Registers the ``event_source`` capability so ``/v1/events`` and the service
snapshots can observe Dagster runs and code locations without the API naming
Dagster. Loaded through the ``phlo.plugins.resources`` entry point.
"""

from __future__ import annotations

from contextlib import suppress
from typing import Any

import httpx
from phlo.capabilities import (
    CapabilitySupport,
    EventSourceInvalid,
    EventSourceSpec,
)
from phlo.capabilities.events import EventSourceUnavailable
from phlo.config.env import project_env_value
from phlo.config.network import resolve_url
from phlo.logging import get_bound_correlation_context
from phlo.plugins.base import PluginMetadata, ResourceProviderPlugin
from phlo.security.mode import requires_http_authorization
from phlo.security.service_identity import (
    build_scoped_service_headers,
    build_service_headers,
    load_service_identity_credentials,
)

DEFAULT_DAGSTER_URL = "http://dagster:3000/graphql"

_LOCATION_QUERY = """query Locations {
  repositoriesOrError {
    __typename
    ... on RepositoryConnection { nodes { location { name } } }
  }
}"""
_RUN_QUERY = """query RecentRuns($filter: RunsFilter!) {
  runsOrError(limit: 100, filter: $filter) {
    __typename
    ... on Runs {
      results { runId status tags { key value } repositoryOrigin { repositoryLocationName } }
    }
  }
}"""
_RUN_LIMIT = 100


def dagster_graphql_url() -> str:
    """Resolve the Dagster GraphQL URL from the project environment or default."""
    env_url = project_env_value("DAGSTER_GRAPHQL_URL")
    return resolve_url(env_url or DEFAULT_DAGSTER_URL, port_env_var="DAGSTER_PORT")


def _headers() -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    correlation_id = get_bound_correlation_context().request_id
    if requires_http_authorization():
        # Production control-plane calls must carry a verified workload
        # identity; missing credentials fail before any HTTP request is made.
        headers.update(
            build_scoped_service_headers(
                "phlo-api",
                audience="phlo-dagster",
                scp=("dagster:control",),
                credentials=load_service_identity_credentials(),
                initiator=None,
                correlation_id=correlation_id,
            )
        )
    else:
        # Service identity is best-effort in development.
        with suppress(RuntimeError):
            headers.update(build_service_headers("phlo-api", correlation_id=correlation_id))
    return headers


async def _query(query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                dagster_graphql_url(),
                json={"query": query, "variables": variables or {}},
                headers=_headers(),
                timeout=10.0,
            )
            response.raise_for_status()
            return response.json()
    except (httpx.HTTPError, OSError, RuntimeError, ValueError) as exc:
        raise EventSourceUnavailable("Dagster is unavailable.") from exc


def _field(payload: Any, field: str, typename: str) -> dict[str, Any]:
    if not isinstance(payload, dict) or payload.get("errors"):
        raise EventSourceInvalid("Dagster returned an invalid response.")
    data = payload.get("data")
    value = data.get(field) if isinstance(data, dict) else None
    if not isinstance(value, dict) or value.get("__typename") != typename:
        raise EventSourceInvalid("Dagster returned an invalid response.")
    return value


class DagsterEventSource:
    """Lists Dagster code locations and recent runs in the shared run-row shape."""

    async def locations(self) -> set[str]:
        value = _field(await _query(_LOCATION_QUERY), "repositoriesOrError", "RepositoryConnection")
        nodes = value.get("nodes")
        if not isinstance(nodes, list) or any(
            not isinstance(node, dict)
            or not isinstance(node.get("location"), dict)
            or not isinstance(node["location"].get("name"), str)
            for node in nodes
        ):
            raise EventSourceInvalid("Dagster returned an invalid location list.")
        return {node["location"]["name"] for node in nodes}

    async def list_runs(self, limit: int) -> list[dict[str, Any]]:
        if limit != _RUN_LIMIT:
            raise ValueError(f"Dagster run listing is fixed at {_RUN_LIMIT} rows.")
        value = _field(
            await _query(_RUN_QUERY, {"filter": {}}),
            "runsOrError",
            "Runs",
        )
        rows = value.get("results")
        if not isinstance(rows, list) or len(rows) > limit:
            raise EventSourceInvalid("Dagster returned an invalid run list.")
        return rows


class DagsterEventSourceProvider(ResourceProviderPlugin):
    """Declare Dagster as the ``dagster`` event source."""

    @property
    def metadata(self) -> PluginMetadata:
        return PluginMetadata(
            name="dagster-events",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Dagster run and code-location events for the environment feed",
        )

    def get_resources(self) -> list:
        return []

    def get_event_sources(self) -> list[EventSourceSpec]:
        from phlo.orchestrators.selection import active_orchestrator_name

        # Only while Dagster runs the project: a workspace with another
        # orchestrator installed beside it must not wait on Dagster.
        # ast-grep-ignore: no-tool-name-check, reason: the package asks about itself
        if active_orchestrator_name() != "dagster":
            return []
        return [
            EventSourceSpec(
                name="dagster",
                provider=DagsterEventSource(),
                metadata={"service_id": "dagster"},
                support=CapabilitySupport(),
            )
        ]
