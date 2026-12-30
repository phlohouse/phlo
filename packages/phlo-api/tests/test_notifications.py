"""Notifications and what someone has read of them need the current person."""

from contextlib import contextmanager
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from phlo.capabilities import AuthorizationDecision, AuthPrincipal, Principal

from phlo_api import database, notifications, security_manifest
from phlo_api.main import app


@pytest.fixture
def inbox(monkeypatch):
    actor = {"subject": "alice"}
    calls = []
    monkeypatch.setattr(
        database,
        "get_request_principal",
        lambda request: (
            AuthPrincipal(subject=actor["subject"], principal_type="user", groups=("reader",))
            if actor["subject"]
            else None
        ),
    )
    monkeypatch.setattr(security_manifest, "get_request_principal", database.get_request_principal)
    monkeypatch.setattr(
        security_manifest,
        "resolve_request_principal",
        lambda *args, **kwargs: Principal(
            subject=actor["subject"], principal_type="user", roles=("reader",)
        ),
    )
    monkeypatch.setattr(security_manifest, "is_regulated", lambda: False)

    class Policy:
        def explain_decision(self, principal, action, resource, context=None):
            calls.append((principal.subject, action, resource.resource_id))
            return AuthorizationDecision(allowed=True, reason_code="test_policy")

    monkeypatch.setattr(security_manifest, "get_authorization_backend", Policy)
    event = notifications.ProblemNotification(
        id="event-1",
        problem_id="problem-1",
        reason_id=None,
        title="Refunds look doubled",
        asset_id="silver/refunds",
        domain=None,
        actor="bo",
        actor_name="bo@example.com",
        kind="reported",
        occurred_at=datetime.now(UTC),
        read=False,
    )
    monkeypatch.setattr(notifications, "_problem_events", lambda *args: [event])

    async def no_loads(*args):
        return [], True, {"silver/refunds": "Shop"}, None

    monkeypatch.setattr(notifications, "_read_news", no_loads)
    return TestClient(app), actor, calls


def test_a_problem_says_what_domain_its_table_is_in(inbox):
    client, _, _ = inbox
    response = client.get("/api/v1/notifications?env=prod&view=all")
    assert response.status_code == 200, response.text
    [item] = response.json()["items"]
    assert (item["id"], item["kind"], item["domain"]) == ("event-1", "reported", "Shop")
    assert response.json()["unread"] == 1


def test_notification_reads_require_authentication(inbox):
    client, actor, _ = inbox
    actor["subject"] = None
    assert client.get("/api/v1/notifications?env=prod").status_code == 401


@pytest.mark.parametrize(
    "headers,status",
    [
        ({}, 403),
        ({"X-Phlo-Intent": "notifications.mark-read", "Origin": "https://untrusted.invalid"}, 403),
        ({"X-Phlo-Intent": "notifications.mark-read", "Sec-Fetch-Site": "cross-site"}, 403),
    ],
)
def test_read_receipts_reject_missing_intent_and_cross_site_requests(inbox, headers, status):
    client, _, _ = inbox
    response = client.put(
        "/api/v1/notifications/read-state?env=prod",
        json={"event_ids": ["event-1"]},
        headers=headers,
    )
    assert response.status_code == status, response.text


def test_what_someone_read_is_kept_for_who_is_signed_in(inbox, monkeypatch):
    client, actor, _ = inbox
    writes = []
    requested = []

    class Cursor:
        def execute(self, sql, params):
            requested.append(params)

        def fetchone(self):
            return (1,)

        def executemany(self, sql, params):
            writes.extend(params)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    @contextmanager
    def transaction():
        yield SimpleNamespace(cursor=Cursor)

    monkeypatch.setattr(notifications, "transaction", transaction)
    headers = {"X-Phlo-Intent": "notifications.mark-read"}
    response = client.put(
        "/api/v1/notifications/read-state?env=prod",
        json={"event_ids": ["event-1"]},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert writes == [("prod", "alice", "event-1")]
    actor["subject"] = "bob"
    response = client.put(
        "/api/v1/notifications/read-state?env=prod",
        json={"event_ids": ["event-1"]},
        headers=headers,
    )
    assert response.status_code == 200
    assert writes[-1] == ("prod", "bob", "event-1")
    assert all(params[0] == "prod" for params in requested)
    spoofed = client.put(
        "/api/v1/notifications/read-state?env=prod",
        json={"event_ids": ["event-1"], "subject": "alice"},
        headers=headers,
    )
    assert spoofed.status_code == 422
