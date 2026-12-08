"""Unversioned HTTP route families, their /api/v1 homes and their deprecation.

Every capability phlo-api serves lives under ``/api/v1`` (ADR 0053 decision
2). The families below grew up beside it without a version. Each is now also
served at its ``/api/v1`` path, under the v1 contract: identity is always
required and errors use the v1 envelope. The unversioned path keeps working
until ``REMOVED_IN``, marked deprecated in OpenAPI, and every response from it
carries the RFC 9745 ``Deprecation`` header, a ``Link`` to its successor and the
removal release. Each use is counted as ``phlo.legacy.<family>.uses``.

``/api/observatory`` has no alias: ADR 0053 decision 3 removes it in 0.20.0
and the HTTP API reference lists each route's replacement.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, Request
from fastapi.routing import APIRoute
from phlo.deprecation import record_deprecated_use

__all__ = [
    "LEGACY_FAMILIES",
    "LegacyFamily",
    "deprecation_headers",
    "install_deprecation_headers",
    "install_v1_aliases",
    "legacy_family_for_path",
]

REMOVED_IN = "0.21.0"
DEPRECATED_AT = datetime(2026, 12, 8, tzinfo=UTC)
"""When the unversioned families were deprecated (RFC 9745 wants a moment)."""

OBSERVATORY_REMOVED_IN = "0.20.0"
OBSERVATORY_DEPRECATED_AT = datetime(2026, 10, 31, tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class LegacyFamily:
    """One unversioned route family and the /api/v1 prefix that replaces it."""

    prefix: str
    successor: str | None
    removed_in: str = REMOVED_IN
    deprecated_at: datetime = DEPRECATED_AT


LEGACY_FAMILIES: tuple[LegacyFamily, ...] = (
    LegacyFamily("/api/authoring", "/api/v1/authoring"),
    LegacyFamily("/api/backends", "/api/v1/backends"),
    LegacyFamily("/api/config", "/api/v1/config"),
    LegacyFamily("/api/continuity", "/api/v1/continuity"),
    LegacyFamily("/api/contracts", "/api/v1/contracts"),
    LegacyFamily("/api/loki", "/api/v1/logs"),
    LegacyFamily("/api/maintenance", "/api/v1/maintenance"),
    LegacyFamily("/api/observability", "/api/v1/observability"),
    LegacyFamily("/api/plugins", "/api/v1/plugins"),
    LegacyFamily("/api/registry", "/api/v1/plugin-registry"),
    LegacyFamily("/api/services", "/api/v1/service-definitions"),
    LegacyFamily(
        "/api/observatory",
        None,
        removed_in=OBSERVATORY_REMOVED_IN,
        deprecated_at=OBSERVATORY_DEPRECATED_AT,
    ),
)


def legacy_family_for_path(path: str) -> LegacyFamily | None:
    """Return the deprecated family a request path belongs to, if any."""
    for family in LEGACY_FAMILIES:
        if path == family.prefix or path.startswith(family.prefix + "/"):
            return family
    return None


def deprecation_headers(family: LegacyFamily, path: str) -> dict[str, str]:
    """Return the headers that tell a client the route is going and where to."""
    headers = {
        "Deprecation": f"@{int(family.deprecated_at.timestamp())}",
        "Phlo-Removed-In": family.removed_in,
    }
    if family.successor is not None:
        successor = family.successor + path[len(family.prefix) :]
        headers["Link"] = f'<{successor}>; rel="successor-version"'
    else:
        headers["Link"] = (
            '</docs/reference/http-api.md#legacy-route-replacements>; rel="deprecation"'
        )
    return headers


def _alias(app: FastAPI, route: APIRoute, path: str, methods: set[str]) -> None:
    app.router.add_api_route(
        path,
        route.endpoint,
        response_model=route.response_model,
        status_code=route.status_code,
        tags=route.tags,
        dependencies=route.dependencies,
        summary=route.summary,
        description=route.description,
        response_description=route.response_description,
        responses=route.responses,
        methods=methods,
        response_model_exclude_none=route.response_model_exclude_none,
        include_in_schema=route.include_in_schema,
        response_class=route.response_class,
        name=f"v1_{route.name}",
        openapi_extra=route.openapi_extra,
    )


def install_v1_aliases(app: FastAPI) -> list[str]:
    """Serve each legacy route at its /api/v1 path and mark the legacy path deprecated.

    A method and path that /api/v1 already serves with its own implementation
    keeps it: that route is the replacement. Returns the added ``METHOD path``
    pairs. Call once, after every router is registered.
    """
    routes = [route for route in app.routes if isinstance(route, APIRoute)]
    served = {(method, route.path) for route in routes for method in route.methods}
    added: list[str] = []
    for route in routes:
        family = legacy_family_for_path(route.path)
        if family is None:
            continue
        route.deprecated = True
        if family.successor is None:
            continue
        path = family.successor + route.path[len(family.prefix) :]
        methods = {method for method in route.methods if (method, path) not in served}
        if methods:
            _alias(app, route, path, methods)
            served.update((method, path) for method in methods)
            added.extend(f"{method} {path}" for method in sorted(methods))
    app.openapi_schema = None
    return added


def install_deprecation_headers(app: FastAPI) -> None:
    """Add the deprecation headers to legacy responses and count each use."""

    @app.middleware("http")
    async def _legacy_route_deprecation(request: Request, call_next: Any) -> Any:
        family = legacy_family_for_path(request.url.path)
        response = await call_next(request)
        if family is not None:
            for name, value in deprecation_headers(family, request.url.path).items():
                response.headers.setdefault(name, value)
            record_deprecated_use(family.prefix, surface="http")
        return response
