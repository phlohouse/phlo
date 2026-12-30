"""Changing tables with SQL, on the Query page and in notebooks."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from phlo.capabilities import AuthPrincipal
from phlo.capabilities.read_only_query import (
    ReadOnlyQueryInvalid,
    ReadOnlyQueryLimitExceeded,
    ReadOnlyQueryRejected,
)
from phlo.capabilities.sql_write import SqlChangeResult
from phlo.security.access_policy import parse_access_policies
from phlo.table_checks import TableCheck, not_empty, table_checks_metadata

from phlo_api import checks_after_change, data_changes, query_history, sql_access
from phlo_api.api import v1_assets, v1_notebooks, v1_query
from phlo_api.errors import BackendUnavailableError, ConflictError, PhloApiError, error_envelope
from phlo_api.notebook_runner import CellWork, run_cell
from phlo_api.sql_access import QueryDeniedError

CHECKS = [
    not_empty("gold.items", "id"),
    not_empty("gold.items", "amount"),
    TableCheck("slow", "The test slow", "SELECT 1 FROM gold.items WHERE slow;"),
]


class _Engine:
    sql_dialect = "duckdb"
    display_name = "Example"

    def scope(self, _env, _ref):
        return "lake"

    def validate(self, sql, _scope):
        if "SELECT" not in sql.upper():
            raise ReadOnlyQueryInvalid("Only queries here.")
        return sql

    async def run(self, sql, **_kwargs):
        if "broken_rows" in sql:
            if "slow" in sql:
                raise ReadOnlyQueryRejected("No.")
            return {"columns": [], "rows": [{"broken_rows": 2 if "amount" in sql else 0}]}
        return {"columns": [], "rows": [], "has_more": False}


class _Writer:
    sql_dialect = "duckdb"
    display_name = "Example"

    def __init__(self) -> None:
        self.made: list[tuple[str, str]] = []
        self.fails: Exception | None = None

    async def change(self, change, *, by, **_kwargs):
        if self.fails:
            raise self.fails
        self.made.append((change.sql, by.person))
        return SqlChangeResult(rows=2)


def _node(relation: str, name: str, *, approve: bool = False, checks=()) -> dict:
    return {
        "assetKey": {"path": [name]},
        "metadataEntries": [
            {"label": "phlo/relation", "text": relation},
            *({"label": key, "text": text} for key, text in table_checks_metadata(checks).items()),
        ],
        "tags": [{"key": "phlo/approve", "value": "required"}] if approve else [],
    }


@pytest.fixture
def writer(monkeypatch, tmp_path) -> _Writer:
    """An engine that can write, in a project where two tables have a pipeline."""
    monkeypatch.setenv(
        "PHLO_V1_ENVIRONMENTS",
        json.dumps({"prod": {"dagster_location": "prod", "nessie_ref": "main"}}),
    )
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv("PHLO_V1_QUERY_SINGLE_REPLICA", "1")
    monkeypatch.setenv("PHLO_V1_QUERY_SINGLE_PROCESS", "1")
    fake = _Writer()

    async def nodes(_location):
        return [
            _node("gold.daily", "daily_sales"),
            _node("gold.pay", "payroll", approve=True),
            _node("gold.items", "items", checks=CHECKS),
        ]

    async def version(_table, _ref):
        return "7"

    monkeypatch.setattr(v1_assets, "_read_asset_nodes", nodes)
    monkeypatch.setattr(data_changes, "resolve_sql_write", lambda _name: fake)

    async def drop(table, _ref):
        return f"drop of {table}"

    monkeypatch.setattr(data_changes, "_version", version)
    monkeypatch.setattr(data_changes, "drop_just_made", drop)
    return fake


@pytest.fixture
def client(writer, monkeypatch, data_access):
    """The Query page's API, for an analyst who may read all and change ``gold``."""
    rules = (("analyst", "table.query", "*"), ("analyst", "table.write", "gold.*"))
    who = AuthPrincipal(subject="alice", principal_type="user", groups=())
    monkeypatch.setattr(v1_query, "get_request_principal", lambda _request: who)
    monkeypatch.setattr(v1_query, "access_of", lambda _request, env: data_access(*rules, env=env))
    monkeypatch.setattr(v1_query, "resolve_read_only_query", lambda: ("example", _Engine()))
    monkeypatch.setattr(v1_query, "resolve_sql_write", lambda _name: writer)
    v1_query._QUERY_SESSIONS.clear()
    app = FastAPI()
    app.include_router(v1_query.router, prefix="/api/v1")

    @app.exception_handler(PhloApiError)
    async def api_error(_request: Request, exc: PhloApiError):
        return JSONResponse(error_envelope(exc), status_code=exc.status_code)

    with TestClient(app) as test_client:
        yield test_client
    v1_query._QUERY_SESSIONS.clear()


def _submit(client: TestClient, sql: str, **more):
    return client.post("/api/v1/queries?env=prod", json={"sql": sql, **more})


def _run(client: TestClient, sql: str) -> dict:
    response = _submit(client, sql)
    assert response.status_code == 202, response.text
    for _ in range(100):
        result = client.get(f"/api/v1/queries/{response.json()['id']}?env=prod").json()
        if result["status"] not in {"queued", "running", "cancelling"}:
            return result
        time.sleep(0.01)
    raise AssertionError("The change did not end.")


def _audited(tmp_path) -> list[dict]:
    lines = (tmp_path / ".phlo" / "audit" / "operations.jsonl").read_text().splitlines()
    return [item for item in map(json.loads, lines) if item["operation"] == "data.change"]


def test_a_change_says_what_it_did_and_is_noted(client, writer, tmp_path):
    result = _run(client, "UPDATE gold.notes SET x = 'secret' WHERE id IN (SELECT id FROM raw.a)")
    assert result["status"] == "completed", result
    assert result["said"] == "Changed 2 rows in gold.notes."
    assert result["warning"] is None
    assert result["result"] == {"columns": [], "rows": [], "has_more": False}
    assert result["change"] == {
        "kind": "update",
        "target": "gold.notes",
        "becomes": None,
        "rows": 2,
        "written_by": None,
        "version_before": "7",
        "drop_id": None,
        "query": None,
        "checks": [],
    }
    assert [person for _, person in writer.made] == ["alice"]
    started, made = _audited(tmp_path)
    assert started["result"]["outcome"] == "started"
    assert made["result"] == {"outcome": "made", "rows": 2, "version_before": "7"}
    assert made["subject"] == "alice"
    assert made["target"] == "prod:main:gold.notes"
    assert made["payload"]["reads"] == ["raw.a"]
    assert "secret" not in json.dumps(made)


def test_a_table_that_a_pipeline_writes_comes_with_a_warning(client):
    warning = _run(client, "DELETE FROM gold.daily")["warning"]
    assert warning == "daily_sales writes this table, so its next run can overwrite your change."
    assert "makes it again" in _run(client, "DROP TABLE gold.daily")["warning"]


def test_the_tables_checks_run_after_a_change(client):
    result = _run(client, "DELETE FROM gold.items WHERE id = 1")

    assert result["status"] == "completed"
    assert [(c["name"], c["passed"], c["rows"]) for c in result["change"]["checks"]] == [
        ("id_not_empty", True, 0),
        ("amount_not_empty", False, 2),
        ("slow", None, None),
    ]
    assert result["change"]["checks"][2]["reason"] == "The query engine could not run it."
    # What is gone or has another name has nothing to check.
    assert _run(client, "DROP TABLE gold.items")["change"]["checks"] == []


def test_a_dropped_table_comes_back_through_the_store(client, writer, monkeypatch, tmp_path):
    asked = []

    async def bring_back(table, **how):
        asked.append((table, how["by"], how["ref"]))
        return table

    monkeypatch.setattr(data_changes, "bring_back", bring_back)
    dropped = _run(client, "DROP TABLE gold.items")
    assert dropped["change"]["drop_id"] == "drop of gold.items"
    back = _run(client, "UNDROP TABLE gold.items")
    assert (back["status"], back["said"]) == ("completed", "Brought back the table gold.items.")
    # Its own checks run, as after any other change, and no engine sees the SQL.
    assert len(back["change"]["checks"]) == len(CHECKS)
    assert [sql for sql, _ in writer.made] == ["DROP TABLE gold.items"]
    assert asked == [("gold.items", "alice", "main")]
    assert _audited(tmp_path)[-1]["payload"]["kind"] == "undrop_table"
    # What it held was approved before somebody dropped it.
    assert _run(client, "UNDROP TABLE gold.pay")["status"] == "completed"


def test_undrop_needs_write_and_nothing_hidden(client, monkeypatch):
    assert _submit(client, "UNDROP TABLE raw.a").status_code == 403
    policies = parse_access_policies(
        {
            "access_policies": [
                {"table": "gold.items", "except_users": ["ada"], "column_masks": {"amount": "NULL"}}
            ]
        }
    )
    monkeypatch.setattr(sql_access, "project_policies", lambda: policies)
    refused = _submit(client, "UNDROP TABLE gold.items")
    assert (refused.status_code, "hidden from you" in refused.text) == (403, True)


def test_a_table_that_cannot_come_back_says_why(client, monkeypatch):
    async def refuse(table, **_how):
        raise ConflictError(f"There is a table called {table} already.")

    monkeypatch.setattr(data_changes, "bring_back", refuse)
    result = _run(client, "UNDROP TABLE gold.items")
    assert (result["status"], result["error"]) == (
        "failed",
        "There is a table called gold.items already.",
    )


def test_a_rename_onto_a_table_that_needs_approval_is_refused(client, writer):
    """Regression: only the first of both names was looked up."""
    refused = _submit(client, "ALTER TABLE gold.daily RENAME TO pay")
    assert (refused.status_code, "needs an approval" in refused.text) == (403, True)
    assert writer.made == []


def test_a_check_that_would_not_see_the_data_does_not_run(client, monkeypatch):
    monkeypatch.setattr(
        sql_access,
        "project_policies",
        lambda: parse_access_policies(
            {
                "access_policies": [
                    {"table": "gold.items", "users": ["bob"], "column_masks": {"amount": "NULL"}}
                ]
            }
        ),
    )

    checks = _run(client, "DELETE FROM gold.items WHERE id = 1")["change"]["checks"]

    assert {check["reason"] for check in checks} == {
        "It reads a table with columns or rows that are hidden from you."
    }


def test_checks_stop_when_the_time_is_up_and_skip_what_you_may_not_query():
    def table_checks(may):
        return checks_after_change.TableChecks(CHECKS[:1], _Engine(), "lake", lambda _table: may)

    [late] = asyncio.run(table_checks(True).run(0))
    [barred] = asyncio.run(table_checks(False).run(5))

    assert late.reason == "There was no time left for it."
    assert barred.reason == "It reads a table that you may not query."


def test_a_table_made_by_hand_can_become_a_model(client):
    made = _run(client, "CREATE TABLE gold.new AS SELECT id FROM gold.items")
    owned = _run(client, "CREATE OR REPLACE TABLE gold.daily AS SELECT id FROM gold.items")

    assert "gold.items" in made["change"]["query"]
    assert owned["change"]["query"] is None


def test_a_new_table_counts_right_away_where_columns_are_listed(client, monkeypatch):
    forgotten = []
    monkeypatch.setattr(data_changes.engine_columns, "forget", lambda: forgotten.append(True))

    _run(client, "INSERT INTO gold.a VALUES (1)")
    assert forgotten == []
    _run(client, "CREATE TABLE gold.new AS SELECT id FROM gold.items")
    assert forgotten == [True]


@pytest.mark.parametrize(
    ("sql", "status", "why"),
    [
        ("INSERT INTO raw.a SELECT 1", 403, "You may not change raw.a as analyst."),
        ("CREATE SCHEMA team", 403, "You may not change the schema team as analyst."),
        ("DELETE FROM gold.pay", 403, "needs an approval"),
        ("ALTER TABLE gold.a RENAME TO pay", 403, "needs an approval"),
        ("COPY gold.a TO 'x.csv'", 422, "not allowed here"),
    ],
)
def test_what_is_refused_never_reaches_the_engine(client, writer, sql, status, why):
    refused = _submit(client, sql)
    assert refused.status_code == status, refused.text
    assert why in refused.text
    assert writer.made == []


def test_a_change_needs_to_read_what_it_reads(client, writer, monkeypatch, data_access):
    access = data_access(("analyst", "table.write", "gold.*"))
    monkeypatch.setattr(v1_query, "access_of", lambda _request, _env: access)
    assert _submit(client, "INSERT INTO gold.a SELECT * FROM hr.pay").status_code == 403
    # Which rows to change is read from the table itself.
    assert _submit(client, "DELETE FROM gold.a WHERE x = 1").status_code == 403
    assert _run(client, "INSERT INTO gold.a VALUES (1)")["status"] == "completed"
    assert len(writer.made) == 1


def test_who_only_means_to_read_changes_nothing(client, writer):
    assert _submit(client, "DELETE FROM gold.a", read_only=True).status_code == 422
    assert _submit(client, "SELECT 1", read_only=True).status_code == 202
    explained = client.post("/api/v1/queries/explain?env=prod", json={"sql": "DELETE FROM gold.a"})
    assert explained.status_code == 422
    assert writer.made == []


def test_an_engine_that_only_reads_says_so(client, monkeypatch):
    assert client.get("/api/v1/query/engines?env=prod").json()["items"][0]["can_write"] is True
    monkeypatch.setattr(data_changes, "resolve_sql_write", lambda _name: None)
    refused = _submit(client, "DELETE FROM gold.a")
    assert refused.status_code == 422
    assert "only be read through Example" in refused.text


def test_nobody_changes_a_protected_main(client, monkeypatch, writer):
    class Settings:
        protect_main = True

    monkeypatch.setattr(data_changes, "get_operational_settings", Settings)
    refused = _submit(client, "DELETE FROM gold.a")
    assert (refused.status_code, refused.json()["error"]["code"]) == (403, "main_is_protected")
    assert writer.made == []


def test_nothing_is_changed_while_approvals_cannot_be_read(client, monkeypatch, writer):
    async def down(_location):
        raise BackendUnavailableError("offline")

    monkeypatch.setattr(v1_assets, "_read_asset_nodes", down)
    assert _submit(client, "DELETE FROM gold.a").status_code == 503
    assert writer.made == []


def test_a_change_that_fails_or_takes_too_long_says_why(client, writer, tmp_path):
    writer.fails = ReadOnlyQueryRejected("Example rejected the change: no such column.")
    failed = _run(client, "DELETE FROM gold.a")
    assert (failed["status"], failed["said"]) == ("failed", None)
    assert failed["error"] == "Example rejected the change: no such column."
    writer.fails = ReadOnlyQueryLimitExceeded("too long")
    assert "Look at the table" in _run(client, "DELETE FROM gold.a")["error"]
    outcomes = [item["result"]["outcome"] for item in _audited(tmp_path)]
    assert outcomes == ["started", "failed", "started", "stopped"]


def test_a_change_that_could_not_be_kept_is_still_made(client, monkeypatch):
    def full(**_kwargs):
        raise OSError("disk full")

    class Settings:
        api_database_url = "postgresql://db"

    monkeypatch.setattr(v1_query, "get_process_settings", Settings)
    monkeypatch.setattr(query_history, "persist_query_execution", full)
    result = _run(client, "DELETE FROM gold.a")
    assert (result["status"], result["evidence_available"]) == ("completed", False)


def test_a_kept_change_shows_what_it_did(client, monkeypatch):
    kept: dict = {}

    class Settings:
        api_database_url = "postgresql://db"

    monkeypatch.setattr(v1_query, "get_process_settings", Settings)
    monkeypatch.setattr(
        query_history, "persist_query_execution", lambda **values: kept.update(values)
    )
    before = _run(client, "DELETE FROM gold.daily")
    record = {
        "nessie_ref": "main",
        "statement": kept["statement"],
        "result": json.loads(json.dumps(kept["result"])),
        "completed_at": datetime.fromisoformat(before["updated_at"]),
        "engine": "example",
    }
    monkeypatch.setattr(query_history, "load_query_execution", lambda *_args: record)
    v1_query._QUERY_SESSIONS.clear()
    after = client.get(f"/api/v1/queries/{before['id']}?env=prod").json()
    for field in ("said", "warning", "change", "result"):
        assert after[field] == before[field]


def test_a_change_can_be_saved_as_a_query(client):
    def save(sql: str) -> int:
        return client.post(
            "/api/v1/queries/saved?env=prod",
            json={"env": "prod", "name": "Tidy", "sql": sql},
            headers={"Idempotency-Key": sql},
        ).status_code

    assert save("DELETE FROM gold.a") < 300
    assert save("ATTACH 'x.db'") == 422


def test_a_token_for_reading_changes_nothing(data_access):
    from dataclasses import replace

    access = data_access()
    access.require_write({"gold.a"})
    with pytest.raises(QueryDeniedError, match="token may only read"):
        replace(access, only_reads=True).require_write({"gold.a"})


@pytest.mark.parametrize(
    ("scopes", "withheld"),
    [([], False), (["lakehouse:read"], True), (["lakehouse:operate"], False), (["admin"], False)],
)
def test_a_token_goes_no_further_than_its_scopes(monkeypatch, scopes, withheld):
    from phlo_api.api import operation_controls

    who = AuthPrincipal(
        subject="ci", principal_type="service", groups=("admins",), claims={"scope": scopes}
    )
    monkeypatch.setattr(operation_controls, "get_request_principal", lambda _request: who)
    assert operation_controls.token_withholds(None, "lakehouse:operate") is withheld


def test_a_notebook_cell_changes_tables_without_a_result_name(writer, monkeypatch, data_access):
    from phlo_api.settings import get_deployment_settings

    monkeypatch.setattr(
        v1_notebooks, "query_engine", lambda _env, _name=None: ("example", _Engine(), "lake")
    )
    access = data_access(
        ("analyst", "table.query", "*"),
        ("editor", "*", "gold.*"),
        roles=("analyst", "editor"),
    )
    query = v1_notebooks.sql_rows(get_deployment_settings(), access)

    class Registry:
        def cancelled(self, _record):
            return False

        async def given_rows(self, _record, _name):
            return None

    def cell(sql: str):
        work = CellWork("sql", sql, None)
        return asyncio.run(
            # Reason: a SQL cell needs only this much of the registry.
            run_cell(Registry(), None, work, env="prod", query=query, timeout=5)  # ty: ignore[invalid-argument-type]
        )

    done = cell("INSERT INTO gold.daily SELECT 1")
    assert done.status == "ok"
    assert [(output.name, output.text) for output in done.outputs] == [
        ("stdout", "Added 2 rows to gold.daily.\n"),
        (
            "stderr",
            "daily_sales writes this table, so its next run can overwrite your change.\n",
        ),
    ]
    assert [output.text for output in cell("DELETE FROM gold.items").outputs] == [
        "Deleted 2 rows from gold.items. 1 check passed.\n",
        "1 of 3 checks failed: amount is never empty (2 rows). "
        "1 check did not run. The query engine could not run it. "
        "items writes this table, so its next run can overwrite your change.\n",
    ]
    assert cell("SELECT 1").outputs[0].text == "SQL cells need a result name."
    # The role in use counts for changes too.
    cell("USE ROLE analyst")
    with pytest.raises(QueryDeniedError, match="gold.daily as analyst"):
        cell("DELETE FROM gold.daily")
    assert len(writer.made) == 2


@pytest.mark.parametrize(
    ("noted", "person"),
    [
        ({"trino_user": "person:ann@x.org"}, "ann@x.org"),
        ({"trino_user": "phlo-dagster"}, None),
        ({"phlo.changed_by": "ann@x.org"}, "ann@x.org"),
    ],
)
def test_the_history_names_who_changed_a_table_with_sql(noted, person):
    from phlo_api.api.v1_assets import _snapshot_summary

    snapshot = SimpleNamespace(summary=SimpleNamespace(additional_properties=noted))
    assert _snapshot_summary(snapshot).get("phlo.changed_by") == person
    assert _snapshot_summary(SimpleNamespace(summary=None)) == {}
