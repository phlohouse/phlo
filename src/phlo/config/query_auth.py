"""Opt-in sign-in for the stack's query engines: runtime settings.

Off unless ``phlo.yaml`` sets ``query_auth: {enabled: true}`` (``phlo services
init --query-auth`` records it, together with TLS, because passwords must not
cross the network in clear text). Generation turns that into
``PHLO_QUERY_AUTH=true`` in the project environment. A query engine that can
check passwords then accepts only the identities the stack's services declare,
each with its own generated password and access (see
``phlo.plugins.compose.query_auth``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from phlo.config.env import load_project_env

if TYPE_CHECKING:
    from collections.abc import Mapping

QUERY_AUTH_ENV = "PHLO_QUERY_AUTH"

_TRUE = {"1", "true", "yes", "on"}


def project_query_auth_enabled(config: Mapping[str, object] | None) -> bool:
    """Return whether a loaded ``phlo.yaml`` mapping turns query engine sign-in on."""
    block: object = (config or {}).get("query_auth")
    if isinstance(block, dict):
        return dict(block).get("enabled") is True
    return False


def query_auth_enabled(env: Mapping[str, str] | None = None) -> bool:
    """Return whether the project (or the given environment) runs with query sign-in on."""
    values = env if env is not None else load_project_env()
    return str(values.get(QUERY_AUTH_ENV, "")).strip().lower() in _TRUE
