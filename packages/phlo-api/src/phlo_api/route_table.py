"""The API's routes as one flat table, whichever way FastAPI includes routers.

FastAPI 0.137+ includes routers lazily: ``app.routes`` holds one entry per
included router, with the router and its prefix, instead of a copy of each
route. Route inventories, the security manifest and the /api/v1 move need every
route with its full path, so they walk the table here.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class FlatRoute:
    """One mounted route: its full path, the route object and the router holding it."""

    path: str
    route: Any
    prefix: str
    owner: Any

    @property
    def name(self) -> str | None:
        return getattr(self.route, "name", None)

    @property
    def methods(self) -> set[str]:
        return set(getattr(self.route, "methods", None) or ())

    @property
    def endpoint(self) -> Any:
        return getattr(self.route, "endpoint", None)


def flat_routes(routes: Iterable[Any], prefix: str = "", owner: Any = None) -> list[FlatRoute]:
    """Every route under ``routes``, descending into lazily included routers."""
    found: list[FlatRoute] = []
    for route in routes:
        included = getattr(route, "original_router", None)
        include_prefix = getattr(getattr(route, "include_context", None), "prefix", None)
        if included is not None and isinstance(include_prefix, str):
            found.extend(flat_routes(included.routes, prefix + include_prefix, included))
            continue
        path = getattr(route, "path", None)
        if isinstance(path, str):
            found.append(FlatRoute(path=prefix + path, route=route, prefix=prefix, owner=owner))
    return found


def app_routes(app: Any) -> list[FlatRoute]:
    """Every route the application serves."""
    return flat_routes(app.router.routes, owner=app.router)
