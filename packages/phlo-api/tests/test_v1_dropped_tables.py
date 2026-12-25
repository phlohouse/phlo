"""Listing dropped tables, and bringing one back from the page that lists them."""

from __future__ import annotations

import json
import time

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from phlo.capabilities import TableNameTaken
from phlo.exceptions import PhloConfigError
from phlo.security.access_policy import parse_access_policies

from phlo_api import dropped_tables, sql_access
from phlo_api.api import v1_assets, v1_dropped_tables
from phlo_api.errors import PhloApiError, error_envelope

ROW = {
    "drop_id": "7",
    "dropped_at": "2026-12-25T13:17:05+00:00",
    "dropped_by": "ada",
    "kept_until": None,
    "name_taken": False,
}


@pytest.fixture
def undone(monkeypatch) -> list[dict]:
    """What the table store was asked to bring back."""
    asked: list[dict] = []

    def undrop(table, **how):
        asked.append({"table": table, **how})
        return how["as_name"] or table

    monkeypatch.setattr(dropped_tables, "undrop", undrop)
    return asked


@pytest.fixture
def client(monkeypatch, tmp_path, data_access, undone):
    """For an analyst who may query ``gold`` and ``raw``, and change ``gold``."""
    rules = (
        ("analyst", "dataset.query", "gold.*"),
        ("analyst", "dataset.query", "raw.*"),
        ("analyst", "dataset.write", "gold.*"),
    )
    monkeypatch.setenv(
        "PHLO_V1_ENVIRONMENTS",
        json.dumps({"prod": {"dagster_location": "prod", "nessie_ref": "main"}}),
    )
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setattr(
        v1_dropped_tables, "access_of", lambda _request, env: data_access(*rules, env=env)
    )

    async def declared(_location):
        from phlo_api.data_changes import DeclaredTable

        return [DeclaredTable("gold.pay", "payroll", True, ())]

    monkeypatch.setattr(v1_assets, "declared_tables", declared)
    app = FastAPI()
    app.include_router(v1_dropped_tables.router, prefix="/api/v1")

    @app.exception_handler(PhloApiError)
    async def api_error(_request: Request, exc: PhloApiError):
        return JSONResponse(error_envelope(exc), status_code=exc.status_code)

    with TestClient(app) as test_client:
        yield test_client


def _restore(client: TestClient, table: str, as_name: str | None = None):
    body = {"table": table, "drop_id": "7", "as_name": as_name}
    return client.post("/api/v1/dropped-tables/restore?env=prod", json=body)


def test_the_list_has_the_tables_that_you_may_know_of(client, monkeypatch):
    asked = []

    def report(days, *, ref, shown):
        asked.append((days, ref))
        names = ["gold.items", "raw.orders", "hr.pay"]
        return [{"table": name, **ROW} for name in names if shown(name)]

    monkeypatch.setattr(v1_dropped_tables, "dropped_report", report)
    page = client.get("/api/v1/dropped-tables?env=prod&days=90").json()
    assert [(row["table"], row["may_restore"]) for row in page["items"]] == [
        ("gold.items", True),
        ("raw.orders", False),
    ]
    assert (page["unavailable"], asked) == (None, [(90, "main")])


def test_a_store_that_cannot_says_so_and_a_broken_one_is_not_an_empty_list(client, monkeypatch):
    def cannot(*_args, **_kwargs):
        raise PhloConfigError(message="The shelf cannot.")

    monkeypatch.setattr(v1_dropped_tables, "dropped_report", cannot)
    page = client.get("/api/v1/dropped-tables?env=prod").json()
    assert (page["unavailable"], page["items"]) == ("The shelf cannot.", [])
    monkeypatch.setattr(v1_dropped_tables, "dropped_report", lambda *_a, **_k: 1 / 0)
    assert client.get("/api/v1/dropped-tables?env=prod").status_code == 503


def test_bringing_one_back_is_noted_with_the_person(client, undone, tmp_path):
    assert _restore(client, "gold.items").json() == {"env": "prod", "table": "gold.items"}
    assert undone == [
        {"table": "gold.items", "as_name": None, "drop_id": "7", "by": "alice", "ref": "main"}
    ]
    lines = (tmp_path / ".phlo/audit/operations.jsonl").read_text().splitlines()
    assert [json.loads(line)["result"]["outcome"] for line in lines] == ["started", "made"]
    assert _restore(client, "gold.items", "gold.items_before").json()["table"] == (
        "gold.items_before"
    )


@pytest.mark.parametrize(
    ("table", "as_name", "status", "why"),
    [
        ("raw.orders", None, 403, "may not change raw.orders"),
        ("raw.orders", "gold.orders", 403, "may not change raw.orders"),
        ("gold.items", "raw.items", 403, "may not change raw.items"),
        ("gold.items", "gold.pay", 403, "needs an approval"),
        ("gold.items", "Gold; DROP", 422, "as_name"),
        # DuckLake reads three parts as a catalogue and a table.
        ("gold.items.pay", None, 422, "table"),
        ("gold..pay", None, 422, "table"),
    ],
)
def test_who_may_not_changes_nothing(client, undone, table, as_name, status, why):
    refused = _restore(client, table, as_name)
    assert (refused.status_code, why in refused.text) == (status, True), refused.text
    assert undone == []


def test_the_list_offers_only_what_would_work(client, monkeypatch):
    from types import SimpleNamespace

    from phlo_api import data_changes

    def may() -> list[bool]:
        page = client.get("/api/v1/dropped-tables?env=prod").json()
        return [row["may_restore"] for row in page["items"]]

    monkeypatch.setattr(
        v1_dropped_tables,
        "dropped_report",
        lambda _days, **_how: [{"table": "gold.people", **ROW}, {"table": "gold.items", **ROW}],
    )
    monkeypatch.setattr(sql_access, "project_policies", lambda: HIDES_EMAIL)
    assert may() == [False, True]
    monkeypatch.setattr(
        data_changes, "get_operational_settings", lambda: SimpleNamespace(protect_main=True)
    )
    assert may() == [False, False]


HIDES_EMAIL = parse_access_policies(
    {
        "access_policies": [
            {"table": "gold.people", "except_users": ["ada"], "column_masks": {"email": "NULL"}}
        ]
    }
)


def test_another_name_does_not_show_what_is_hidden(client, monkeypatch, undone):
    monkeypatch.setattr(sql_access, "project_policies", lambda: HIDES_EMAIL)
    refused = _restore(client, "gold.people", "gold.people_before")
    assert (refused.status_code, "hidden from you" in refused.text) == (403, True)
    assert undone == []


def test_a_protected_main_stays_as_it_is(client, monkeypatch, undone):
    from types import SimpleNamespace

    from phlo_api import data_changes

    monkeypatch.setattr(
        data_changes, "get_operational_settings", lambda: SimpleNamespace(protect_main=True)
    )
    assert _restore(client, "gold.items").status_code == 403
    assert undone == []


@pytest.mark.parametrize(
    ("problem", "status", "code"),
    [
        (TableNameTaken("It is taken."), 409, "table_name_taken"),
        (LookupError("It is gone."), 404, "dropped_table_gone"),
        (PermissionError("Not here."), 403, "main_is_protected"),
        (PhloConfigError(message="The shelf cannot."), 501, "undrop_unsupported"),
    ],
)
def test_why_it_did_not_work(client, monkeypatch, problem, status, code):
    def fail(*_args, **_kwargs):
        raise problem

    monkeypatch.setattr(dropped_tables, "undrop", fail)
    refused = _restore(client, "gold.items")
    assert refused.status_code == status, refused.text
    assert code in refused.text


def test_a_large_table_goes_on_after_the_wait(client, monkeypatch):
    done = []

    def slow(table, **_how):
        time.sleep(0.2)
        done.append(table)
        return table

    monkeypatch.setattr(dropped_tables, "undrop", slow)
    monkeypatch.setattr(v1_dropped_tables, "CHANGE_SECONDS", 0.01)
    waiting = _restore(client, "gold.items")
    assert (waiting.status_code, "Phlo goes on with it" in waiting.text) == (503, True)
    time.sleep(0.3)
    assert done == ["gold.items"]
