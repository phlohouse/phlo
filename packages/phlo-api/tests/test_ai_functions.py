"""The ``ai_`` functions on the Query page and in notebooks, on a real DuckDB."""

from __future__ import annotations

import asyncio
import json
import time

import duckdb
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from phlo.ai_functions import asking
from phlo.capabilities import AuthPrincipal, clear_capabilities, register_capability
from phlo.capabilities.model_providers import ModelAnswer, ModelTurn, ModelUnavailable
from phlo.capabilities.specs import ModelProviderSpec
from phlo.capabilities.sql_write import SqlChangeResult

from phlo_api import data_changes
from phlo_api.api import v1_assets, v1_notebooks, v1_query
from phlo_api.notebook_runner import CellWork, run_cell

TOPICS = "SELECT id, ai_classify(body, ['Late', 'Broken']) AS topic FROM gold.reviews ORDER BY id"


class _Model:
    """Says "Late" for a text with that word in it."""

    title = "Stand-in"
    address = None
    needs_key = False

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.gone = False
        self.slow = 0.0

    async def models(self, _endpoint):
        return []

    async def ask(self, _endpoint, question, _on_text):
        self.asked.append(question.turns[0].text)
        await asyncio.sleep(self.slow)
        if self.gone:
            raise ModelUnavailable("Nothing answers.")
        said = json.dumps({"answer": "Late" if "late" in question.turns[0].text else "Broken"})
        return ModelAnswer(ModelTurn("model", said), read=90, wrote=10)


class _SteppedLoop(asyncio.SelectorEventLoop):
    """Its clock moves only when told to, so a busy machine cannot use up a cell's time."""

    now = 0.0

    def time(self) -> float:
        return self.now


class _Lake:
    """DuckDB as the engine that reads and as the one that writes."""

    sql_dialect = "duckdb"
    display_name = "DuckDB"

    def __init__(self) -> None:
        self.made: list[str] = []
        self.files = duckdb.connect()
        self.files.execute("CREATE SCHEMA gold")
        self.files.execute(
            "CREATE TABLE gold.reviews AS SELECT * FROM "
            "(VALUES (1, 'came late'), (2, 'cup in pieces'), (3, 'came late')) AS t(id, body)"
        )

    def scope(self, _env, _ref):
        return "lake"

    def validate(self, sql, _scope):
        return sql

    async def run(self, sql, *, limit=1000, **_kwargs):
        cursor = self.files.execute(sql)
        columns = [{"name": name, "type": str(kind)} for name, kind, *_ in cursor.description]
        names = [column["name"] for column in columns]
        rows = [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]
        return {"columns": columns, "rows": rows[:limit], "has_more": len(rows) > limit}

    async def explain(self, sql, **_kwargs):
        return await self.run(f"EXPLAIN {sql}")

    async def change(self, change, **_kwargs):
        self.made.append(change.sql)
        self.files.execute(change.sql)
        return SqlChangeResult(rows=3)


@pytest.fixture
def lake(monkeypatch, tmp_path) -> _Lake:
    monkeypatch.setenv(
        "PHLO_V1_ENVIRONMENTS",
        json.dumps({"prod": {"dagster_location": "prod", "nessie_ref": "main"}}),
    )
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv("PHLO_V1_QUERY_SINGLE_REPLICA", "1")
    monkeypatch.setenv("PHLO_V1_QUERY_SINGLE_PROCESS", "1")
    lake = _Lake()

    async def nodes(_location):
        return []

    async def version(_table, _ref):
        return None

    monkeypatch.setattr(v1_assets, "_read_asset_nodes", nodes)
    monkeypatch.setattr(data_changes, "resolve_sql_write", lambda _name: lake)
    monkeypatch.setattr(data_changes, "_version", version)
    monkeypatch.setattr(
        v1_notebooks, "query_engine", lambda _env, _name=None: ("duckdb", lake, "lake")
    )
    return lake


@pytest.fixture
def model(tmp_path):
    (tmp_path / "phlo.yaml").write_text(
        "name: shop\nassistant:\n  enabled: true\n  address: http://model/v1\n  model: small\n"
    )
    model = _Model()
    clear_capabilities("model_provider")
    register_capability("model_provider", ModelProviderSpec(name="own", provider=model))
    yield model
    clear_capabilities("model_provider")


@pytest.fixture
def client(lake, model, monkeypatch, data_access):
    who = AuthPrincipal(subject="alice", principal_type="user", groups=())
    monkeypatch.setattr(v1_query, "get_request_principal", lambda _request: who)
    monkeypatch.setattr(v1_query, "access_of", lambda _request, env: data_access(env=env))
    monkeypatch.setattr(v1_query, "resolve_read_only_query", lambda: ("duckdb", lake))
    monkeypatch.setattr(v1_query, "resolve_sql_write", lambda _name: lake)
    v1_query._QUERY_SESSIONS.clear()
    app = FastAPI()
    app.include_router(v1_query.router, prefix="/api/v1")
    with TestClient(app) as test_client:
        yield test_client
    v1_query._QUERY_SESSIONS.clear()


def _run(client: TestClient, sql: str, path: str = "/api/v1/queries", seen=None) -> dict:
    response = client.post(f"{path}?env=prod", json={"sql": sql})
    assert response.status_code == 202, response.text
    for _ in range(300):
        result = client.get(f"/api/v1/queries/{response.json()['id']}?env=prod").json()
        if result["status"] not in {"queued", "running", "cancelling"}:
            return result
        if seen is not None:
            seen.append(result["doing"])
        time.sleep(0.01)
    raise AssertionError("The query did not end.")


def test_a_query_has_the_models_answers(client, model, tmp_path):
    result = _run(client, TOPICS)
    assert result["status"] == "completed", result
    assert result["result"]["rows"] == [
        {"id": 1, "topic": "Late"},
        {"id": 2, "topic": "Broken"},
        {"id": 3, "topic": "Late"},
    ]
    assert (result["warning"], result["doing"]) == (None, None)
    assert sorted(model.asked) == ["came late", "cup in pieces"]
    # The SQL that people see later is what the person wrote.
    assert "phlo_answers" not in json.dumps(result)

    model.asked.clear()
    assert _run(client, TOPICS)["result"] == result["result"]
    assert model.asked == []


def test_a_query_says_how_far_the_model_is(client, model):
    model.slow = 0.1
    seen: list[str | None] = []
    _run(client, TOPICS, seen=seen)
    assert "The model has read 0 of 2 texts" in seen


def test_the_plan_says_how_many_texts_are_new(client, model):
    result = _run(client, TOPICS, "/api/v1/queries/explain")
    assert result["status"] == "completed", result
    assert result["warning"] == "To run this, phlo asks the model about 2 new texts."
    assert model.asked == []


def test_a_query_without_the_model_says_why(client, model, tmp_path):
    model.gone = True
    result = _run(client, TOPICS)
    assert result["status"] == "failed"
    assert "Nothing answers." in json.dumps(result)
    (tmp_path / "phlo.yaml").write_text("name: shop\n")
    assert "Flo, the AI helper, is off" in json.dumps(_run(client, TOPICS))


def test_a_new_table_gets_the_answers(client, lake, model):
    result = _run(client, f"CREATE TABLE gold.topics AS {TOPICS}")
    assert result["status"] == "completed", result
    assert lake.files.execute("SELECT topic FROM gold.topics ORDER BY id").fetchall() == [
        ("Late",),
        ("Broken",),
        ("Late",),
    ]


def test_a_change_is_not_made_when_the_model_is_gone(client, lake, model):
    model.gone = True
    assert _run(client, f"CREATE TABLE gold.topics AS {TOPICS}")["status"] == "failed"
    assert lake.made == []


def test_a_notebook_cell_shows_how_far_it_is_and_has_more_time(
    lake, model, data_access, monkeypatch
):
    from phlo_api.settings import get_deployment_settings

    lake.files.execute("INSERT INTO gold.reviews SELECT i, 'cup ' || i FROM range(10, 20) AS r(i)")
    shown: list[str] = []
    loop = _SteppedLoop()
    monkeypatch.setattr(asking, "_AT_ONCE", 1)
    monkeypatch.setattr(asking, "_TOLD_EVERY", 0)
    answer = model.ask

    async def ask(*question):
        """Take most of the cell's time, once the cell has shown the answer before."""
        before = f"The model has read {len(model.asked)} of 12 texts\n"
        give_up = time.monotonic() + 30
        while before not in shown:
            assert time.monotonic() < give_up, shown
            await asyncio.sleep(0)
        loop.now += 0.6
        return await answer(*question)

    monkeypatch.setattr(model, "ask", ask)

    class Registry:
        def cancelled(self, _record):
            return False

        async def given_rows(self, _record, _name):
            return None

        async def execute(self, _record, _source, **_kwargs):
            raise AssertionError("This cell keeps its rows.")

    query = v1_notebooks.sql_rows(get_deployment_settings(), data_access())
    done = asyncio.run(
        run_cell(
            # Reason: a SQL cell needs only this much of the registry.
            Registry(),  # ty: ignore[invalid-argument-type]
            # Reason: and no session, because it asks nothing of the kernel.
            None,  # ty: ignore[invalid-argument-type]
            CellWork("sql", f"CREATE TABLE gold.topics AS {TOPICS}", None),
            env="prod",
            query=query,
            # Less than two answers take, and more than one of them takes.
            timeout=1,
            progress=lambda result: shown.append(result.outputs[0].text),
        ),
        loop_factory=lambda: loop,
    )
    assert done.status == "ok", done
    assert "The model has read 12 of 12 texts\n" in shown


def test_a_cell_over_results_says_where_the_functions_work():
    work = CellWork("duckdb", "SELECT ai_filter(body, 'Is it late?') FROM reviews", "late")
    done = asyncio.run(
        # Reason: it is refused before anything is asked of the registry.
        run_cell(None, None, work, env="prod", query=None, timeout=1)  # ty: ignore[invalid-argument-type]
    )
    assert done.status == "error"
    assert "the SQL cell that reads the table" in done.outputs[0].text
