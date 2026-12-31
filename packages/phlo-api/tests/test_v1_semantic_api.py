"""HTTP contracts for the semantic layer: catalogue, compile, query and semantic SQL."""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from phlo.capabilities import AuthPrincipal
from phlo.capabilities.read_only_query import (
    ReadOnlyQueryInvalid,
    ReadOnlyQueryRejected,
    ReadOnlyQueryUnavailable,
)
from phlo.security.access_policy import parse_access_policies
from phlo.security.reader import Reader

from phlo_api.activity import Table
from phlo_api.api import v1_home, v1_query, v1_semantic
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
    app.include_router(v1_home.router, prefix="/api/v1")
    app.include_router(v1_query.router, prefix="/api/v1")

    @app.exception_handler(PhloApiError)
    async def api_error(_request: Request, exc: PhloApiError):
        return JSONResponse(error_envelope(exc), status_code=exc.status_code)

    with TestClient(app) as client:
        yield client, engine, tmp_path, audits
    v1_query._QUERY_SESSIONS.clear()


def _define(project: Path, text: str = LAYER) -> None:
    (project / "domains/shop/metrics").mkdir(parents=True, exist_ok=True)
    (project / "domains/shop/metrics" / "shop.yml").write_text(text)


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
    assert body["files"] == ["domains/shop/metrics/shop.yml"]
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
    # First whether the key of the joined table is unique, and then the metrics.
    assert engine.validated[1:] == [body["sql"]]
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


LOADED = datetime(2026, 2, 6, tzinfo=UTC)


@pytest.fixture
def home(semantic_api, monkeypatch: pytest.MonkeyPatch):
    """The endpoint, and the tables phlo says it loaded."""
    client, engine, project, _ = semantic_api
    tables = {
        "orders": Table(
            domain="Sales",
            owner="Sales",
            late=False,
            loaded=True,
            feeds=[],
            relation="lake.marts.orders",
            updated_at=LOADED,
        )
    }

    async def inventory(*_args: Any) -> dict[str, Table]:
        return tables

    monkeypatch.setattr(v1_home, "inventory", inventory)
    v1_home.forget()
    _define(project)

    def read() -> dict[str, Any]:
        response = client.get("/api/v1/home/graphs?env=prod")
        assert response.status_code == 200, response.text
        return response.json()

    yield read, engine, project, tables
    v1_home.forget()


def _choose(project: Path, text: str) -> None:
    (project / "observatory").mkdir(exist_ok=True)
    (project / "observatory/home.yml").write_text(text)


def _parts(view: dict[str, Any]) -> list[tuple[str, float | None]]:
    return [(part["name"], part["value"]) for part in view["parts"]]


def test_home_picks_the_first_metrics_and_holds_every_day_up_to_the_newest(home) -> None:
    read, _, _, _ = home
    body = read()
    assert (body["total"], body["chosen"]) == (3, False)
    revenue, volume, _ = body["graphs"]
    assert revenue["by_day"][-3:] == [
        {"day": "2026-02-03", "value": None},
        {"day": "2026-02-04", "value": None},
        {"day": "2026-02-05", "value": 30.0},
    ]
    assert volume["by_day"][-3]["value"] == 1.0
    # The order of 3 January is more than four weeks before the newest one.
    assert len(volume["by_day"]) == 28 and volume["by_day"][0]["day"] == "2026-01-09"


def test_home_leaves_out_days_that_have_not_come(home) -> None:
    read, engine, _, _ = home
    engine.connection.execute(
        "INSERT INTO marts.orders VALUES (9, 10, 'done', 5.0, TIMESTAMP '2999-01-01')"
    )
    assert read()["graphs"][0]["by_day"][-1]["day"] == "2026-02-05"


def _more_orders(engine: _DuckEngine) -> None:
    engine.connection.execute(
        """
        INSERT INTO marts.customers VALUES (12, 'Asia'), (13, NULL);
        INSERT INTO marts.orders VALUES
          (4, 12, 'done', 70.0, TIMESTAMP '2026-02-04'),
          (5, 13, 'done', 5.0, TIMESTAMP '2026-02-04'),
          (6, 10, 'done', 900.0, TIMESTAMP '2026-01-20');
        """
    )


def test_a_metric_that_adds_up_is_split_with_the_largest_part_first(home) -> None:
    read, engine, _, _ = home
    _more_orders(engine)
    (split,) = read()["graphs"][3:]
    assert split["graph"] == {
        "metric": "revenue",
        "by": "region",
        "title": None,
        "days": None,
        "order": None,
        "most": None,
        "share": False,
    }
    assert (split["since"], split["until"]) == ("2026-01-30", "2026-02-05")
    assert (split["order"], split["steps"], split["adds_up"]) == ("largest", False, True)
    # The 900 is from before those seven days, and `status` has only one value.
    assert _parts(split) == [("Asia", 70.0), ("US", 30.0), ("Empty", 5.0)]


def _by_the_hour(engine: _DuckEngine, project: Path) -> None:
    """An average comes first, and orders at 2, 9, 10 and 12 o'clock."""
    first = "  - {name: aov, type: ratio, numerator: revenue, denominator: order_volume}\n"
    text = LAYER.replace(first, "").replace("metrics:\n", f"metrics:\n{first}")
    _define(
        project,
        text.replace(
            "      - {name: status}\n",
            "      - {name: hour_of_day, expr: extract(hour from ordered_at)}\n"
            "      - {name: status}\n",
        ),
    )
    engine.connection.execute(
        """
        DELETE FROM marts.orders;
        INSERT INTO marts.orders VALUES
          (1, 10, 'done', 40.0, TIMESTAMP '2026-02-04 09:00'),
          (2, 10, 'done', 90.0, TIMESTAMP '2026-02-04 10:00'),
          (3, 10, 'done', 20.0, TIMESTAMP '2026-02-05 12:00'),
          (4, 10, 'open', 10.0, TIMESTAMP '2026-02-05 02:00'),
          (5, 11, 'sent', 10.0, TIMESTAMP '2026-02-05 02:00');
        """
    )


def test_an_average_is_shown_hour_after_hour_and_rows_are_shared_out(home) -> None:
    read, engine, project, _ = home
    _by_the_hour(engine, project)
    hours, statuses = read()["graphs"][3:]
    assert (hours["graph"]["metric"], hours["graph"]["by"]) == ("aov", "hour_of_day")
    assert (hours["order"], hours["steps"]) == ("name", True)
    # In the order of the clock, with a gap where nobody ordered.
    assert [name for name, _ in _parts(hours)] == ["9", "10", "11", "12"]
    assert dict(_parts(hours))["11"] is None
    # An average order value for each status says little, and how many orders have it says more.
    assert (statuses["graph"]["metric"], statuses["graph"]["share"]) == ("order_volume", True)
    assert _parts(statuses) == [("done", 60.0), ("open", 20.0), ("sent", 20.0)]


def test_home_shows_what_the_project_chose(home) -> None:
    read, engine, project, _ = home
    _more_orders(engine)
    _choose(
        project,
        """
graphs:
  - {metric: order_volume, by: region, days: 40, order: name, title: Who orders}
  - {metric: revenue, days: 3}
  - {metric: revenue, by: region, order: smallest, most: 2}
  - {metric: gone}
  - {metric: aov, by: region, share: true}
""",
    )
    body = read()
    assert body["chosen"] is True
    names, daily, smallest, gone, wrong = body["graphs"]
    assert names["graph"]["title"] == "Who orders"
    assert [name for name, _ in _parts(names)] == ["Asia", "EU", "US", "Empty"]
    assert (names["days"], names["since"], names["more"]) == (40, "2025-12-28", False)
    assert [day["day"] for day in daily["by_day"]] == ["2026-02-04", "2026-02-05"]
    assert [name for name, _ in _parts(smallest)] == ["Empty", "US"]
    assert smallest["more"] is True
    assert gone["said"] == "There is no metric called gone."
    assert "does not add up" in wrong["said"]


def test_a_home_file_that_chooses_none_and_one_that_is_wrong(home, semantic_api) -> None:
    read, _, project, _ = home
    _choose(project, "graphs: []\n")
    assert (read()["chosen"], read()["graphs"]) == (True, [])
    _choose(project, "# Observatory picks them.\n")
    assert read()["chosen"] is False
    _choose(project, "graphs:\n  - {metric: revenue, dayz: 3}\n")
    refused = semantic_api[0].get("/api/v1/home/graphs?env=prod")
    assert refused.status_code == 422
    assert "observatory/home.yml" in refused.text and "dayz" in refused.text


def test_a_graph_can_be_tried_before_it_is_on_home(home, semantic_api) -> None:
    client = semantic_api[0]
    tried = client.post(
        "/api/v1/home/graphs/try?env=prod", json={"metric": "revenue", "by": "region", "days": 60}
    )
    assert tried.status_code == 200, tried.text
    assert _parts(tried.json()) == [("EU", 100.0), ("US", 30.0)]
    wrong = client.post("/api/v1/home/graphs/try?env=prod", json={"metric": "revenue", "most": 2})
    assert wrong.status_code == 422


def test_metrics_are_counted_again_only_after_a_load(home) -> None:
    read, engine, project, tables = home
    read()
    asked = len(engine.ran)
    engine.connection.execute(
        "INSERT INTO marts.orders VALUES (7, 11, 'done', 1.0, TIMESTAMP '2026-02-06')"
    )
    assert read()["graphs"][0]["by_day"][-1]["day"] == "2026-02-05"
    assert len(engine.ran) == asked
    tables["orders"].updated_at = datetime(2026, 2, 7, tzinfo=UTC)
    assert read()["graphs"][0]["by_day"][-1]["day"] == "2026-02-06"
    # Other definitions are other numbers.
    asked = len(engine.ran)
    _define(project, LAYER.replace("status = 'done'", "status = 'open'"))
    assert read()["graphs"][0]["by_day"][-1] == {"day": "2026-02-03", "value": 50.0}
    assert len(engine.ran) > asked


def test_people_from_whom_something_is_hidden_get_numbers_of_their_own(
    home, monkeypatch: pytest.MonkeyPatch
) -> None:
    read, engine, _, _ = home
    policies = parse_access_policies(
        {
            "access_policies": [
                {"table": "marts.orders", "row_filter": "status = 'open'", "users": ["ana"]}
            ]
        }
    )
    who = {"name": "ana"}

    def reader() -> Reader:
        return Reader(frozenset({who["name"]}), frozenset(), frozenset())

    monkeypatch.setattr(v1_home, "current_reader", reader)
    monkeypatch.setattr(v1_home, "policies_for_reader", lambda _root: policies.for_reader(reader()))
    asked = []
    for name in ("ana", "ben", "cat", "ana"):
        who["name"] = name
        read()
        asked.append(len(engine.ran))
    # Ben and Cat see everything, so they share an answer that Ana never gets.
    assert asked[0] < asked[1] == asked[2] == asked[3]


def test_a_metric_that_cannot_be_counted_does_not_hide_the_others(home) -> None:
    read, engine, project, _ = home
    _define(
        project,
        LAYER.replace(
            "      - {name: order_count, agg: count}",
            "      - {name: order_count, agg: count}\n      - {name: lost, agg: sum, expr: gone}",
        ).replace("metrics:\n", "metrics:\n  - {name: lost_sum, type: simple, measure: lost}\n"),
    )
    run = engine.run

    async def refuse(sql, **more):
        if "gone" in sql:
            raise ReadOnlyQueryRejected("Column 'gone' does not exist.")
        return await run(sql, **more)

    engine.run = refuse
    lost, revenue, *_ = read()["graphs"]
    assert lost["by_day"] == [] and lost["said"] == "Column 'gone' does not exist."
    assert revenue["by_day"] and revenue["said"] is None


def test_home_without_a_semantic_layer(semantic_api) -> None:
    client, engine, _, _ = semantic_api
    body = client.get("/api/v1/home/graphs?env=prod").json()
    assert (body["total"], body["graphs"]) == (0, [])
    assert engine.ran == []


def test_home_says_when_the_engine_is_away(home, semantic_api) -> None:
    client, engine, _, audits = semantic_api

    async def away(sql, **_more):
        raise ReadOnlyQueryUnavailable("away")

    engine.run = away
    assert client.get("/api/v1/home/graphs?env=prod").status_code == 503
    assert [audit["result"]["outcome"] for audit in audits] == ["received", "unavailable"]


def test_a_home_without_graphs_needs_no_engine(home, semantic_api, monkeypatch) -> None:
    read, _, project, _ = home
    audits = semantic_api[3]
    _choose(project, "graphs: []\n")

    def away(*_args: Any) -> None:
        raise AssertionError("Nothing has to be counted.")

    monkeypatch.setattr(v1_home.v1_semantic, "_engine", away)
    body = read()
    assert (body["graphs"], body["chosen"], body["total"]) == ([], True, 3)
    assert audits == []
