"""Unversioned HTTP route families and their /api/v1 homes.

Every capability phlo-api serves lives under ``/api/v1`` (ADR 0053 decision
2). The families below grew up beside it without a version. Their routers are
still written against the unversioned prefix, and ``move_to_v1`` serves each
route at its ``/api/v1`` path, under the v1 contract (identity is always
required and errors use the v1 envelope), then unmounts the unversioned path.
The unversioned paths were removed in 0.20.0 without a deprecation release:
phlo had no users outside the maintainer (maintainer decision, 2026-12-08).

``/api/observatory`` was removed in 0.20.0 as well (ADR 0053 decision 3); the
HTTP API reference lists each removed route's replacement.
"""

from __future__ import annotations

from typing import Any

from dataclasses import dataclass

from fastapi import FastAPI
from fastapi.routing import APIRoute

from phlo_api.route_table import app_routes

__all__ = [
    "LEGACY_FAMILIES",
    "MOVED_ROUTES",
    "LegacyFamily",
    "legacy_family_for_path",
    "move_to_v1",
]

REMOVED_IN = "0.20.0"


@dataclass(frozen=True, slots=True)
class LegacyFamily:
    """One unversioned route family and the /api/v1 prefix that replaces it."""

    prefix: str
    successor: str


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
)

# ``METHOD old-path`` -> ``METHOD /api/v1 path``, filled by ``move_to_v1`` for
# the HTTP API reference's replacement table.
MOVED_ROUTES: dict[str, str] = {}


def legacy_family_for_path(path: str) -> LegacyFamily | None:
    """Return the unversioned family a request path belongs to, if any."""
    for family in LEGACY_FAMILIES:
        if path == family.prefix or path.startswith(family.prefix + "/"):
            return family
    return None


def _serve_at(app: FastAPI, route: APIRoute, path: str, methods: set[str]) -> None:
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


def move_to_v1(app: FastAPI) -> list[str]:
    """Serve each unversioned route at its /api/v1 path and unmount the old path.

    A method and path that /api/v1 already serves with its own implementation
    keeps it: that route is the replacement. Returns the added ``METHOD path``
    pairs. Call once, after every router is registered.
    """
    routes = [entry for entry in app_routes(app) if isinstance(entry.route, APIRoute)]
    served = {(method, entry.path) for entry in routes for method in entry.methods}
    added: list[str] = []
    moved: dict[int, tuple[Any, list[APIRoute]]] = {}
    for entry in routes:
        full_path, route, owner = entry.path, entry.route, entry.owner
        family = legacy_family_for_path(full_path)
        if family is None:
            continue
        moved.setdefault(id(owner), (owner, []))[1].append(route)
        path = family.successor + full_path[len(family.prefix) :]
        for method in sorted(route.methods):
            MOVED_ROUTES[f"{method} {full_path}"] = f"{method} {path}"
        methods = {method for method in route.methods if (method, path) not in served}
        if methods:
            _serve_at(app, route, path, methods)
            served.update((method, path) for method in methods)
            added.extend(f"{method} {path}" for method in sorted(methods))
    for owner, owned in moved.values():
        owner.routes[:] = [route for route in owner.routes if route not in owned]
        # Lazily included routers cache their routes by version.
        mark_changed = getattr(owner, "_mark_routes_changed", None)
        if callable(mark_changed):
            mark_changed()
    app.openapi_schema = None
    return added
