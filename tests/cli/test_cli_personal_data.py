"""``phlo authz personal-data`` on a real DuckDB, through the read-only path that it asks for."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import duckdb
import pytest
from click.testing import CliRunner

from phlo.application import discovery
from phlo.capabilities.read_only_query import (
    ReadOnlyCatalogRelations,
    ReadOnlyQueryInvalid,
    ReadOnlyQueryRejected,
)
from phlo.cli.commands import personal_data as command
from phlo.cli.commands.authz import authz_group
from phlo.semantic import run

if TYPE_CHECKING:
    from pathlib import Path


class _Engine:
    sql_dialect = "duckdb"
    display_name = "Example"

    def __init__(self, database: duckdb.DuckDBPyConnection) -> None:
        self.database = database

    def scope(self, _env: str, _ref: str) -> str:
        return "lake"

    def validate(self, sql: str, _scope: str) -> str:
        if "barred" in sql:
            raise ReadOnlyQueryInvalid("No.")
        return sql

    def catalog_relations(self, _scope: str) -> ReadOnlyCatalogRelations:
        columns = "SELECT * FROM information_schema.columns"
        return ReadOnlyCatalogRelations(schemas="", tables="", columns=columns)

    async def describe_table(self, *_args: Any) -> None: ...

    async def run(self, sql: str, *, limit: int, **_more: Any) -> dict[str, Any]:
        if "locked" in sql:
            raise ReadOnlyQueryRejected("No.")
        found = self.database.execute(sql)
        names = [column[0] for column in found.description or ()]
        rows = [dict(zip(names, row, strict=True)) for row in found.fetchmany(limit)]
        return {"columns": [], "rows": rows, "has_more": False}


@pytest.fixture
def shop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    database = duckdb.connect()
    database.execute("CREATE SCHEMA sales; CREATE SCHEMA stock")
    database.execute(
        "CREATE TABLE sales.customers AS SELECT i AS id, 'p' || i || '@example.com' AS contact, "
        "DATE '1980-01-01' + i::INTEGER AS birth_date, 'C-' || (1000 + i) AS customer_name, "
        "['a' || i || '@example.com'] AS \"other mails\" FROM range(20) t(i)"
    )
    database.execute("CREATE TABLE stock.items (name VARCHAR, supplier_phone VARCHAR)")
    database.execute("CREATE TABLE stock.locked (email VARCHAR)")
    database.execute("CREATE TABLE stock.barred (id INTEGER)")
    engine = SimpleNamespace(name="example", engine=_Engine(database), scope="lake", env="dev")
    monkeypatch.setattr(discovery, "discover_capabilities", lambda: None)
    monkeypatch.setattr(run, "resolve_semantic_engine", lambda _env: engine)
    monkeypatch.setattr(command, "run_in_query_client", lambda *_args: None)
    (tmp_path / "phlo.yaml").write_text("name: shop\n")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _json(*arguments: str) -> dict[str, Any]:
    result = CliRunner().invoke(authz_group, [*arguments, "--json"])
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)["data"]


def test_it_goes_by_names_and_values_and_shows_no_value(shop: Path) -> None:
    data = _json("personal-data")
    assert {(f"{one['table']}.{one['column']}", one["kind"]) for one in data["columns"]} == {
        ("sales.customers.contact", "email"),
        ("sales.customers.birth_date", "date_of_birth"),
        ("sales.customers.other mails", "email"),
        ("stock.items.supplier_phone", "phone"),
        ("stock.locked.email", "email"),
    }
    assert data["not_read"] == ["stock.barred", "stock.locked"]
    hide = {one["column"]: one["hide_sql"] for one in data["columns"]}
    assert hide["birth_date"] == (
        "ALTER TABLE sales.customers ALTER COLUMN birth_date "
        "SET MASK CAST(NULL AS DATE) EXCEPT ROLE admin"
    )
    # A rule cannot name it.
    assert hide["other mails"] is None
    assert "example.com" not in json.dumps(data)


def test_it_looks_only_where_someone_says(shop: Path) -> None:
    assert {one["table"] for one in _json("personal-data", "stock")["columns"]} == {
        "stock.items",
        "stock.locked",
    }
    shown = _json("sql", "SHOW PERSONAL DATA ON sales.customers")
    assert {one["table"] for one in shown["columns"]} == {"sales.customers"}
    names = {one["column"] for one in _json("personal-data", "sales", "--names-only")["columns"]}
    assert names == {"birth_date", "customer_name"}

    missing = CliRunner().invoke(authz_group, ["personal-data", "nothing"])
    assert missing.exit_code == 1
    assert "There is no table or schema nothing" in missing.output


def test_what_is_decided_is_left_out(shop: Path) -> None:
    (shop / "access/tables").mkdir(parents=True)
    (shop / "access/tables/sales.yaml").write_text(
        "access_policies:\n"
        "- {table: sales.customers, except_roles: [admin], column_masks: {contact: \"'***'\"}}\n"
        "not_personal_data: [sales.customers.birth_date]\n"
    )
    result = CliRunner().invoke(authz_group, ["personal-data", "sales"])
    assert result.exit_code == 0, result.output
    assert "contact" not in result.output
    assert "birth_date" not in result.output
    assert "other mails" in result.output
