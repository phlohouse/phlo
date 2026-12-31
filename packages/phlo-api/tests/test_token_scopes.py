"""Tokens go no further than their scopes, on every route."""

from __future__ import annotations

import inspect
import json
import re

import pytest
from security_test_support import authenticated_client

from phlo_api import security_manifest
from phlo_api.api import authentication
from phlo_api.main import app
from phlo_api.public_config import public_config
from phlo_api.security_manifest import HTTP_ROUTE_KEY_MANIFEST, _http_routes, needed_scope

_WRITES = {"POST", "PUT", "PATCH", "DELETE"}


@pytest.fixture
def tokens(monkeypatch, tmp_path):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv("PHLO_AUTHORIZATION_MODE", "required")
    monkeypatch.setenv(
        "PHLO_V1_ENVIRONMENTS", '{"prod":{"dagster_location":"jobs","nessie_ref":"main"}}'
    )
    monkeypatch.setenv(
        "PHLO_API_TOKENS",
        json.dumps(
            {
                "looks": {"subject": "agent:looks", "scopes": ["lakehouse:read"]},
                "writes": {"subject": "agent:writes", "scopes": ["project:write"]},
                "nothing": {"subject": "agent:nothing", "scopes": ["project:rubbish"]},
            }
        ),
    )
    # Nobody signed in: only the token counts.
    client = authenticated_client("viewer")
    client.headers.pop("X-Test-Principal")
    return client


def test_a_token_of_the_project_signs_in_by_itself(tokens) -> None:
    me = tokens.get("/api/v1/me", headers={"Authorization": "Bearer looks"})
    assert me.status_code == 200, me.text
    assert me.json()["subject"] == "agent:looks"
    assert "analyst" in me.json()["roles"]
    assert tokens.get("/api/v1/me", headers={"Authorization": "Bearer other"}).status_code == 401


@pytest.mark.parametrize("token", ["looks", "nothing"])
def test_a_token_that_may_only_look_changes_nothing(tokens, token) -> None:
    for (method, path), spec in HTTP_ROUTE_KEY_MANIFEST.items():
        if method not in _WRITES or needed_scope(spec) is None:
            continue
        asked = re.sub(r"{[^}]+}", "x", path) + "?env=prod"
        answer = tokens.request(method, asked, headers={"Authorization": f"Bearer {token}"})
        assert answer.status_code == 403, (method, path, answer.text)


def test_a_tool_that_reads_tables_can_do_nothing_else(tokens, monkeypatch) -> None:
    monkeypatch.setenv("PHLO_API_READER_CHARTS", "for-charts")
    monkeypatch.setenv("PHLO_API_READER_EMPTY", "")
    charts = {"Authorization": "Bearer for-charts"}
    reached = set()
    for method, path in HTTP_ROUTE_KEY_MANIFEST:
        if not path.startswith("/api/v1/"):
            continue
        asked = re.sub(r"{[^}]+}", "x", path) + "?env=prod"
        answer = tokens.request(method, asked, headers=charts)
        if "only reads tables" not in answer.text:
            reached.add(path)
        else:
            assert answer.status_code == 403
    assert reached >= {"/api/v1/queries/rows", "/api/v1/query/engines"}
    assert "/api/v1/me" not in reached and "/api/v1/queries" not in reached
    assert authentication.reader_named("for-charts") == "charts"
    assert authentication.reader_named("") is authentication.reader_named("other") is None
    # Regulated mode takes only accounts that someone manages.
    monkeypatch.setattr(authentication, "is_regulated", lambda: True)
    assert authentication.reader_named("for-charts") is None


def test_what_a_reading_token_may_still_send_is_known() -> None:
    """Questions, and what somebody keeps for themselves. Anything new here needs a second look."""
    free = {
        f"{method} {path.removeprefix('/api/v1')}"
        for (method, path), spec in HTTP_ROUTE_KEY_MANIFEST.items()
        if method in _WRITES and not spec.public and needed_scope(spec) is None
    }
    assert free == {
        "DELETE /assistant/asks/{ask_id}",
        "DELETE /assistant/chats/{chat_id}",
        "DELETE /table-lists/{list_id}",
        # The action that is asked for has its own scope, which the token needs too.
        "POST /action-requests",
        "POST /action-requests/{request_id}/decide",
        "POST /action-requests/{request_id}/undo",
        "POST /actions/{name}/look",
        "POST /assets/{asset_id:path}/row-count",
        "POST /assistant/asks",
        "POST /assistant/asks/{ask_id}/settle",
        "POST /continuity/plan",
        "POST /me/role",
        "POST /metric-models/{model_id}/preview-sql",
        "POST /queries",
        "POST /queries/explain",
        "POST /queries/rows",
        "POST /queries/{query_id}/cancel",
        "POST /reports/preview",
        "POST /home/graphs/try",
        "POST /semantic/compile",
        "POST /semantic/query",
        "POST /table-lists",
        "PUT /notifications/read-state",
        "PUT /table-lists/{list_id}",
    }


def test_what_a_route_asks_itself_agrees_with_the_manifest() -> None:
    endpoints = {
        (method, path): route.endpoint
        for _, path, route, _ in _http_routes(app.routes)
        for method in route.methods
    }
    for key, spec in HTTP_ROUTE_KEY_MANIFEST.items():
        try:
            source = inspect.getsource(endpoints[key])
        except (KeyError, OSError, TypeError):
            continue
        asked = set(re.findall(r'require_scope\(\s*\w+,\s*"([^"]+)"', source))
        if "_upload_auth(" in source:
            asked.add("project:write")
        needed = needed_scope(spec)
        if asked and needed is not None:
            assert needed in asked, (key, needed, asked)


def test_a_configuration_shows_no_secret() -> None:
    shown = public_config(
        {
            "name": "shop",
            "secrets": {"provider": "openbao"},
            "alerts": {
                "send_to": ["slack://T0/B0/key", "https://hooks.example.com/services/key"],
                "pagerduty": "pagerduty://routing-key",
                "topic": "https://ntfy.example.com/quiet-topic",
            },
            "source": {
                "api_key": "abc",
                "pin": {"password": 271828},
                "token": "https://keys.example.com/a-key",
                "password": "${SHOP_PASSWORD}",
                "url": "postgres://ann:pw@db:5432/shop?sslkey=x",
            },
            "homepage": "https://example.com/shop",
            "tokens": ["one"],
        }
    )
    text = json.dumps(shown)
    for secret in (
        "B0",
        "services/key",
        "routing-key",
        "abc",
        "pw@",
        "sslkey",
        "one",
        "quiet-topic",
        "271828",
        "a-key",
    ):
        assert secret not in text
    assert shown["name"] == "shop"
    assert shown["homepage"] == "https://example.com/shop"
    assert shown["source"]["password"] == "${SHOP_PASSWORD}"
    assert shown["source"]["url"].startswith("postgres://db:5432/shop")


def test_a_nul_character_in_an_address_is_the_callers_mistake() -> None:
    client = authenticated_client("viewer")
    assert client.get("/api/v1/problems/a%00b?env=prod").status_code == 400
    assert client.get("/api/v1/assets?env=prod&find=a%00b").status_code == 400


def test_the_project_name_does_not_change_who_may_look(monkeypatch) -> None:
    monkeypatch.setenv("PHLO_PROJECT_NAME", "shop")
    seen = []

    class Backend:
        def explain_decision(self, _principal, _action, resource, _context):
            seen.append(resource.resource_id)
            raise RuntimeError

    monkeypatch.setattr(security_manifest, "get_authorization_backend", Backend)
    authenticated_client("viewer").get("/api/v1/config")
    assert seen == ["project"]
