"""HTTP contracts for the semantic layer: catalogue, compile, query and semantic SQL."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import duckdb
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from phlo.capabilities import AuthPrincipal
from phlo.capabilities.read_only_query import ReadOnlyQueryInvalid

from phlo_api.api import v1_query, v1_semantic
from phlo_api.errors import PhloApiError, error_envelope

LAYER = """
semantic_models:
  - name: orders
    table: marts.orders
    entities:
      - {name: order, type: primary, expr: order_id}
      - {name: customer, type: foreign, expr: customer_id}
    dimensions:
      - {name: status}
      - {name: ordered_at, type: time}
    measures:
      - {name: order_total, agg: sum, expr: amount}
      - {name: order_count, agg: count}
  - name: customers
    table: marts.customers
    entities:
      - {name: customer, type: primary, expr: customer_id}
    dimensions:
      - {name: region, description: Sales region}
metrics:
  - {name: revenue, type: simple, measure: order_total, filter: "status = 'done'"}
  - {name: order_volume, type: simple, measure: order_count}
  - {name: aov, type: ratio, numerator: revenue, denominator: order_volume}
"""


class _DuckEngine:
    """A read-only path over an in-memory DuckDB, standing in for any engine."""

    sql_dialect = "duckdb"
    display_name = "Example"

    def __init__(self) -> None:
        self.connection = duckdb.connect()
        self.connection.execute(
            """
            CREATE SCHEMA marts;
            CREATE TABLE marts.orders AS SELECT * FROM (VALUES
              (1, 10, 'done', 100.0, TIMESTAMP '2026-01-03'),
              (2, 10, 'open', 50.0, TIMESTAMP '2026-02-03'),
              (3, 11, 'done', 30.0, TIMESTAMP '2026-02-05')
            ) t(order_id, customer_id, status, amount, ordered_at);
            CREATE TABLE marts.customers AS SELECT * FROM (VALUES (10, 'EU'), (11, 'US'))
              t(customer_id, region);
            """
        )
        self.validated: list[str] = []
        self.ran: list[tuple[str, int]] = []

    def scope(self, env: str, ref: str) -> str:
        return f"lake_{env}"

    def validate(self, sql: str, scope: str) -> str:
        if "DELETE" in sql.upper():
            raise ReadOnlyQueryInvalid("Only one read-only SQL query is allowed.")
        self.validated.append(sql)
        return sql

    async def run(self, sql, *, scope, limit, budget, should_cancel=None, on_query_id=None):
        self.ran.append((sql, limit))
        cursor = self.connection.execute(sql)
        names = [column[0] for column in cursor.description]
        types = [str(column[1]).lower() for column in cursor.description]
        rows = cursor.fetchmany(limit + 1)
        return {
            "columns": [{"name": n, "type": t} for n, t in zip(names, types, strict=True)],
            "rows": [
                {name: _plain(value) for name, value in zip(names, row, strict=True)}
                for row in rows[:limit]
            ],
            "has_more": len(rows) > limit,
        }


def _plain(value: Any) -> Any:
    return value if isinstance(value, (int, str, type(None))) else str(value)


@pytest.fixture
def semantic_api(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, data_access):
    monkeypatch.setenv(
        "PHLO_V1_ENVIRONMENTS",
        json.dumps({"prod": {"dagster_location": "prod", "nessie_ref": "main"}}),
    )
    monkeypatch.setenv("PHLO_V1_QUERY_SINGLE_REPLICA", "1")
    monkeypatch.setenv("PHLO_V1_QUERY_SINGLE_PROCESS", "1")
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    engine = _DuckEngine()
    monkeypatch.setattr(
        v1_semantic, "resolve_read_only_query", lambda name=None: ("example", engine)
    )
    monkeypatch.setattr(v1_query, "resolve_read_only_query", lambda: ("example", engine))
    monkeypatch.setattr(v1_query, "access_of", lambda _request, env: data_access(env=env))
    principal = AuthPrincipal(subject="analyst", principal_type="user", groups=())
    monkeypatch.setattr(v1_query, "get_request_principal", lambda _request: principal)
    monkeypatch.setattr(v1_semantic, "get_request_principal", lambda _request: principal)
    audits: list[dict[str, Any]] = []
    monkeypatch.setattr(v1_semantic, "audit_operation", lambda **kwargs: audits.append(kwargs))
    v1_query._QUERY_SESSIONS.clear()
    app = FastAPI()
    app.include_router(v1_semantic.router, prefix="/api/v1")
    app.include_router(v1_query.router, prefix="/api/v1")

    @app.exception_handler(PhloApiError)
    async def api_error(_request: Request, exc: PhloApiError):
        return JSONResponse(error_envelope(exc), status_code=exc.status_code)

    with TestClient(app) as client:
        yield client, engine, tmp_path, audits
    v1_query._QUERY_SESSIONS.clear()


def _define(project: Path, text: str = LAYER) -> None:
    (project / "semantic").mkdir(exist_ok=True)
    (project / "semantic" / "shop.yml").write_text(text)


def test_without_definitions_the_layer_is_off(semantic_api) -> None:
    client, engine, _, _ = semantic_api
    catalog = client.get("/api/v1/semantic?env=prod")
    assert catalog.status_code == 200
    assert catalog.json()["configured"] is False
    query = client.post("/api/v1/semantic/query?env=prod", json={"metrics": ["revenue"]})
    assert query.status_code == 404
    assert engine.ran == []


def test_catalogue_lists_metrics_and_their_dimensions(semantic_api) -> None:
    client, _, project, _ = semantic_api
    _define(project)
    body = client.get("/api/v1/semantic?env=prod").json()
    assert body["configured"] is True
    assert body["files"] == ["semantic/shop.yml"]
    assert [metric["name"] for metric in body["metrics"]] == ["revenue", "order_volume", "aov"]
    revenue = body["metrics"][0]
    assert revenue["models"] == ["orders"]
    assert {"status", "ordered_at", "region", "customer"} <= set(revenue["dimensions"])
    region = next(item for item in body["dimensions"] if item["name"] == "region")
    assert region == {
        "name": "region",
        "model": "customers",
        "type": "categorical",
        "label": None,
        "description": "Sales region",
        "time_granularity": None,
    }


def test_query_runs_on_the_engine_read_only_path(semantic_api) -> None:
    client, engine, project, audits = semantic_api
    _define(project)
    response = client.post(
        "/api/v1/semantic/query?env=prod",
        json={"metrics": ["revenue", "aov"], "dimensions": ["region"], "order_by": ["region"]},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["engine"] == "example" and body["dialect"] == "duckdb"
    assert body["rows"] == [
        {"region": "EU", "revenue": "100.0", "aov": "50.0"},
        {"region": "US", "revenue": "30.0", "aov": "30.0"},
    ]
    assert [(column["name"], column["kind"]) for column in body["columns"]] == [
        ("region", "dimension"),
        ("revenue", "metric"),
        ("aov", "metric"),
    ]
    assert engine.validated == [body["sql"]]
    assert [audit["result"]["outcome"] for audit in audits] == ["received", "completed"]


def test_compile_and_semantic_sql_in_the_request(semantic_api) -> None:
    client, engine, project, _ = semantic_api
    _define(project)
    compiled = client.post(
        "/api/v1/semantic/compile?env=prod",
        json={"sql": "SELECT status, order_volume FROM semantic.metrics"},
    )
    assert compiled.status_code == 200, compiled.text
    assert compiled.json()["sql"].startswith("WITH ")
    assert engine.ran == []
    bad = client.post(
        "/api/v1/semantic/query?env=prod",
        json={"metrics": ["revenue"], "where": ["lower(region) = 'eu'"]},
    )
    assert bad.status_code == 422
    assert "uses lower" in bad.json()["error"]["message"]


def test_query_page_answers_semantic_sql(semantic_api) -> None:
    client, engine, project, _ = semantic_api
    _define(project)
    submitted = client.post(
        "/api/v1/queries?env=prod",
        json={"sql": "SELECT region, revenue FROM semantic.metrics ORDER BY revenue DESC"},
    )
    assert submitted.status_code == 202, submitted.text
    for _ in range(100):
        result = client.get(f"/api/v1/queries/{submitted.json()['id']}?env=prod").json()
        if result["status"] in {"completed", "failed"}:
            break
        time.sleep(0.05)
    assert result["status"] == "completed", result
    assert result["result"]["rows"][0] == {"region": "EU", "revenue": "100.0"}
    assert 'FROM "marts"."orders"' in engine.ran[-1][0]
    refused = client.post(
        "/api/v1/queries?env=prod", json={"sql": "SELECT * FROM semantic.metrics"}
    )
    assert refused.status_code == 422
    assert "Semantic query" in json.dumps(refused.json())


def test_invalid_definitions_are_reported_not_ignored(semantic_api) -> None:
    client, _, project, _ = semantic_api
    _define(project, "metrics:\n  - {name: m, type: simple, measure: missing}\n")
    response = client.get("/api/v1/semantic?env=prod")
    assert response.status_code == 422
    assert "unknown measure" in response.json()["error"]["message"]


def test_a_metric_filter_the_compiler_refuses_is_a_definition_error(semantic_api) -> None:
    client, _, project, _ = semantic_api
    _define(
        project,
        LAYER + '  - {name: odd, type: simple, measure: order_total, filter: "nope(status) = 1"}\n',
    )
    response = client.get("/api/v1/semantic?env=prod")
    assert response.status_code == 422
    assert "metric 'odd'" in response.json()["error"]["message"]
