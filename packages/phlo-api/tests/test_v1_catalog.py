"""Tests for the /api/v1/catalog reverse proxy in phlo-api."""

from __future__ import annotations

import httpx
import jwt
from fastapi import FastAPI
from fastapi.testclient import TestClient

from phlo.capabilities.interfaces import AuthPrincipal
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


_KEY = "k" * 40


def _capture(monkeypatch) -> list[httpx.Request]:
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
    return captured


def test_catalog_proxy_signs_the_caller_and_never_forwards_their_token(monkeypatch) -> None:
    monkeypatch.setenv("PHLO_CATALOG_URL", "http://catalog.internal:8085")
    monkeypatch.setenv("PHLO_CATALOG_PROXY_KEY", _KEY)
    monkeypatch.setattr(
        v1_catalog,
        "get_request_principal",
        lambda request: AuthPrincipal(
            subject="u-1", principal_type="user", email="ana@example.org"
        ),
    )
    captured = _capture(monkeypatch)
    client = _build_client()

    status_resp = client.get("/api/v1/catalog/status")
    assert status_resp.json()["enabled"] is True
    assert status_resp.json()["status"] == "ok"

    read_resp = client.get(
        "/api/v1/catalog/assets?q=orders&facets=kind:table",
        headers={"Authorization": "Bearer caller-jwt", "X-Phlo-User": "spoof"},
    )
    assert read_resp.status_code == 200
    assert read_resp.json()["total"] == 1
    read_req = captured[1]
    assert (
        str(read_req.url)
        == "http://catalog.internal:8085/api/v1/catalog/assets?q=orders&facets=kind:table"
    )
    assert "x-phlo-user" not in read_req.headers
    scheme, token = read_req.headers["authorization"].split(" ", 1)
    assert scheme == "Bearer" and token != "caller-jwt"
    claims = jwt.decode(
        token, _KEY, algorithms=["HS256"], audience="phlo-catalog", issuer="phlo-api"
    )
    assert claims["sub"] == "ana@example.org"
    assert claims["actions"] == ["catalog.read"]
    assert claims["exp"] - claims["iat"] <= 60

    patch_resp = client.patch(
        "/api/v1/catalog/assets/0193a2c0-7f00-7000-8000-000000000001",
        headers={"Authorization": "Bearer caller-jwt"},
        json={"description": "Human edit"},
    )
    assert patch_resp.status_code == 200
    token = captured[2].headers["authorization"].split(" ", 1)[1]
    claims = jwt.decode(
        token, _KEY, algorithms=["HS256"], audience="phlo-catalog", issuer="phlo-api"
    )
    assert claims["actions"] == ["catalog.edit"]


def test_catalog_proxy_without_a_key_sends_no_credentials(monkeypatch) -> None:
    monkeypatch.setenv("PHLO_CATALOG_URL", "http://catalog.internal:8085")
    monkeypatch.delenv("PHLO_CATALOG_PROXY_KEY", raising=False)
    monkeypatch.delenv("PHLO_CATALOG_PROXY_KEY_FILE", raising=False)
    captured = _capture(monkeypatch)
    resp = _build_client().get(
        "/api/v1/catalog/assets", headers={"Authorization": "Bearer caller-jwt"}
    )
    assert resp.status_code == 200
    assert "authorization" not in captured[0].headers


def test_catalog_proxy_key_file_wins_and_short_keys_are_ignored(monkeypatch, tmp_path) -> None:
    from phlo_api.settings import ApiDeploymentSettings

    key_file = tmp_path / "key"
    key_file.write_text(_KEY + "\n", encoding="utf-8")
    monkeypatch.setenv("PHLO_CATALOG_PROXY_KEY", "short")
    assert ApiDeploymentSettings().catalog_proxy_key() is None
    monkeypatch.setenv("PHLO_CATALOG_PROXY_KEY_FILE", str(key_file))
    assert ApiDeploymentSettings().catalog_proxy_key() == _KEY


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
