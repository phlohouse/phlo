"""Each statement that a metadata migration sends, on a database that keeps the ledger in memory.

``test_metadata_schema_postgres.py`` runs the same steps on a real PostgreSQL.
"""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from click.testing import CliRunner

from phlo.metadata_schema import __main__ as command
from phlo.metadata_schema import ledger
from phlo.metadata_schema.ledger import (
    MigrationRequired,
    SchemaComponent,
    SchemaStateError,
    Step,
    apply_pending,
    ensure_current,
    schema_status,
    tables_exist,
)


class Database:
    """A connection and its own cursor. A step ``MAKE x`` makes the table ``x``."""

    def __init__(self, *, autocommit: bool = False) -> None:
        self.autocommit = autocommit
        self.modes: list[bool] = []
        self.said: list[str] = []
        self.kept: dict[str, Any] = {"tables": set(), "rows": []}
        self.now = copy.deepcopy(self.kept)
        self.answer: list[tuple] = []
        self.name = "lake"

    def get_dsn_parameters(self) -> dict[str, str]:
        return {"dbname": self.name, "password": "secret"}

    def cursor(self) -> Database:
        return self

    def __enter__(self) -> Database:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def commit(self) -> None:
        self.modes.append(self.autocommit)
        self.said.append("commit")
        self.kept = copy.deepcopy(self.now)

    def rollback(self) -> None:
        self.said.append("rollback")
        self.now = copy.deepcopy(self.kept)

    def close(self) -> None:
        self.said.append("close")

    def execute(self, sql: str, values: tuple = ()) -> None:
        tables, rows = self.now["tables"], self.now["rows"]
        if sql.startswith("INSERT"):
            rows.append(values)
            self.said.append("record " + " ".join(map(str, (*values[:3], values[4]))))
            assert re.fullmatch(r"phlo \S+|phlo \(unknown\)", values[5])
        elif sql.startswith("SELECT version, checksum"):
            self.answer = [(row[1], row[3]) for row in rows if row[0] == values[0]]
        elif sql.startswith("SELECT to_regclass"):
            self.answer = [(values[0] if values[0] in tables else None,)]
        elif sql.startswith("SELECT bool_or"):
            self.answer = [(any(name in tables for name in values[0]),)]
        elif sql == ledger._LEDGER_DDL:
            tables.add(ledger.LEDGER)
            self.said.append("make the ledger")
        else:
            if sql.startswith("MAKE "):
                tables.add(sql.removeprefix("MAKE "))
            self.said.append(sql + (f" {values}" if values else ""))

    def fetchone(self) -> tuple:
        return self.answer[0]

    def fetchall(self) -> list[tuple]:
        return self.answer


BEGIN = [
    "SET LOCAL lock_timeout = '30s'",
    f"SELECT pg_advisory_xact_lock(%s) ({ledger._LOCK_KEY},)",
    "make the ledger",
]
FIRST = Step(1, "first", "MAKE runs")
SECOND = Step(2, "second", "MAKE pages", offline=True, ready=tables_exist("pages", "old.pages"))
THIRD = Step(3, "third", "MAKE marks")
SHOP = SchemaComponent("shop", (FIRST, SECOND, THIRD), existing=tables_exist("runs"))
LINES = SchemaComponent("lines", (Step(1, "lines", "MAKE lines"),))


@pytest.fixture(autouse=True)
def _nothing_checked_yet() -> Iterator[None]:
    ledger.reset_ensured_cache()
    yield
    ledger.reset_ensured_cache()


@pytest.mark.parametrize("autocommit", [False, True])
def test_a_new_database_gets_every_step_at_once(autocommit: bool) -> None:
    database = Database(autocommit=autocommit)
    assert ensure_current(database, SHOP) == [
        {"version": 1, "name": "first", "mode": "applied"},
        {"version": 2, "name": "second", "mode": "applied"},
        {"version": 3, "name": "third", "mode": "applied"},
    ]
    assert database.said == [
        *BEGIN,
        "MAKE runs",
        "record shop 1 first applied",
        "MAKE pages",
        "record shop 2 second applied",
        "MAKE marks",
        "record shop 3 third applied",
        "commit",
    ]
    # One transaction, whatever the connection does by itself before and after.
    assert database.modes == [False] and database.autocommit is autocommit

    database.said.clear()
    assert ensure_current(database, SHOP) == [] and database.said == []
    ledger.reset_ensured_cache()
    assert ensure_current(database, SHOP) == [] and database.said == [*BEGIN, "commit"]
    # Another database, or another component, is looked at for itself.
    ensure_current(database, LINES)
    database.name = "other"
    database.said.clear()
    ensure_current(database, SHOP)
    assert database.said == [*BEGIN, "commit"]


def test_a_connection_that_does_not_say_where_it_leads_is_known_by_itself() -> None:
    first, second = Database(), Database()
    first.get_dsn_parameters = second.get_dsn_parameters = lambda: 1 / 0
    assert ensure_current(first, LINES) and ensure_current(second, LINES)
    assert ensure_current(first, LINES) == []


def test_tables_with_data_wait_for_a_migration_with_writers_stopped() -> None:
    database = Database(autocommit=True)
    database.kept["tables"] = {"runs"}
    database.rollback()
    database.said.clear()
    with pytest.raises(MigrationRequired):
        ensure_current(database, SHOP)
    assert database.said == [*BEGIN, "MAKE runs", "record shop 1 first applied", "rollback"]
    assert database.kept == {"tables": {"runs"}, "rows": []} and database.autocommit
    (status,) = schema_status(database, [SHOP])
    assert status.to_dict() == {
        "component": "shop",
        "current": 0,
        "head": 3,
        "pending": [1, 2, 3],
        "offline_pending": [2],
        "state": "migration-required",
    }

    ensure_current(database, LINES)  # Which must be looked at again after a migration.
    database.said.clear()
    done = apply_pending(database, [SHOP, LINES])
    assert [step["mode"] for step in done["shop"]] == ["applied"] * 3 and done["lines"] == []
    assert database.said[:4] == ["SET LOCAL statement_timeout = '30min'", *BEGIN]
    assert database.said[-1] == "commit"
    database.said.clear()
    ensure_current(database, LINES)
    assert database.said == [*BEGIN, "commit"]


def test_a_step_that_is_in_place_already_is_only_recorded() -> None:
    database = Database()
    database.now["tables"] = {"runs", "old.pages"}
    assert [step["mode"] for step in ensure_current(database, SHOP)] == [
        "applied",
        "adopted",
        "applied",
    ]
    assert "MAKE pages" not in database.said


def test_a_status_says_what_waits_and_changes_nothing() -> None:
    database = Database()
    (new,) = schema_status(database, [SHOP])
    # A new database has no data to protect, so a store may apply them all.
    assert (new.state, new.pending, new.offline_pending) == ("pending", (1, 2, 3), ())
    ensure_current(database, SHOP)
    longer = SchemaComponent("shop", (*SHOP.steps, Step(4, "fourth", "MAKE more")))
    waiting, current = schema_status(database, [longer, SHOP])
    assert (waiting.state, waiting.current, waiting.pending) == ("pending", 3, (4,))
    assert (current.state, current.current, current.head) == ("current", 3, 3)
    assert database.said[-1] == "rollback"
    assert ledger.overall_state([current]) == "current"
    assert ledger.overall_state([current, waiting]) == "pending"
    assert ledger.overall_state([waiting.to_dict(), {"offline_pending": [1]}, current]) == (
        "migration-required"
    )


def _rows(*versions: int, checksum: str | None = None) -> list[tuple]:
    known = {step.version: step.checksum for step in SHOP.steps}
    return [("shop", number, "", checksum or known.get(number, "")) for number in versions]


@pytest.mark.parametrize(
    ("rows", "said"),
    [
        (_rows(1, 2, 3, 4, 5), "shop schema is at version 5, newer than this release knows (3)"),
        (_rows(1, checksum="x"), "shop migration 1 (first) was applied from different SQL"),
        (_rows(1, 3), "shop schema has gaps in its recorded versions"),
        (_rows(2, 3), "shop schema has gaps in its recorded versions"),
    ],
)
def test_a_ledger_that_this_release_cannot_vouch_for_is_refused(
    rows: list[tuple], said: str
) -> None:
    database = Database()
    database.now = {"tables": {ledger.LEDGER}, "rows": rows}
    database.commit()
    for step in (
        lambda: ensure_current(database, SHOP),
        lambda: schema_status(database, [SHOP]),
        lambda: apply_pending(database, [SHOP]),
    ):
        with pytest.raises(SchemaStateError) as caught:
            step()
        assert str(caught.value).startswith(said)
        assert database.said[-1] == "rollback"


def test_a_step_that_ran_and_did_not_help_changes_nothing() -> None:
    never = Step(1, "never", "MAKE runs", offline=True, ready=tables_exist("pages"))
    database = Database()
    with pytest.raises(SchemaStateError, match=r"shop migration 1 \(never\) ran but its check"):
        apply_pending(database, [SchemaComponent("shop", (never,))])
    assert database.kept == {"tables": set(), "rows": []}


# --------------------------------------------------------------------------- the command


@pytest.fixture
def database(monkeypatch: pytest.MonkeyPatch) -> Database:
    made = Database()
    monkeypatch.setattr(command, "_connect", lambda: made)
    monkeypatch.setattr(command, "discover_components", lambda: (LINES, SHOP))
    return made


def run(*arguments: str) -> tuple[int, str]:
    result = CliRunner().invoke(command.main, arguments)
    return result.exit_code, result.output


def test_the_command_checks_and_applies(database: Database) -> None:
    database.now["tables"] = {"runs", ledger.LEDGER}
    database.commit()
    assert run("--check") == (
        1,
        "Component  Version  Newest  To come\n"
        "lines            0       1  1\n"
        "shop             0       3  1, 2, 3\n",
    )
    assert run("--apply", "--backup-confirmed") == (
        0,
        "Component  Version  Newest\n"
        "lines            1       1\n"
        "shop             3       3\n"
        "  ✓ lines: applied 1 lines\n"
        "  ✓ shop: applied 1 first\n"
        "  ✓ shop: applied 2 second\n"
        "  ✓ shop: applied 3 third\n",
    )
    code, said = run("--check", "--json")
    assert (code, json.loads(said)["state"]) == (0, "current")
    code, said = run("--apply", "--backup-confirmed", "--json")
    assert (code, json.loads(said)["applied"]) == (0, {"lines": [], "shop": []})
    assert database.said.count("close") == 4


@pytest.mark.parametrize("arguments", [(), ("--apply",), ("--check", "--apply")])
def test_the_command_wants_one_task_and_a_backup(
    database: Database, arguments: tuple[str, ...]
) -> None:
    code, said = run(*arguments)
    assert code == 2 and "Choose --check, or --apply --backup-confirmed" in said
    assert database.said == []


def test_the_command_says_what_is_wrong_without_the_address(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    database.now = {"tables": {ledger.LEDGER}, "rows": _rows(1, 3)}
    database.commit()
    gaps = "shop schema has gaps in its recorded versions"
    assert run("--check") == (2, f"Error: {gaps}\n")
    code, said = run("--check", "--json")
    assert (code, json.loads(said.splitlines()[0])) == (2, {"state": "error", "error": gaps})

    monkeypatch.setattr(database, "cursor", lambda: 1 / 0)
    for arguments, what in (
        (("--check",), "check"),
        (("--apply", "--backup-confirmed"), "migration"),
    ):
        assert run(*arguments) == (
            2,
            f"Error: Metadata schema {what} failed (ZeroDivisionError); nothing was changed. "
            "Inspect the database logs.\n",
        )


def test_the_command_needs_an_address(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = SimpleNamespace(api_database_url="")
    monkeypatch.setattr(command, "get_process_settings", lambda: settings)
    assert run("--check") == (
        2,
        "Error: PHLO_API_DB_URL or PHLO_RUN_EVIDENCE_DB_URL is required.\n",
    )


@pytest.mark.parametrize(
    ("version", "name", "sql"), [(0, "a", "SELECT 1"), (1, "", "SELECT 1"), (1, "a", " ")]
)
def test_a_step_needs_a_number_a_name_and_a_statement(version: int, name: str, sql: str) -> None:
    with pytest.raises(ValueError, match="needs a positive version, a name and SQL"):
        Step(version, name, sql)
