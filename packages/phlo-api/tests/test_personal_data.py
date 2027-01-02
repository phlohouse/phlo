"""Looking for personal data, for the page and for SHOW PERSONAL DATA."""

from __future__ import annotations

import asyncio
import re
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from phlo import model_columns
from phlo.capabilities.interfaces import AuthPrincipal
from phlo.capabilities.read_only_query import (
    ReadOnlyCatalogRelations,
    ReadOnlyQueryLimitExceeded,
    ReadOnlyQueryRejected,
)
from phlo.column_origins import ModelQuery
from phlo.plugins.observatory_settings import InMemorySettingsService
from phlo.rbac.statements import read_statements

from phlo_api import engine_columns, personal_data
from phlo_api.api import v1, v1_personal_data
from phlo_api.errors import NotFoundError, PhloApiError, error_envelope
from phlo_api.observatory_api import observatory_durable_state

_TABLES = {
    "sales.customers": {
        "id": ("bigint", [1, 2, 3]),
        "email": ("varchar", ["ann@example.com", "ben@example.com", "cat@example.com"]),
        "dob": ("date", ["1980-01-02", "1990-03-04", "1970-05-06"]),
        "note": ("varchar", ["+44 20 7946 0958", "+1-202-555-0175", "(212) 555-0147"]),
        "_dlt_id": ("varchar", ["a", "b", "c"]),
    },
    "sales.templates": {"email": ("varchar", [f"template {n}" for n in range(12)])},
}


class _Engine:
    """Answers the two queries that a look needs, as an engine would."""

    sql_dialect = "duckdb"
    display_name = "Example"

    def __init__(self) -> None:
        self.refuses: set[str] = set()
        self.too_long = False
        self.asked: list[tuple[str, int]] = []

    def scope(self, _env, _ref):
        return "lake"

    def validate(self, sql, _scope):
        return sql

    def catalog_relations(self, _scope):
        return ReadOnlyCatalogRelations(schemas="s", tables="t", columns="c")

    async def describe_table(self, *_args):
        raise NotImplementedError

    async def run(self, sql, *, limit, **_more):
        if "phlo_catalog" in sql:
            rows = [
                {
                    "table_schema": table.split(".")[0],
                    "table_name": table.split(".")[1],
                    "column_name": column,
                    "data_type": kind,
                }
                for table, columns in _TABLES.items()
                for column, (kind, _) in columns.items()
            ]
            return {"rows": rows, "has_more": False}
        self.asked.append((sql, limit))
        name = ".".join(re.findall(r'"(\w+)"', sql.partition(" FROM ")[2]))
        if name in self.refuses:
            raise ReadOnlyQueryRejected("No.")
        if self.too_long and limit > 10:
            raise ReadOnlyQueryLimitExceeded("Too much.")
        chosen = re.findall(r'"(\w+)"(?:, 1, \d+\))? AS (c\d+)', sql.partition(" FROM ")[0])
        columns = _TABLES[name]
        size = len(next(iter(columns.values()))[1])
        return {
            "rows": [{key: columns[one][1][at] for one, key in chosen} for at in range(size)],
            "has_more": False,
        }


@pytest.fixture
def lake(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    (tmp_path / "phlo.yaml").write_text("name: shop\n")
    engine = _Engine()
    settings = InMemorySettingsService()
    monkeypatch.setattr(observatory_durable_state, "get_settings_service", lambda: settings)
    access = SimpleNamespace(
        env="prod",
        reader=None,
        hidden=set(),
        may_know_everything=lambda: not access.hidden,
        may_know=lambda table: table not in access.hidden,
        may=lambda _action, table: table not in access.hidden,
        require_read=lambda _tables: None,
    )
    targets = {"prod": SimpleNamespace(nessie_ref="main")}
    for module in (engine_columns, personal_data):
        monkeypatch.setattr(module, "resolve_read_only_query", lambda: ("example", engine))
    monkeypatch.setattr(personal_data, "get_environment_targets", lambda: targets)
    monkeypatch.setattr(v1, "_targets", lambda: targets)
    monkeypatch.setattr(v1_personal_data, "access_of", lambda _request, _env: access)
    monkeypatch.setattr(
        v1_personal_data, "_actor", lambda _r: AuthPrincipal("anna", "user").subject
    )
    monkeypatch.setattr(v1_personal_data, "hides_columns", lambda _config: True)
    engine_columns.forget()
    personal_data.forget()
    yield SimpleNamespace(root=tmp_path, engine=engine, access=access, settings=settings)
    engine_columns.forget()
    personal_data.forget()


@pytest.fixture
def client(lake):
    app = FastAPI()
    app.include_router(v1_personal_data.router, prefix="/api/v1")

    @app.exception_handler(PhloApiError)
    async def handle(_request: Request, exc: PhloApiError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=error_envelope(exc))

    with TestClient(app) as ready:
        yield ready


_PAGE = "/api/v1/admin/personal-data?env=prod"
_LOOKS = "/api/v1/admin/personal-data/looks?env=prod"


def _columns(seen: dict) -> list[tuple[str, str, bool]]:
    return [
        (f"{one['table']}.{one['column']}", one["kind"], one["looked"]) for one in seen["columns"]
    ]


def _finished(client: TestClient) -> dict:
    for _ in range(200):
        seen = client.get(_PAGE).json()
        if seen["look"]["state"] != "running":
            return seen
        time.sleep(0.01)
    raise AssertionError("still running")


def test_names_count_before_phlo_reads_any_value(client, lake) -> None:
    seen = client.get(_PAGE).json()

    assert _columns(seen) == [
        ("sales.customers.email", "email", False),
        ("sales.customers.dob", "date_of_birth", False),
        ("sales.templates.email", "email", False),
    ]
    assert (seen["look"]["state"], seen["tables"], seen["tables_read"]) == ("never", 2, 0)
    assert lake.engine.asked == []


def test_a_look_at_every_table_corrects_what_the_names_say(client, lake) -> None:
    assert client.post(_LOOKS, json={}).status_code == 200
    seen = _finished(client)

    assert _columns(seen) == [
        ("sales.customers.email", "email", True),
        ("sales.customers.dob", "date_of_birth", True),
        ("sales.customers.note", "phone", True),
    ]
    assert seen["columns"][0]["why"] == "3 of 3 different values look like email addresses."
    assert all(one["nameable"] for one in seen["columns"][:2])
    assert (seen["look"]["state"], seen["tables_read"]) == ("done", 2)
    # Neither what is kept nor what is sent has a value in it.
    assert "example.com" not in str(vars(lake.settings)) + str(seen)
    assert "_dlt_id" not in str(lake.engine.asked)


def test_one_table_is_read_at_once_and_beside_what_was_kept(client, lake) -> None:
    seen = client.post(_LOOKS, json={"table": "sales.customers"}).json()
    assert [name for name, _, _ in _columns(seen)] == [
        "sales.customers.email",
        "sales.customers.dob",
        "sales.customers.note",
    ]
    client.post(_LOOKS, json={"table": "sales.templates"})
    assert client.get(_PAGE).json()["tables_read"] == 2
    assert client.post(_LOOKS, json={"table": "sales.none"}).status_code == 404

    lake.engine.refuses = {"sales.customers"}
    assert client.post(_LOOKS, json={"table": "sales.customers"}).status_code == 503


def test_what_someone_decided_is_not_suggested(client, lake) -> None:
    (lake.root / "phlo.yaml").write_text(
        "name: shop\n"
        "not_personal_data: [sales.templates.email]\n"
        "access_policies:\n"
        "- {table: sales.customers, roles: [analyst], column_masks: {EMAIL: \"'***'\"}}\n"
    )
    seen = client.get(_PAGE).json()
    assert [name for name, _, _ in _columns(seen)] == ["sales.customers.dob"]
    assert seen["not_personal"] == [{"table": "sales.templates", "column": "email"}]
    assert seen["known"] == [
        {
            "table": "sales.customers",
            "column": "email",
            "personal": False,
            "made_from": None,
            "hidden": True,
        }
    ]
    assert seen["hidden_from"] is None

    client.post(_LOOKS, json={"table": "sales.customers"})
    assert '"email"' not in lake.engine.asked[-1][0]

    (lake.root / "phlo.yaml").write_text("name: shop\nnot_personal_data: [email]\n")
    broken = client.get(_PAGE)
    assert broken.status_code == 503
    assert "must be schema.table.column" in broken.text


def test_what_is_made_from_personal_data_is_known_too(client, lake, monkeypatch) -> None:
    queries = (
        ModelQuery(
            "sales.templates",
            ("select dob as email from sales.customers",),
            "duckdb",
            ("sales.customers",),
        ),
        ModelQuery("sales.scores", (), "duckdb", ("sales.customers",), why="it is in Python"),
    )
    provider = SimpleNamespace(get_model_queries=lambda _root: queries)
    monkeypatch.setattr(
        model_columns,
        "entry_points",
        lambda group: [SimpleNamespace(name="example", load=lambda: lambda: provider)],
    )
    monkeypatch.setitem(_TABLES, "sales.scores", {"score": ("bigint", [1])})
    labels = "labels: [{table: sales.customers, columns: {dob: personal}}]\n"
    (lake.root / "phlo.yaml").write_text("name: shop\n" + labels)

    seen = client.get(_PAGE).json()
    assert [name for name, _, _ in _columns(seen)] == ["sales.customers.email"]
    assert [(one["table"], one["made_from"], one["hidden"]) for one in seen["known"]] == [
        ("sales.customers", None, False),
        ("sales.templates", "sales.customers.dob", False),
    ]
    assert seen["not_followed"] == [
        {"table": "sales.scores", "why": "it is in Python", "reads": ["sales.customers.dob"]}
    ]

    (lake.root / "phlo.yaml").write_text(
        f"name: shop\n{labels}access_policies: [{{label: personal, except_roles: [admin]}}]\n"
    )
    seen = client.get(_PAGE).json()
    assert seen["hidden_from"] == "everyone except role admin"
    assert all(one["hidden"] and one["personal"] for one in seen["known"])


def test_tables_that_cannot_be_read_are_named(client, lake) -> None:
    lake.engine.refuses = {"sales.customers"}
    client.post(_LOOKS, json={})
    seen = _finished(client)
    assert (seen["unread"], seen["tables_read"]) == (["sales.customers"], 1)
    # Its names still count.
    assert ("sales.customers.email", "email", False) in _columns(seen)

    lake.engine.refuses = set(_TABLES)
    client.post(_LOOKS, json={})
    seen = _finished(client)
    assert seen["look"]["state"] == "failed"
    # What was known before stays.
    assert seen["tables_read"] == 1


def test_long_values_are_read_in_fewer_rows(client, lake) -> None:
    lake.engine.too_long = True
    assert client.post(_LOOKS, json={"table": "sales.customers"}).status_code == 200
    assert [limit for _, limit in lake.engine.asked] == [1000, 100, 10]


def test_only_tables_that_someone_may_use_are_looked_at(client, lake) -> None:
    lake.access.hidden = {"sales.customers"}
    client.post(_LOOKS, json={})
    seen = _finished(client)
    assert (seen["columns"], seen["tables"]) == ([], 1)
    assert all("customers" not in sql for sql, _ in lake.engine.asked)


def test_a_table_that_a_run_made_a_moment_ago_is_found(client, monkeypatch) -> None:
    client.get(_PAGE)
    monkeypatch.setitem(_TABLES, "sales.new", {"phone": ("varchar", ["+44 20 7946 0958"])})

    seen = client.post(_LOOKS, json={"table": "sales.new"}).json()

    assert _columns(seen) == [("sales.new.phone", "phone", True)]


def test_sql_reads_one_table_first_and_says_how_to_hide_each_column(lake) -> None:
    def shown(sql: str):
        [show] = read_statements(sql)
        return asyncio.run(personal_data.shown(lake.access, show.tables))

    one = shown("SHOW PERSONAL DATA ON sales.customers")
    assert one.columns == personal_data.ANSWER
    assert [row["column"] for row in one.rows] == ["email", "dob", "note"]
    assert one.rows[1]["to_hide_it"] == (
        "ALTER TABLE sales.customers ALTER COLUMN dob SET LABEL personal;\n"
        "ALTER LABEL personal HIDE EXCEPT ROLE admin"
    )

    lake.engine.asked.clear()
    # What is known by now, and of the other table only what its names say.
    assert len(shown("SHOW PERSONAL DATA").rows) == 4
    assert len(shown("SHOW PERSONAL DATA ON SCHEMA sales").rows) == 4
    assert shown("SHOW PERSONAL DATA ON SCHEMA other").rows == []
    assert lake.engine.asked == []

    with pytest.raises(NotFoundError, match="no such table"):
        shown("SHOW PERSONAL DATA ON sales.none")
