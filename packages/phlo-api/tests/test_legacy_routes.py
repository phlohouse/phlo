"""Unversioned route families: served under /api/v1 only since 0.20.0."""

from __future__ import annotations

from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from phlo_api import legacy_routes
from phlo_api.main import app
from phlo_api.route_table import app_routes


def _routes() -> dict[tuple[str, str], APIRoute]:
    return {
        (method, entry.path): entry.route
        for entry in app_routes(app)
        if isinstance(entry.route, APIRoute)
        for method in entry.methods
    }


def test_no_unversioned_route_is_mounted() -> None:
    mounted = [
        f"{method} {path}"
        for method, path in _routes()
        if legacy_routes.legacy_family_for_path(path) is not None
    ]
    assert mounted == []


def test_every_moved_route_has_a_live_v1_successor_with_a_v1_operation_name() -> None:
    routes = _routes()
    assert legacy_routes.MOVED_ROUTES
    for old, new in legacy_routes.MOVED_ROUTES.items():
        method, path = new.split(" ", 1)
        old_path = old.split(" ", 1)[1]
        family = legacy_routes.legacy_family_for_path(old_path)
        assert family is not None, old
        assert path == family.successor + old_path[len(family.prefix) :], old
        successor = routes[(method, path)]
        assert not successor.deprecated
        assert successor.name.startswith("v1_")
    families = {
        legacy_routes.legacy_family_for_path(old.split(" ", 1)[1])
        for old in legacy_routes.MOVED_ROUTES
    }
    assert families == set(legacy_routes.LEGACY_FAMILIES)


def test_removed_paths_are_not_found() -> None:
    client = TestClient(app)
    for path in ("/api/plugins", "/api/config", "/api/loki/labels", "/api/services"):
        assert client.get(path).status_code == 404, path


def test_v1_homes_always_require_identity() -> None:
    response = TestClient(app).get("/api/v1/plugins")
    assert response.status_code == 401
    assert "deprecation" not in response.headers


def test_family_prefixes_do_not_match_longer_names() -> None:
    assert legacy_routes.legacy_family_for_path("/api/configs") is None
    assert legacy_routes.legacy_family_for_path("/api/v1/config") is None
    assert legacy_routes.legacy_family_for_path("/health") is None


def test_moving_routes_leaves_the_shared_routers_whole() -> None:
    """Routers are module objects other apps include too; only the app changes."""
    from fastapi import APIRouter, FastAPI

    legacy = APIRouter()
    mixed = APIRouter()

    @legacy.get("/runs/{run_id}")
    def legacy_run(run_id: str) -> dict[str, str]:
        return {"run": run_id}

    @mixed.get("/api/loki/labels")
    def legacy_labels() -> list[str]:
        return []

    @mixed.get("/health/extra")
    def kept() -> dict[str, bool]:
        return {"ok": True}

    built = FastAPI()
    built.include_router(legacy, prefix="/api/loki")
    built.include_router(mixed)
    legacy_routes.move_to_v1(built)

    assert len(legacy.routes) == 1
    assert len(mixed.routes) == 2
    client = TestClient(built)
    assert client.get("/api/v1/logs/runs/r1").json() == {"run": "r1"}
    assert client.get("/api/loki/runs/r1").status_code == 404
    assert client.get("/api/loki/labels").status_code == 404
    assert client.get("/health/extra").json() == {"ok": True}

    other = FastAPI()
    other.include_router(legacy, prefix="/elsewhere")
    assert TestClient(other).get("/elsewhere/runs/r2").json() == {"run": "r2"}
