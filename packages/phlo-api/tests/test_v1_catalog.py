"""Tests for the /api/v1/catalog reverse proxy in phlo-api."""

from __future__ import annotations

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from phlo_api.api import v1_catalog


def _build_client() -> TestClient:
    app = FastAPI()
    app.include_router(v1_catalog.router, prefix="/api/v1")
    return TestClient(app)


def test_catalog_status_unconfigured_returns_disabled(monkeypatch) -> None:
    monkeypatch.delenv("PHLO_CATALOG_URL", raising=False)
    client = _build_client()
    resp = client.get("/api/v1/catalog/status")
    assert resp.status_code == 200
    assert resp.json()["enabled"] is False
    assert resp.json()["status"] == "unconfigured"


def test_catalog_proxy_returns_503_when_unconfigured(monkeypatch) -> None:
    monkeypatch.delenv("PHLO_CATALOG_URL", raising=False)
    client = _build_client()
    resp = client.get("/api/v1/catalog/assets?q=orders")
    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "catalog_unavailable"


def test_catalog_proxy_forwards_bearer_query_and_body(monkeypatch) -> None:
    monkeypatch.setenv("PHLO_CATALOG_URL", "http://catalog.internal:8085")
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        if request.url.path == "/healthz":
            return httpx.Response(200, json={"status": "ok", "service": "phlo-catalog"})
        if request.method == "GET" and request.url.path == "/api/v1/catalog/assets":
            return httpx.Response(200, json={"total": 1, "items": [{"name": "orders"}]})
        if request.method == "PATCH":
            return httpx.Response(200, json={"description": "Human edit"})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(
        v1_catalog,
        "_async_client",
        lambda timeout=15.0: httpx.AsyncClient(transport=transport, timeout=timeout),
    )

    client = _build_client()

    # Status check
    status_resp = client.get("/api/v1/catalog/status")
    assert status_resp.status_code == 200
    assert status_resp.json()["enabled"] is True
    assert status_resp.json()["status"] == "ok"

    # GET proxy with query + bearer token (and no spoofed proxy headers)
    read_resp = client.get(
        "/api/v1/catalog/assets?q=orders&facets=kind:table",
        headers={"Authorization": "Bearer test-jwt-123"},
    )
    assert read_resp.status_code == 200
    assert read_resp.json()["total"] == 1
    read_req = captured[1]
    assert (
        str(read_req.url)
        == "http://catalog.internal:8085/api/v1/catalog/assets?q=orders&facets=kind:table"
    )
    assert read_req.headers["authorization"] == "Bearer test-jwt-123"
    assert "x-phlo-user" not in read_req.headers

    # PATCH proxy
    patch_resp = client.patch(
        "/api/v1/catalog/assets/0193a2c0-7f00-7000-8000-000000000001",
        headers={"Authorization": "Bearer dev-jwt"},
        json={"description": "Human edit"},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["description"] == "Human edit"
    assert captured[2].headers["authorization"] == "Bearer dev-jwt"


def test_catalog_proxy_refuses_dot_segments(monkeypatch) -> None:
    monkeypatch.setenv("PHLO_CATALOG_URL", "http://catalog.internal:8085")
    calls: list[httpx.Request] = []
    transport = httpx.MockTransport(lambda request: calls.append(request) or httpx.Response(200))
    monkeypatch.setattr(
        v1_catalog,
        "_async_client",
        lambda timeout=15.0: httpx.AsyncClient(transport=transport, timeout=timeout),
    )
    client = _build_client()
    for path in ("/api/v1/catalog/tags/%2E%2E/%2E%2E/healthz", "/api/v1/catalog/assets/..%2Fx"):
        resp = client.get(path)
        assert resp.status_code == 400, path
        assert resp.json()["error"]["code"] == "invalid_catalog_path"
    assert calls == []
