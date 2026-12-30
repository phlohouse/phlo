"""HTTP contracts for the ref-aware query workspace."""

from __future__ import annotations

import asyncio
import json
import time
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from phlo.capabilities import AuthorizationDecision, AuthPrincipal, Principal
from phlo.capabilities.authentication import NO_AUTH_USER

from phlo_api import security_manifest, trino_read_only
from phlo_api.api import v1_query
from phlo_api.errors import PhloApiError, error_envelope
from phlo_api.main import app as full_app
from phlo_api.observatory_api import v1_preview
from phlo_api.observatory_api.v1_preview import PreviewQueryRejected, PreviewUnavailable


@pytest.fixture
def query_api(monkeypatch: pytest.MonkeyPatch, tmp_path, data_access):
    monkeypatch.setenv(
        "PHLO_V1_ENVIRONMENTS",
        json.dumps(
            {
                "prod": {"dagster_location": "prod", "nessie_ref": "main"},
                "staging": {"dagster_location": "staging", "nessie_ref": "candidate"},
            }
        ),
    )
    monkeypatch.setenv(
        "PHLO_V1_PREVIEW_CATALOGS",
        json.dumps(
            {
                "prod": {"catalog": "warehouse_prod", "nessie_ref": "main"},
                "staging": {"catalog": "warehouse_staging", "nessie_ref": "candidate"},
            }
        ),
    )
    monkeypatch.setenv("PHLO_V1_PREVIEW_SERVER_LIMITS_CONFIGURED", "1")
    monkeypatch.setenv("PHLO_V1_PREVIEW_TRINO_PASSWORD_PROD", "test-prod-secret")
    monkeypatch.setenv("PHLO_V1_PREVIEW_TRINO_PASSWORD_STAGING", "test-staging-secret")
    monkeypatch.setenv("PHLO_V1_QUERY_SINGLE_REPLICA", "1")
    monkeypatch.setenv("PHLO_V1_QUERY_SINGLE_PROCESS", "1")
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setattr(
        v1_query,
        "get_request_principal",
        lambda _request: AuthPrincipal(subject="analyst", principal_type="user", groups=()),
    )
    monkeypatch.setattr(
        v1_query, "access_of", lambda _request, env, **_kwargs: data_access(env=env)
    )

    async def may(_request, _spec, _params):
        return True

    monkeypatch.setattr(v1_query, "may_http_operation", may)
    # The selected engine is Trino, whatever other engine plugins this test run has installed.
    monkeypatch.setattr(
        v1_query,
        "resolve_read_only_query",
        lambda: ("trino", trino_read_only.TrinoReadOnlyQuery()),
    )
    v1_query._QUERY_SESSIONS.clear()
    calls: list[tuple[str, str, int]] = []

    async def execute(sql, *, catalog, disconnected, limit, on_progress=None, **_kwargs):
        calls.append((sql, catalog, limit))
        if on_progress is not None:
            on_progress("trino-1", None)
        if sql.startswith("EXPLAIN"):
            return {
                "columns": [{"name": "Query Plan", "type": "varchar"}],
                "rows": [{"Query Plan": "scan"}],
                "has_more": False,
            }
        if "information_schema.tables" in sql:
            name = "prod_schema" if catalog == "warehouse_prod" else "staging_schema"
            return {
                "columns": [
                    {"name": "table_schema", "type": "varchar"},
                    {"name": "table_name", "type": "varchar"},
                ],
                "rows": [{"table_schema": name, "table_name": "orders"}],
                "has_more": False,
            }
        return {
            "columns": [{"name": "id", "type": "bigint"}],
            "rows": [{"id": 7}],
            "has_more": False,
        }

    monkeypatch.setattr(trino_read_only, "execute_preview", execute)
    app = FastAPI()
    app.include_router(v1_query.router, prefix="/api/v1")

    @app.exception_handler(PhloApiError)
    async def api_error(_request: Request, exc: PhloApiError):
        return JSONResponse(error_envelope(exc), status_code=exc.status_code)

    with TestClient(app) as client:
        yield client, calls
    v1_query._QUERY_SESSIONS.clear()


def _wait_for_result(client: TestClient, query_id: str, env: str = "prod") -> dict:
    for _ in range(20):
        result = client.get(f"/api/v1/queries/{query_id}?env={env}").json()
        if result["status"] not in {"queued", "running", "cancelling"}:
            return result
        time.sleep(0.01)
    raise AssertionError("query did not settle")


def test_query_history_reports_missing_evidence_without_inventing_empty_success(
    query_api, monkeypatch
):
    client, _ = query_api
    monkeypatch.delenv("PHLO_RUN_EVIDENCE_DB_URL", raising=False)
    response = client.get("/api/v1/queries/history?env=staging")
    assert response.status_code == 200
    assert response.json() == {
        "env": "staging",
        "status": "unavailable",
        "reason": "durable_query_evidence_not_configured",
        "items": [],
        "truncated": False,
    }
    for query in ("env=invalid", "env=prod&env=staging", "env=prod&limit=101"):
        assert client.get(f"/api/v1/queries/history?{query}").status_code == 422
    assert client.get("/api/v1/queries/history?env=prod&ref=main").status_code == 400


@pytest.mark.integration
def test_shared_query_history_is_durable_bounded_ref_scoped_and_keeps_results_private(
    query_api, monkeypatch
):
    import hashlib

    from testcontainers.community.postgres import PostgresContainer

    from phlo_api import database, query_history

    client, _ = query_api
    with PostgresContainer("postgres:18-alpine", password="test") as postgres:
        monkeypatch.setenv("PHLO_RUN_EVIDENCE_DB_URL", postgres.get_connection_url(driver=None))
        database.initialize_database()
        for query_id, actor, env, ref in (
            ("prod-1", "alice", "prod", "main"),
            ("staging-1", "bob", "staging", "candidate"),
            ("old-ref", "alice", "prod", "previous"),
            ("prod-2", "bob", "prod", "main"),
        ):
            query_history.persist_query_execution(
                query_id=query_id,
                actor=actor,
                env=env,
                nessie_ref=ref,
                statement="SELECT 'private value'",
                executed_statement="SELECT 'private value' LIMIT 1",
                result={"rows": [{"secret": "private result"}]},
                provider_query_id=None,
                typed="select 'private value' -- mine",
            )
        v1_query._QUERY_SESSIONS.clear()
        response = client.get("/api/v1/queries/history?env=prod&limit=1")
        assert response.status_code == 200, response.text
        page = response.json()
        assert page["status"] == "partial"
        assert page["truncated"] is True
        assert [item["id"] for item in page["items"]] == ["prod-2"]
        assert page["items"][0]["sql_hash"] == hashlib.sha256(b"SELECT 'private value'").hexdigest()
        assert set(page["items"][0]) == {
            "id",
            "env",
            "nessie_ref",
            "engine",
            "sql_hash",
            "completed_at",
            "asked_by",
            "sql",
        }
        assert page["items"][0]["asked_by"] == "bob"
        assert page["items"][0]["sql"] is None
        assert "private" not in response.text
        with monkeypatch.context() as as_bob:
            as_bob.setattr(
                v1_query,
                "get_request_principal",
                lambda _request: AuthPrincipal(subject="bob", principal_type="user", groups=()),
            )
            own = client.get("/api/v1/queries/history?env=prod&limit=1").json()["items"][0]
            assert own["sql"] == "select 'private value' -- mine"
        assert [
            item["id"] for item in client.get("/api/v1/queries/history?env=staging").json()["items"]
        ] == ["staging-1"]
        assert client.get("/api/v1/queries/prod-2?env=prod").status_code == 404


def test_catalog_refs_and_engines_are_resolved_from_each_environment(query_api):
    client, _ = query_api
    prod = client.get("/api/v1/query/catalog?env=prod").json()
    staging = client.get("/api/v1/query/catalog?env=staging").json()

    assert prod["nessie_ref"] == "main"
    assert prod["catalogs"] == [
        {
            "name": "warehouse_prod",
            "schemas": [{"name": "prod_schema", "tables": ["orders"]}],
            "truncated": False,
        }
    ]
    assert staging["nessie_ref"] == "candidate"
    assert staging["catalogs"] == [
        {
            "name": "warehouse_staging",
            "schemas": [{"name": "staging_schema", "tables": ["orders"]}],
            "truncated": False,
        }
    ]
    assert client.get("/api/v1/query/refs?env=staging").json()["items"][0]["name"] == "candidate"
    assert client.get("/api/v1/query/engines?env=prod").json()["items"] == [
        {
            "id": "trino",
            "status": "configured",
            "display_name": "Trino",
            "sql_dialect": "trino",
            "can_explain": True,
            "can_browse": True,
            "can_write": True,
        }
    ]
    assert client.get("/api/v1/query/catalog?env=invalid").status_code == 422


@pytest.mark.parametrize(
    "name",
    [
        "PHLO_V1_QUERY_SINGLE_REPLICA",
        "PHLO_V1_QUERY_SINGLE_PROCESS",
        "PHLO_V1_PREVIEW_SERVER_LIMITS_CONFIGURED",
    ],
)
def test_query_deployment_gates_are_exact_and_read_per_request(query_api, monkeypatch, name):
    client, calls = query_api
    endpoint = "/api/v1/query/catalog?env=prod"
    for value in (None, "true", "TRUE", "yes", " 1 ", "0", "invalid"):
        if value is None:
            monkeypatch.delenv(name)
        else:
            monkeypatch.setenv(name, value)
        assert client.get(endpoint).status_code == 503
        assert calls == []
    monkeypatch.setenv(name, "1")
    response = client.get(endpoint)
    assert response.status_code == 200
    assert response.json()["catalogs"][0]["name"] == "warehouse_prod"
    monkeypatch.setenv(name, "0")
    assert client.get(endpoint).status_code == 503


def test_query_rejects_multiple_workers_even_with_process_assertion(query_api, monkeypatch):
    client, calls = query_api
    monkeypatch.setenv("WEB_CONCURRENCY", "2")
    assert client.get("/api/v1/query/catalog?env=prod").status_code == 503
    assert calls == []


def test_catalog_hides_trino_role_tables_without_probing(query_api, monkeypatch):
    client, calls = query_api

    async def execute(sql, *, catalog, disconnected, limit, **_kwargs):
        calls.append((sql, catalog, limit))
        return {
            "rows": [
                {"table_schema": "information_schema", "table_name": "tables"},
                {"table_schema": "raw", "table_name": "roles"},
            ],
            "has_more": False,
        }

    monkeypatch.setattr(trino_read_only, "execute_preview", execute)
    response = client.get("/api/v1/query/catalog?env=staging")
    assert response.status_code == 200
    assert [s["name"] for s in response.json()["catalogs"][0]["schemas"]] == [
        "information_schema",
        "raw",
    ]
    assert len(calls) == 1
    sql, catalog, _ = calls[0]
    assert catalog == "warehouse_staging"
    assert "table_name IN ('roles', 'applicable_roles', 'enabled_roles')" in sql


def test_a_query_may_ask_for_a_thousand_rows_and_the_catalog_lists_thousands_of_tables(
    query_api,
):
    client, calls = query_api
    ask = {"sql": "SELECT id FROM analytics.orders", "row_limit": 1000}
    response = client.post("/api/v1/queries?env=prod", json=ask)
    assert response.status_code == 202, response.text
    _wait_for_result(client, response.json()["id"])
    assert calls[-1][2] == 1000
    # A download may ask for more than a page shows.
    ask["row_limit"] = 100_001
    assert client.post("/api/v1/queries?env=prod", json=ask).status_code == 422
    assert client.get("/api/v1/query/catalog?env=prod").status_code == 200
    assert calls[-1][0].endswith("LIMIT 5001")


def test_query_result_is_bounded_owner_scoped_exportable_and_audited(
    query_api, tmp_path, monkeypatch
):
    client, calls = query_api
    response = client.post(
        "/api/v1/queries?env=prod",
        json={"sql": "SELECT id FROM analytics.orders", "row_limit": 1},
    )
    assert response.status_code == 202, response.text
    query_id = response.json()["id"]
    result = _wait_for_result(client, query_id)
    assert result["status"] == "completed"
    assert result["result"]["rows"] == [{"id": 7}]
    assert calls[-1][1:] == ("warehouse_prod", 1)
    assert calls[-1][0] == "SELECT id FROM analytics.orders LIMIT 2"
    csv = client.get(f"/api/v1/queries/{query_id}/csv?env=prod")
    assert csv.status_code == 200
    assert csv.text == "id\r\n7\r\n"
    audit_log = tmp_path / ".phlo" / "audit" / "operations.jsonl"
    assert '"operation": "query.attempt"' in audit_log.read_text()

    monkeypatch.setattr(
        v1_query,
        "get_request_principal",
        lambda _request: AuthPrincipal(subject="intruder", principal_type="user", groups=()),
    )
    assert client.get(f"/api/v1/queries/{query_id}?env=prod").status_code == 404
    assert client.get(f"/api/v1/queries/{query_id}/csv?env=prod").status_code == 404


def test_catalog_outage_is_not_reported_as_an_empty_catalog(query_api, monkeypatch):
    client, _ = query_api

    async def unavailable(*_args, **_kwargs):
        raise PreviewUnavailable("offline")

    monkeypatch.setattr(trino_read_only, "execute_preview", unavailable)
    response = client.get("/api/v1/query/catalog?env=prod")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "backend_unavailable"


def test_the_catalog_waits_for_reads_that_another_page_started(query_api, monkeypatch):
    """The preview server takes two queries at a time, and Home and Assets use both."""

    async def answer(*_args, **_kwargs):
        return {"columns": [], "rows": [{"definition": "CREATE TABLE a"}], "has_more": False}

    async def ask(read):
        slots = asyncio.Semaphore(2)
        monkeypatch.setattr(v1_preview, "_ADMISSION", slots)
        await slots.acquire()
        await slots.acquire()
        asyncio.get_running_loop().call_later(0.6, slots.release)
        return await read

    monkeypatch.setattr(trino_read_only, "execute_preview", v1_preview.execute_preview)
    monkeypatch.setattr(v1_preview, "_run_query", answer)
    engine = trino_read_only.TrinoReadOnlyQuery()
    workspace = SimpleNamespace(engine=engine, scope="lake")
    listed = asyncio.run(ask(v1_query._catalog_read(workspace, "SELECT 1", 10)))
    assert listed["rows"] == [{"definition": "CREATE TABLE a"}]
    described = asyncio.run(ask(engine.describe_table("lake", "gold", "a", "view", [])))
    assert described.ddl == "CREATE TABLE a"


def test_query_rejects_writes_and_staging_catalog_qualification(query_api, tmp_path):
    client, calls = query_api
    for sql in (
        "CALL system.runtime.kill_query('x')",
        "SELECT * FROM warehouse_staging.analytics.orders",
        "SELECT 1; SELECT 2",
    ):
        response = client.post("/api/v1/queries?env=prod", json={"sql": sql})
        assert response.status_code == 422
    assert calls == []
    audit = (tmp_path / ".phlo" / "audit" / "operations.jsonl").read_text()
    assert audit.count('"operation": "query.attempt"') == 6


def test_query_cancel_stops_the_active_execution(query_api, monkeypatch):
    client, _ = query_api

    async def waiting_query(sql, *, catalog, disconnected, limit, on_progress, should_cancel, **_):
        on_progress("trino-query-1", "https://trino.example/v1/next/query-1")
        while not should_cancel():
            await asyncio.sleep(0.01)
        raise asyncio.CancelledError

    monkeypatch.setattr(trino_read_only, "execute_preview", waiting_query)
    response = client.post("/api/v1/queries?env=prod", json={"sql": "SELECT 1"})
    query_id = response.json()["id"]
    for _ in range(20):
        if v1_query._QUERY_SESSIONS[query_id].provider_query_id is not None:
            break
        time.sleep(0.01)
    cancelled = client.post(f"/api/v1/queries/{query_id}/cancel?env=prod")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelling"
    assert _wait_for_result(client, query_id)["status"] == "cancelled"


def test_a_program_that_waits_gets_its_rows_in_one_answer(query_api, monkeypatch, tmp_path):
    client, calls = query_api
    rows = "/api/v1/queries/rows?env=prod"
    answer = client.post(rows, json={"sql": "SELECT id FROM orders", "row_limit": 100_000})
    assert answer.status_code == 200, answer.text
    assert answer.json()["rows"] == [{"id": 7}]
    assert calls[-1][1:] == ("warehouse_prod", 100_000)
    # Nothing of it is kept, and it only reads, whatever the caller asks for.
    assert not v1_query._QUERY_SESSIONS
    ran = len(calls)
    for refused in ("DELETE FROM orders", "SHOW ROLES", "not sql"):
        answer = client.post(rows, json={"sql": refused, "read_only": False})
        assert answer.status_code == 422 and answer.json()["error"]["message"]
    assert len(calls) == ran

    async def outage(*_args, **_kwargs):
        raise PreviewUnavailable("no answer")

    monkeypatch.setattr(trino_read_only, "execute_preview", outage)
    assert client.post(rows, json={"sql": "SELECT 1"}).status_code == 422


def test_a_query_stops_when_its_caller_hangs_up(query_api, monkeypatch):
    """The caller here sits behind middleware, as in the real app."""
    stopped = []
    asked = asyncio.Event()

    async def waiting_query(_sql, *, should_cancel, **_kwargs):
        asked.set()
        while not should_cancel():
            await asyncio.sleep(0)
        stopped.append(True)
        raise asyncio.CancelledError

    monkeypatch.setattr(trino_read_only, "execute_preview", waiting_query)
    app = FastAPI()
    app.include_router(v1_query.router, prefix="/api/v1")

    @app.middleware("http")
    async def passes(request: Request, call_next):
        return await call_next(request)

    @app.exception_handler(PhloApiError)
    async def api_error(_request: Request, exc: PhloApiError):
        return JSONResponse(error_envelope(exc), status_code=exc.status_code)

    async def ask() -> None:
        body = b'{"sql": "SELECT 1"}'
        arriving = [{"type": "http.request", "body": body, "more_body": False}]

        async def receive():
            if arriving:
                return arriving.pop()
            await asked.wait()
            return {"type": "http.disconnect"}

        async def send(_message):
            pass

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/api/v1/queries/rows",
            "raw_path": b"/api/v1/queries/rows",
            "query_string": b"env=prod",
            "headers": [(b"content-type", b"application/json")],
            "server": ("test", 80),
            "client": ("test", 1),
        }
        await asyncio.wait_for(app(scope, receive, send), timeout=10)

    asyncio.run(ask())
    assert stopped == [True]


def test_query_execution_outage_returns_a_terminal_unavailable_state(query_api, monkeypatch):
    client, _ = query_api

    async def unavailable(*_args, **_kwargs):
        raise PreviewUnavailable("backend internals must not be exposed")

    monkeypatch.setattr(trino_read_only, "execute_preview", unavailable)
    submitted = client.post("/api/v1/queries?env=prod", json={"sql": "SELECT 1"})
    result = _wait_for_result(client, submitted.json()["id"])

    assert submitted.status_code == 202
    assert result["status"] == "failed"
    assert result["error"] == "Query engine is unavailable or rejected the query."


def test_query_policy_denials_are_audited_before_sql_reaches_trino(monkeypatch, tmp_path):
    actor = AuthPrincipal(subject="denied-analyst", principal_type="user", groups=())

    class DenyBackend:
        def explain_decision(self, principal, action, resource, context):
            assert action == "table.query"
            assert context.environment == "prod"
            return AuthorizationDecision(allowed=False, reason_code="explicit_deny")

    monkeypatch.setattr(security_manifest, "get_request_principal", lambda _request: actor)
    monkeypatch.setattr(
        security_manifest,
        "resolve_request_principal",
        lambda *_args, **_kwargs: Principal(subject="denied-analyst", principal_type="user"),
    )
    monkeypatch.setattr(security_manifest, "get_authorization_backend", lambda: DenyBackend())
    monkeypatch.setattr(security_manifest, "is_regulated", lambda: False)
    monkeypatch.setattr(v1_query, "get_request_principal", lambda _request: actor)
    monkeypatch.setattr(
        trino_read_only,
        "execute_preview",
        lambda *_args, **_kwargs: pytest.fail("denied SQL must not reach Trino"),
    )
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))

    with TestClient(full_app) as client:
        response = client.post(
            "/api/v1/queries?env=prod", json={"sql": "SELECT secret FROM finance.records"}
        )

    assert response.status_code == 403
    record = json.loads((tmp_path / ".phlo" / "audit" / "operations.jsonl").read_text())
    assert record["operation"] == "query.authorization_denied"
    assert record["subject"] == "denied-analyst"
    assert record["payload"]["sql_sha256"]
    assert "SELECT secret" not in json.dumps(record)


def test_explain_and_saved_query_crud_rejects_stale_versions(query_api):
    client, calls = query_api
    explained = client.post(
        "/api/v1/queries/explain?env=staging", json={"sql": "SELECT id FROM analytics.orders"}
    )
    assert explained.status_code == 202
    assert _wait_for_result(client, explained.json()["id"], "staging")["status"] == "completed"
    assert v1_query._QUERY_SESSIONS[explained.json()["id"]].provider_query_id == "trino-1"
    assert calls[-1][1] == "warehouse_staging"

    created = client.post(
        "/api/v1/queries/saved?env=prod",
        headers={"Idempotency-Key": "create-1"},
        json={"env": "prod", "name": "Orders", "sql": "SELECT id FROM analytics.orders"},
    )
    assert created.status_code == 201, created.text
    query = created.json()
    replay = client.post(
        "/api/v1/queries/saved?env=prod",
        headers={"Idempotency-Key": "create-1"},
        json={"env": "prod", "name": "Orders", "sql": "SELECT id FROM analytics.orders"},
    )
    assert replay.status_code == 201
    assert replay.json()["id"] == query["id"]
    assert client.get("/api/v1/queries/saved?env=prod").json()["items"][0]["id"] == query["id"]
    assert client.get("/api/v1/queries/saved?env=staging").json()["items"] == []

    twin = client.post(
        "/api/v1/queries/saved?env=prod",
        headers={"Idempotency-Key": "create-twin"},
        json={"env": "prod", "name": "orders ", "sql": "SELECT 1"},
    )
    assert twin.status_code == 409
    assert twin.json()["detail"]["error"] == "saved_query_name_taken"

    update = {
        "env": "prod",
        "expected_version": 1,
        "name": "Orders v2",
        "sql": "SELECT id FROM analytics.orders",
    }
    updated = client.put(
        f"/api/v1/queries/saved/{query['id']}?env=prod",
        headers={"Idempotency-Key": "update-1"},
        json=update,
    )
    assert updated.status_code == 200
    assert updated.json()["version"] == 2
    stale = client.put(
        f"/api/v1/queries/saved/{query['id']}?env=prod",
        headers={"Idempotency-Key": "update-stale"},
        json=update,
    )
    assert stale.status_code == 409
    assert "Someone else changed" in stale.json()["detail"]["message"]
    # A refused save leaves the query free for the next one.
    typed = "-- what sold\nSELECT id\nFROM analytics.orders"
    again = client.put(
        f"/api/v1/queries/saved/{query['id']}?env=prod",
        headers={"Idempotency-Key": "update-2"},
        json={**update, "expected_version": 2, "sql": typed},
    )
    assert again.status_code == 200, again.text
    assert again.json()["sql"] == typed
    refused = client.request(
        "DELETE",
        f"/api/v1/queries/saved/{query['id']}?env=prod",
        headers={"Idempotency-Key": "delete-stale"},
        json={"env": "prod", "expected_version": 2},
    )
    assert refused.status_code == 409
    deleted = client.request(
        "DELETE",
        f"/api/v1/queries/saved/{query['id']}?env=prod",
        headers={"Idempotency-Key": "delete-1"},
        json={"env": "prod", "expected_version": 3},
    )
    assert deleted.status_code == 204
    assert client.get("/api/v1/queries/saved?env=prod").json()["items"] == []


@pytest.fixture
def save(query_api, monkeypatch):
    """Ask the saved query routes as someone. Those in ``writers`` may change shared queries."""
    client, _ = query_api
    who = {"subject": "ada"}
    writers = {"ada", "ben", NO_AUTH_USER}
    monkeypatch.setattr(
        v1_query,
        "get_request_principal",
        lambda _request: AuthPrincipal(principal_type="user", groups=(), **who),
    )

    async def enforce(_request, spec, _params):
        assert spec.action == "object.write"
        if who["subject"] not in writers:
            raise HTTPException(status_code=403, detail={"error": "forbidden"})

    async def may(_request, _spec, _params):
        return who["subject"] in writers

    monkeypatch.setattr(v1_query, "enforce_http_operation", enforce)
    monkeypatch.setattr(v1_query, "may_http_operation", may)

    def ask(subject, method="GET", query_id=None, *, key=None, env="prod", **body):
        who["subject"] = subject
        path = "/api/v1/queries/saved" + (f"/{query_id}" if query_id else "")
        given = {"name": "Orders", "sql": "SELECT 1"} if method in {"POST", "PUT"} else {}
        return client.request(
            method,
            f"{path}?env={env}",
            headers={"Idempotency-Key": key or uuid4().hex},
            json=None if method == "GET" else {"env": env, **given, **body},
        )

    return ask


def _names(response) -> list[str]:
    return [item["name"] for item in response.json()["items"]]


def test_a_saved_query_is_ones_own_until_it_is_shared(save):
    mine = save("ada", "POST").json()
    assert (mine["scope"], mine["owner"]) == ("user", "ada")
    assert _names(save("ada")) == ["Orders"]
    assert _names(save("ben")) == []
    for method in ("PUT", "DELETE"):
        refused = save("ben", method, mine["id"], expected_version=1)
        assert refused.status_code == 404
        assert "ada" not in refused.text
    # The same name in someone else's list neither clashes nor shows.
    assert save("ben", "POST").status_code == 201
    assert save("ada", "POST", name="orders").status_code == 409

    shared = save("ada", "PUT", mine["id"], expected_version=1, scope="workspace").json()
    assert (shared["scope"], shared["owner"], shared["version"]) == ("workspace", "ada", 2)
    assert _names(save("ben")) == ["Orders", "Orders"]
    renamed = save("ben", "PUT", mine["id"], expected_version=2, name="All orders")
    assert (renamed.json()["scope"], renamed.json()["owner"]) == ("workspace", "ada")

    taken = save("ben", "PUT", mine["id"], expected_version=3, scope="user")
    assert taken.json()["detail"]["error"] == "saved_query_not_yours"
    assert save("ada", "PUT", mine["id"], expected_version=3, scope="user").status_code == 200
    assert _names(save("ben")) == ["Orders"]


def test_queries_of_the_workspace_take_the_right_to_write(save):
    ours = save("ada", "POST", scope="workspace").json()
    page = save("cleo").json()
    assert (page["personal"], page["can_share"], len(page["items"])) == (True, False, 1)
    assert save("cleo", "POST", scope="workspace").status_code == 403
    assert save("cleo", "PUT", ours["id"], expected_version=1).status_code == 403
    assert save("cleo", "DELETE", ours["id"], expected_version=1).status_code == 403

    own = save("cleo", "POST")
    assert own.status_code == 201
    query_id = own.json()["id"]
    assert save("cleo", "PUT", query_id, expected_version=1, scope="workspace").status_code == 403
    assert save("cleo", "PUT", query_id, expected_version=1, name="Mine").status_code == 200
    assert save("cleo", "DELETE", query_id, expected_version=2).status_code == 204
    assert save("ben", "DELETE", ours["id"], expected_version=1).status_code == 204


def test_a_repeated_key_never_answers_with_a_query_of_someone_else(save):
    assert save("ada", "POST", key="same", name="Pay").status_code == 201
    other = save("ben", "POST", key="same")
    assert "Pay" not in other.text
    assert other.json()["owner"] == "ben"


def test_sharing_refuses_a_name_that_the_workspace_has(save):
    save("ada", "POST", scope="workspace")
    mine = save("ben", "POST").json()
    clash = save("ben", "PUT", mine["id"], expected_version=1, scope="workspace")
    assert clash.json()["detail"]["error"] == "saved_query_name_taken"


def test_one_full_list_leaves_room_in_the_others(save, monkeypatch):
    monkeypatch.setattr(v1_query, "_QUERY_LIMIT", 1)
    assert save("ada", "POST").status_code == 201
    full = save("ada", "POST", name="Second")
    assert full.json()["detail"]["error"] == "saved_query_limit_reached"
    assert save("ben", "POST").status_code == 201
    assert save("ada", "POST", env="staging").status_code == 201
    shared = save("ada", "POST", name="Second", scope="workspace").json()
    back = save("ada", "PUT", shared["id"], expected_version=1, scope="user")
    assert back.json()["detail"]["error"] == "saved_query_limit_reached"


def test_the_list_of_the_workspace_fills_whoever_saves(save, monkeypatch):
    monkeypatch.setattr(v1_query, "_QUERY_LIMIT", 1)
    assert save("ada", "POST", scope="workspace").status_code == 201
    full = save("ben", "POST", name="Second", scope="workspace")
    assert full.json()["detail"]["error"] == "saved_query_limit_reached"
    assert full.json()["detail"]["message"].startswith("The workspace has")


def test_sql_that_shows_something_can_be_saved(save):
    for number, sql in enumerate(("SHOW TABLES", "DESCRIBE raw.orders", "EXPLAIN SELECT 1")):
        saved = save("ada", "POST", name=f"Look {number}", sql=sql)
        assert (saved.status_code, saved.json()["sql"]) == (201, sql)
    for sql in ("SHOW nonsense", "EXPLAIN ANALYZE SELECT 1"):
        refused = save("ada", "POST", name="Bad", sql=sql)
        assert refused.json()["detail"]["error"] == "invalid_query"


def test_without_sign_in_every_saved_query_is_for_everyone(save):
    saved = save(NO_AUTH_USER, "POST").json()
    assert (saved["scope"], saved["owner"]) == ("workspace", None)
    page = save(NO_AUTH_USER).json()
    assert (page["personal"], _names(save(NO_AUTH_USER))) == (False, ["Orders"])
    refused = save(NO_AUTH_USER, "POST", name="Mine", scope="user")
    assert refused.json()["detail"]["error"] == "saved_query_needs_sign_in"


def test_a_query_saved_before_there_were_two_kinds_is_for_everyone(save, tmp_path):
    from phlo_api.observatory_api.observatory_durable_state import mutate_collection

    kept = save("ada", "POST").json()
    old = {key: value for key, value in kept.items() if key not in {"scope", "owner"}}
    mutate_collection(tmp_path, "v1_saved_queries", lambda _items: [old])
    assert [item["scope"] for item in save("ben").json()["items"]] == ["workspace"]


def test_catalog_objects_browse_schemas_tables_views_and_columns(query_api, monkeypatch):
    client, calls = query_api

    async def execute(sql, *, catalog, disconnected, limit, **_kwargs):
        calls.append(sql)
        if ".schemata" in sql:
            return {"rows": [{"schema_name": "gold"}, {"schema_name": "silver"}], "has_more": True}
        if ".tables" in sql:
            return {
                "rows": [
                    {"table_name": "trial_starts", "table_type": "BASE TABLE"},
                    {"table_name": "trial_summary", "table_type": "VIEW"},
                ],
                "has_more": False,
            }
        return {
            "rows": [
                {"column_name": "modality", "data_type": "varchar", "is_nullable": "YES"},
                {"column_name": "starts", "data_type": "bigint", "is_nullable": "NO"},
            ],
            "has_more": False,
        }

    monkeypatch.setattr(trino_read_only, "execute_preview", execute)
    url = "/api/v1/query/catalog/objects"
    schemas = client.get(url, params={"env": "prod"}).json()
    assert [(i["name"], i["kind"]) for i in schemas["items"]] == [
        ("gold", "schema"),
        ("silver", "schema"),
    ]
    assert schemas["next_offset"] == 100
    assert schemas["catalog"] == "warehouse_prod"

    tables = client.get(url, params={"env": "prod", "schema": "o'brien"}).json()
    assert [(i["name"], i["kind"]) for i in tables["items"]] == [
        ("trial_starts", "table"),
        ("trial_summary", "view"),
    ]
    assert tables["next_offset"] is None
    assert "table_schema = 'o''brien'" in calls[-1]

    columns = client.get(
        url, params={"env": "prod", "schema": "gold", "table": "trial_starts", "offset": 100}
    ).json()
    assert [(c["name"], c["data_type"], c["nullable"]) for c in columns["items"]] == [
        ("modality", "varchar", True),
        ("starts", "bigint", False),
    ]
    assert calls[-1].endswith("OFFSET 100 LIMIT 101")

    assert client.get(url, params={"env": "prod", "table": "x"}).status_code == 400
    assert client.get(url, params={"env": "prod", "schema": "a\nb"}).status_code == 400
    assert client.get(url, params={"env": "prod", "offset": -1}).status_code == 422


def test_catalog_details_rebuild_a_definition_the_engine_will_not_show(query_api, monkeypatch):
    # Read-only preview users are not owners, so Trino refuses SHOW CREATE.
    client, _ = query_api

    async def execute(sql, *, catalog, disconnected, limit, **_kwargs):
        calls.append(sql)
        if sql.startswith("SHOW CREATE"):
            raise PreviewQueryRejected("denied", error_name="PERMISSION_DENIED")
        if "table_type" in sql:
            kind = "VIEW" if "'trial_summary'" in sql else "BASE TABLE"
            return {"rows": [{"table_type": kind}], "has_more": False}
        if sql.startswith("SELECT column_name, data_type FROM"):
            return {
                "rows": [
                    {"column_name": "modality", "data_type": "varchar"},
                    {"column_name": "starts", "data_type": "bigint"},
                ],
                "has_more": False,
            }
        if sql.startswith("SHOW COLUMNS"):
            return {
                "rows": [
                    {"Column": "modality", "Type": "varchar", "Comment": "Therapy's class"},
                    {"Column": "starts", "Type": "bigint", "Comment": ""},
                ],
                "has_more": False,
            }
        if "$properties" in sql:
            return {
                "rows": [
                    {"key": "format", "value": "iceberg/PARQUET"},
                    {"key": "format-version", "value": "2"},
                    {"key": "location", "value": "s3://lake/warehouse/gold/trials"},
                ],
                "has_more": False,
            }
        if ".views" in sql:
            return {"rows": [{"view_definition": "SELECT 1 AS one\n"}], "has_more": False}
        return {"rows": [], "has_more": False}

    calls: list[str] = []
    monkeypatch.setattr(trino_read_only, "execute_preview", execute)
    params = {"env": "prod", "schema": "gold", "table": "trials"}
    table = client.get("/api/v1/query/catalog/details", params=params).json()
    assert table["ddl"] == (
        "-- Rebuilt from the catalogue; partitioning and sort order are not shown\n"
        'CREATE TABLE "warehouse_prod"."gold"."trials" (\n'
        "   \"modality\" varchar COMMENT 'Therapy''s class',\n"
        '   "starts" bigint\n'
        ")\nWITH (\n   format = 'PARQUET',\n   format_version = 2,\n"
        "   location = 's3://lake/warehouse/gold/trials'\n)"
    )
    view = client.get(
        "/api/v1/query/catalog/details", params={**params, "table": "trial_summary"}
    ).json()
    assert view["ddl"] == (
        "-- Rebuilt from information_schema\n"
        'CREATE VIEW "warehouse_prod"."gold"."trial_summary" AS\nSELECT 1 AS one'
    )


def test_catalog_details_sample_and_search(query_api, monkeypatch):
    client, calls = query_api

    async def execute(sql, *, catalog, disconnected, limit, **_kwargs):
        calls.append(sql)
        if sql.startswith("SELECT table_type FROM"):
            return {"rows": [{"table_type": "BASE TABLE"}], "has_more": False}
        if sql.startswith("SELECT column_name, data_type FROM"):
            return {
                "rows": [
                    {"column_name": "modality", "data_type": "varchar"},
                    {"column_name": "starts", "data_type": "bigint"},
                ],
                "has_more": False,
            }
        if sql.startswith("SHOW COLUMNS"):
            return {
                "rows": [
                    {
                        "Column": "modality",
                        "Type": "varchar",
                        "Extra": "",
                        "Comment": "Therapy class",
                    },
                    {"Column": "starts", "Type": "bigint", "Extra": "", "Comment": ""},
                ],
                "has_more": False,
            }
        if sql.startswith("SHOW CREATE TABLE"):
            return {"rows": [{"Create Table": "CREATE TABLE gold.trials (...)"}], "has_more": False}
        if "$snapshots" in sql:
            return {
                "rows": [
                    {
                        "snapshot_id": "42",
                        "committed_at": "2026-11-19 09:00",
                        "total_records": "1200",
                    }
                ],
                "has_more": False,
            }
        if "table_comments" in sql:
            return {"rows": [{"comment": "Registry trials"}], "has_more": False}
        if sql.startswith("SELECT * FROM"):
            return {
                "columns": [{"name": "modality", "type": "varchar"}],
                "rows": [{"modality": "CAR-T"}],
                "has_more": True,
            }
        if ".columns" in sql:
            return {
                "rows": [
                    {
                        "table_schema": "gold",
                        "table_name": "trials",
                        "column_name": "modality",
                        "data_type": "varchar",
                    }
                ],
                "has_more": False,
            }
        return {
            "rows": [{"table_schema": "gold", "table_name": "trial_summary", "table_type": "VIEW"}],
            "has_more": False,
        }

    monkeypatch.setattr(trino_read_only, "execute_preview", execute)
    params = {"env": "prod", "schema": "gold", "table": "trials"}
    details = client.get("/api/v1/query/catalog/details", params=params).json()
    assert details["kind"] == "table"
    assert details["row_count"] == 1200
    assert details["snapshot_id"] == "42"
    assert details["comment"] == "Registry trials"
    assert details["ddl"].startswith("CREATE TABLE")
    assert [(c["name"], c["comment"]) for c in details["columns"]] == [
        ("modality", "Therapy class"),
        ("starts", None),
    ]
    assert any('"warehouse_prod"."gold"."trials$snapshots"' in sql for sql in calls)

    sample = client.get("/api/v1/query/catalog/sample", params=params).json()
    assert sample["rows"] == [{"modality": "CAR-T"}] and sample["has_more"] is True
    assert calls[-1] == 'SELECT * FROM "warehouse_prod"."gold"."trials" LIMIT 51'

    found = client.get(
        "/api/v1/query/catalog/search", params={"env": "prod", "q": "50%_tri"}
    ).json()
    assert [(i["schema_name"], i["table"], i["kind"], i["column"]) for i in found["items"]] == [
        ("gold", "trial_summary", "view", None),
        ("gold", "trials", "column", "modality"),
    ]
    assert "LIKE '%50!%!_tri%' ESCAPE '!'" in calls[-2]
    assert (
        client.get("/api/v1/query/catalog/search", params={"env": "prod", "q": "x"}).status_code
        == 422
    )
    assert (
        client.get("/api/v1/query/catalog/details", params={**params, "table": "a\nb"}).status_code
        == 400
    )


class _QueryOnlyEngine:
    """A selected engine with a read-only path but no catalogue listing or plans."""

    sql_dialect = "duckdb"
    display_name = "Example"

    def __init__(self) -> None:
        self.ran: list[tuple[str, str, int]] = []

    def scope(self, env, ref):
        return f"lake_{env}"

    def validate(self, sql, scope):
        from phlo.capabilities.read_only_query import ReadOnlyQueryInvalid

        if "DELETE" in sql.upper():
            raise ReadOnlyQueryInvalid("Only one read-only SQL query is allowed.")
        return sql

    async def run(self, sql, *, scope, limit, budget, should_cancel=None, on_query_id=None):
        self.ran.append((sql, scope, limit))
        if on_query_id is not None:
            on_query_id("example-1")
        return {
            "columns": [{"name": "n", "type": "integer"}],
            "rows": [{"n": 1}],
            "has_more": False,
        }


def test_query_page_runs_on_any_selected_engine(query_api, monkeypatch):
    client, calls = query_api
    engine = _QueryOnlyEngine()
    monkeypatch.setattr(v1_query, "resolve_read_only_query", lambda: ("example", engine))

    engines = client.get("/api/v1/query/engines?env=prod").json()["items"]
    assert engines == [
        {
            "id": "example",
            "status": "configured",
            "display_name": "Example",
            "sql_dialect": "duckdb",
            "can_explain": False,
            "can_browse": False,
            "can_write": False,
        }
    ]
    submitted = client.post("/api/v1/queries?env=prod", json={"sql": "SELECT 1 AS n"})
    assert submitted.status_code == 202, submitted.text
    assert submitted.json()["engine"] == "example"
    result = _wait_for_result(client, submitted.json()["id"])
    assert result["status"] == "completed" and result["result"]["rows"] == [{"n": 1}]
    assert engine.ran == [("SELECT 1 AS n LIMIT 101", "lake_prod", 100)]
    assert v1_query._QUERY_SESSIONS[submitted.json()["id"]].provider_query_id == "example-1"

    assert client.post("/api/v1/queries?env=prod", json={"sql": "DELETE FROM t"}).status_code == 422
    other = client.post("/api/v1/queries?env=prod", json={"sql": "SELECT 1", "engine": "trino"})
    assert other.status_code == 422
    assert (
        client.post("/api/v1/queries/explain?env=prod", json={"sql": "SELECT 1"}).status_code == 422
    )
    catalog = client.get("/api/v1/query/catalog?env=prod")
    assert catalog.status_code == 503
    assert "cannot list its tables" in catalog.json()["error"]["message"]
    assert calls == []


def test_the_query_routes_answer_looks(query_api):
    client, calls = query_api
    asked = client.post("/api/v1/queries?env=prod", json={"sql": "show tables"})
    assert asked.status_code == 202, asked.text
    assert "information_schema.tables" in calls[-1][0]
    client.post("/api/v1/queries?env=prod", json={"sql": "explain select id from a.b"})
    assert v1_query._QUERY_SESSIONS and any(
        session.explain for session in v1_query._QUERY_SESSIONS.values()
    )
    refused = client.post("/api/v1/queries?env=prod", json={"sql": "show create table a.b"})
    assert refused.status_code == 422
    assert "SHOW TABLES" in refused.json()["detail"]["message"]


def test_an_answer_that_could_not_be_kept_is_still_shown(query_api, monkeypatch):
    from phlo_api import query_history

    client, _ = query_api

    class Settings:
        api_database_url = "postgresql://db"

    def full(**_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(v1_query, "get_process_settings", Settings)
    monkeypatch.setattr(query_history, "persist_query_execution", full)
    asked = client.post("/api/v1/queries?env=prod", json={"sql": "SELECT id FROM a.b"})
    result = _wait_for_result(client, asked.json()["id"])
    assert (result["status"], result["evidence_available"]) == ("completed", False)
