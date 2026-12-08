"""Unversioned route families: served under /api/v1, deprecated where they were."""

from __future__ import annotations

from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from phlo_api import legacy_routes
from phlo_api.main import app


def _routes() -> dict[tuple[str, str], APIRoute]:
    return {
        (method, route.path): route
        for route in app.routes
        if isinstance(route, APIRoute)
        for method in route.methods
    }


def test_every_unversioned_route_has_a_live_v1_successor_with_a_v1_operation_name() -> None:
    routes = _routes()
    checked = 0
    for (method, path), route in routes.items():
        family = legacy_routes.legacy_family_for_path(path)
        if family is None:
            continue
        assert route.deprecated, f"{method} {path} must be deprecated in OpenAPI"
        if family.successor is None:
            continue
        successor = routes[(method, family.successor + path[len(family.prefix) :])]
        assert not successor.deprecated
        assert successor.name.startswith("v1_")
        checked += 1
    assert checked == 39


def test_unregulated_legacy_responses_say_they_are_deprecated_and_where_to_go(monkeypatch) -> None:
    uses: list[tuple[str, str]] = []
    monkeypatch.setattr(
        legacy_routes,
        "record_deprecated_use",
        lambda subject, *, surface: uses.append((subject, surface)),
    )
    response = TestClient(app).get("/api/plugins")

    assert response.status_code == 200
    assert response.headers["deprecation"].startswith("@")
    assert response.headers["phlo-removed-in"] == "0.21.0"
    assert response.headers["link"] == '</api/v1/plugins>; rel="successor-version"'
    assert uses == [("/api/plugins", "http")]


def test_the_successor_keeps_the_rest_of_the_path() -> None:
    family = legacy_routes.legacy_family_for_path("/api/loki/runs/abc/stream")
    assert family is not None
    headers = legacy_routes.deprecation_headers(family, "/api/loki/runs/abc/stream")
    assert headers["Link"] == '</api/v1/logs/runs/abc/stream>; rel="successor-version"'


def test_v1_aliases_always_require_identity() -> None:
    response = TestClient(app).get("/api/v1/plugins")
    assert response.status_code == 401
    assert "deprecation" not in response.headers


def test_family_prefixes_do_not_match_longer_names() -> None:
    assert legacy_routes.legacy_family_for_path("/api/configs") is None
    assert legacy_routes.legacy_family_for_path("/api/v1/config") is None
    assert legacy_routes.legacy_family_for_path("/health") is None


def test_observatory_routes_point_at_the_replacement_table() -> None:
    family = legacy_routes.legacy_family_for_path("/api/observatory/assets")
    assert family is not None and family.removed_in == "0.20.0"
    assert "legacy-route-replacements" in legacy_routes.deprecation_headers(family, "/x")["Link"]
