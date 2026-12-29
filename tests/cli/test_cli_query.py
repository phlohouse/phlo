"""``phlo query``: read-only SQL on whichever engine the project selects."""

from __future__ import annotations

import datetime
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from phlo.application.discovery import leave_out
from phlo.capabilities import resolver
from phlo.capabilities.read_only_query import ReadOnlyQueryInvalid, ReadOnlyQueryRejected
from phlo.cli.main import cli
from phlo.exceptions import PhloCapabilitySetupError

LAYER = """
semantic_models:
  - name: orders
    table: marts.orders
    measures:
      - {name: order_total, agg: sum, expr: amount}
metrics:
  - {name: revenue, type: simple, measure: order_total}
"""


class Engine:
    """An engine core has never heard of."""

    sql_dialect = "duckdb"
    display_name = "Example"

    def __init__(self) -> None:
        self.ran: list[tuple[str, int]] = []

    def scope(self, env: str, ref: str) -> str:
        return f"{env}@{ref}"

    def validate(self, sql: str, scope: str) -> str:
        if sql.lower().startswith("drop"):
            raise ReadOnlyQueryInvalid("Only one read-only SQL query is allowed.")
        return sql

    async def run(self, sql, *, scope, limit, budget, should_cancel=None, on_query_id=None):
        self.ran.append((sql, limit))
        if "nope" in sql:
            raise ReadOnlyQueryRejected("Example rejected the query (UnknownColumn).")
        return {
            "columns": [{"name": "day", "type": "date"}],
            "rows": [{"day": datetime.date(2026, 1, 2)}],
            "has_more": True,
        }

    def catalog_relations(self, scope: str):
        return SimpleNamespace(tables="SELECT * FROM t", columns="SELECT * FROM c")

    async def describe_table(self, *args, **kwargs):
        raise NotImplementedError


@pytest.fixture
def engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Engine:
    (tmp_path / "phlo.yaml").write_text("name: shop\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.delenv("PHLO_V1_ENVIRONMENTS", raising=False)
    found = Engine()
    monkeypatch.setattr("phlo.application.discovery.discover_capabilities", lambda: None)
    monkeypatch.setattr(
        resolver, "resolve_read_only_query", lambda name=None: (name or "example", found)
    )
    return found


def _run(*args: str, **kwargs):
    return CliRunner().invoke(cli, ["query", *args], **kwargs)


def test_rows_and_what_ran_as_json(engine: Engine) -> None:
    result = _run("select day from marts.orders", "--limit", "5", "--json")

    assert result.exit_code == 0, result.output
    data = json.loads(result.output)["data"]
    assert data["engine"] == "example" and data["dialect"] == "duckdb"
    assert data["env"] == "sandbox", "a project that declares no environments has one lakehouse"
    assert data["rows"] == [{"day": "2026-01-02"}] and data["has_more"] is True
    assert engine.ran == [("select day from marts.orders", 5)]


def test_semantic_sql_reads_the_projects_metrics(engine: Engine) -> None:
    Path("domains/shop/metrics").mkdir(parents=True)
    Path("domains/shop/metrics/shop.yml").write_text(LAYER, encoding="utf-8")

    result = _run("-", input="SELECT revenue FROM semantic.metrics")

    assert result.exit_code == 0, result.output
    assert "marts.orders" in engine.ran[0][0].replace('"', "")


def test_refusals_fail_with_a_reason(engine: Engine) -> None:
    for sql, message in (("drop table x", "read-only"), ("select nope", "UnknownColumn")):
        result = _run(sql, "--json")
        assert result.exit_code == 1
        document = json.loads(result.output)
        assert document["reason_code"] == "invalid_query" and message in document["errors"][0]
    result = _run("select 1", "--env", "nope")
    assert result.exit_code == 1 and "'nope' is not configured" in result.output


def test_tables_lists_all_of_them_unless_limited(engine: Engine) -> None:
    _run("--tables")
    _run("--tables", "--limit", "5")
    _run("select 1")
    assert [limit for _sql, limit in engine.ran] == [10_000, 5, 100]


def test_tables_lists_what_the_engine_can_read(engine: Engine) -> None:
    result = _run("--tables")
    assert result.exit_code == 0, result.output
    assert engine.ran[0][0].startswith("SELECT table_schema, table_name FROM (SELECT * FROM t)")
    assert _run().exit_code == 2
    assert _run("select 1", "--tables").exit_code == 2


def test_sql_reaches_the_client_service_as_one_argument(engine: Engine, monkeypatch) -> None:
    sent: list[tuple[list[str], list[str]]] = []
    monkeypatch.setattr(
        "phlo.cli.commands.query.run_in_query_client",
        lambda command, options: sent.append((command, options)) or 0,
    )
    assert _run("-- top orders\nselect 1").exit_code == 2
    result = _run("--env", "prod", "--", "-- top orders\nselect 1")
    assert result.exit_code == 0, result.output
    assert sent == [(["query"], ["--env", "prod", "--", "-- top orders\nselect 1"])]


def test_numbers_that_json_does_not_have_are_text(engine: Engine, monkeypatch) -> None:
    async def run(sql, **options):
        rows = [{"a": float("inf"), "b": [float("nan")], "c": 1.5}]
        return {"columns": [{"name": "a", "type": "double"}], "rows": rows, "has_more": False}

    monkeypatch.setattr(engine, "run", run)

    def refuse(name: str) -> None:
        raise AssertionError(f"{name} is not JSON")

    result = _run("select 1", "--json")
    rows = json.loads(result.output, parse_constant=refuse)["data"]["rows"]
    assert rows == [{"a": "inf", "b": ["nan"], "c": 1.5}]


@pytest.mark.parametrize(
    "options",
    [
        ["-m", "revenue", "--limit", "5000"],
        ["--sql", "SELECT revenue FROM semantic.metrics LIMIT 5000"],
    ],
)
def test_a_semantic_query_gives_as_many_rows_as_it_asks_for(engine: Engine, options) -> None:
    Path("domains/shop/metrics").mkdir(parents=True)
    Path("domains/shop/metrics/shop.yml").write_text(LAYER, encoding="utf-8")

    result = CliRunner().invoke(cli, ["semantic", "query", *options])

    assert result.exit_code == 0, result.output
    assert engine.ran[0][1] == 5000


def test_a_project_with_a_broken_asset_can_still_be_queried(engine: Engine, monkeypatch) -> None:
    def discover() -> None:
        leave_out(PhloCapabilitySetupError("dbt", "model orders has a mistake", required=True))

    monkeypatch.setattr("phlo.application.discovery.discover_capabilities", discover)

    result = _run("select 1", "--json")

    assert result.exit_code == 0, result.output
    document = json.loads(result.output)
    assert document["data"]["rows"]
    assert "model orders has a mistake" in document["warnings"][0]


def test_a_user_without_a_name_can_query(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    """A container runs commands under a number that has no name there."""

    def nameless() -> str:
        raise OSError("No username set in the environment")

    monkeypatch.setattr("getpass.getuser", nameless)
    result = _run("select day from marts.orders", "--json")
    assert result.exit_code == 0, result.output


def test_a_client_service_that_is_a_process_here_runs_the_query_here(monkeypatch, tmp_path) -> None:
    from phlo.cli.commands import _query_client as query_client

    started: list[list[str]] = []

    def run(argv, check):
        started.append(argv)
        return query_client.subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr("phlo.cli.commands.services.utils.ensure_phlo_dir", lambda: tmp_path)
    monkeypatch.setattr(query_client, "query_client_service", lambda _dir: "phlo-api")
    monkeypatch.setattr("phlo.cli.commands.as_process.runs_as_process", lambda *_args: True)
    monkeypatch.setattr(query_client.subprocess, "run", run)

    assert query_client.run_in_query_client(["query"], ["--", "SELECT 1"]) == 0
    assert started[0][2:] == [
        "phlo.cli.commands.as_process",
        "phlo-api",
        "phlo",
        "query",
        "--local",
        "--",
        "SELECT 1",
    ]
