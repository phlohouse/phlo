"""Connect tools outside the stack (BI tools, SQL clients, engines) to a phlo lakehouse.

``phlo connect`` and the Observatory Connect page both ask :func:`connect_plan`
for the project's endpoints and, for each known tool, the recipe for the first
endpoint it can use. Endpoints come from ``connect_endpoint`` capabilities, so
core names no service; tools come from :data:`phlo.connect.clients.BUILTIN_CLIENTS`
and ``connect_client`` capabilities.

Read-only access is opt-in: ``connect: {reader: true}`` in phlo.yaml, on a
stack with query sign-in (``query_auth``), gives the query engines a
``phlo-reader`` identity with a generated password. See ADR 0118.
"""

from __future__ import annotations

from phlo.connect.context import ConnectContext, load_context, reader_requested
from phlo.connect.model import (
    ClientRecipe,
    ClientRoute,
    ConnectClient,
    ConnectCredential,
    ConnectEndpoint,
    ConnectEndpointProvider,
    RecipeField,
    RecipeUnavailable,
    fill_secrets,
    secret_names,
    secret_ref,
)
from phlo.connect.plan import (
    CATALOG_SETTING,
    READER_SETTING,
    READER_USER,
    ClientEntry,
    ConnectPlan,
    build_plan,
    connect_plan,
    endpoint_providers,
    known_clients,
)

__all__ = [
    "READER_SETTING",
    "CATALOG_SETTING",
    "READER_USER",
    "ClientEntry",
    "ClientRecipe",
    "ClientRoute",
    "ConnectClient",
    "ConnectContext",
    "ConnectCredential",
    "ConnectEndpoint",
    "ConnectEndpointProvider",
    "ConnectPlan",
    "RecipeField",
    "RecipeUnavailable",
    "build_plan",
    "connect_plan",
    "endpoint_providers",
    "fill_secrets",
    "known_clients",
    "load_context",
    "reader_requested",
    "secret_names",
    "secret_ref",
]
