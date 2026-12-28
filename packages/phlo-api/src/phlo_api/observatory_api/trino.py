"""Helpers for executing queries against Trino via its HTTP API."""

from __future__ import annotations

from typing import Any

from phlo.application.discovery import discover_capabilities
from phlo.capabilities import resolve_capability
from phlo.config.env import project_env_value
from phlo.config.network import resolve_url
from phlo.logging import get_logger

logger = get_logger(__name__)

_DEFAULT_QUERY_ENGINE_ENV = "PHLO_QUERY_ENGINE"
_DEFAULT_TRINO_CAPABILITY_NAME = "trino"
_QUERY_ENGINE_URL_ENV = "PHLO_QUERY_ENGINE_URL"


def quote_identifier(identifier: str) -> str:
    """Quote an SQL identifier safely for Trino.

    Raises: ValueError if identifier is empty or contains NUL bytes.
    """
    if not identifier:
        raise ValueError("Identifier cannot be empty")
    if "\x00" in identifier:
        raise ValueError("Identifier cannot contain NUL bytes")
    escaped = identifier.replace('"', '""')
    return f'"{escaped}"'


def _resolve_query_engine() -> Any | None:
    """Resolve the query engine capability, returning None when none is available."""
    discover_capabilities()
    return resolve_capability(
        "query_engine",
        project_env_value(_DEFAULT_QUERY_ENGINE_ENV) or _DEFAULT_TRINO_CAPABILITY_NAME,
    )


def resolve_trino_url() -> str:
    """Resolve the query-engine URL from environment or capability metadata.

    Raises: RuntimeError when no query-engine URL is configured.
    """
    env_url = project_env_value(_QUERY_ENGINE_URL_ENV) or project_env_value("TRINO_URL")
    if env_url:
        return resolve_url(env_url, port_env_var="TRINO_PORT")

    resolution = _resolve_query_engine()
    if resolution is not None:
        for key in ("url", "http_url", "endpoint"):
            value = resolution.metadata.get(key)
            if isinstance(value, str) and value:
                return resolve_url(value, port_env_var="TRINO_PORT")

        host = resolution.metadata.get("host")
        port = resolution.metadata.get("port")
        scheme = (
            resolution.metadata.get("scheme") or resolution.metadata.get("http_scheme") or "http"
        )
        if isinstance(host, str) and host and port is not None:
            return resolve_url(f"{scheme}://{host}:{port}", port_env_var="TRINO_PORT")

    raise RuntimeError(
        "No query-engine URL is configured. Set PHLO_QUERY_ENGINE_URL or TRINO_URL, "
        "or expose query_engine capability metadata with host/port or a URL."
    )
