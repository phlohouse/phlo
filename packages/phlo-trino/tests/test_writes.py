"""Changes that a person writes in SQL, on Trino."""

from __future__ import annotations

import asyncio
import threading
from contextlib import nullcontext
from typing import Any

import pytest
from phlo.capabilities.read_only_query import (
    ReadOnlyQueryInvalid,
    ReadOnlyQueryLimitExceeded,
    ReadOnlyQueryRejected,
    ReadOnlyQueryUnavailable,
)
from phlo.capabilities.sql_write import ChangedBy, SqlWriteEngine, engine_user, person_of
from phlo.security.access_policy import parse_access_policies
from phlo.security.reader import Reader, current_reader, reading_as
from phlo.sql_changes import read_change
from trino.exceptions import TrinoUserError

from phlo_trino import resource, writes
from phlo_trino.plugin import TrinoResourceProvider
from phlo_trino.writes import TrinoSqlWrite

HIDDEN = [{"table": "sales.customers", "users": ["bi"], "column_masks": {"email": "'***'"}}]


class _Trino:
    """Stands in for the Trino client: it notes what runs, and as whom."""

    def __init__(self) -> None:
        self.opened: list[dict[str, Any]] = []
        self.ran: list[str] = []
        self.rows: list[list[Any]] = [[2]]
        self.views: list[list[Any]] = []
        self.fails: Exception | None = None
        self.hangs = False
        self.cancelled = threading.Event()

    # The connection and its cursor are one object here.
    description = None
    query_id = "20261224_1"
    stats = None
    rowcount = -1

    def connect(self, **options: Any) -> _Trino:
        self.opened.append(options)
        return self

    def cursor(self, *_args: Any) -> _Trino:
        return self

    def __enter__(self) -> _Trino:
        return self

    def __exit__(self, *_exc: Any) -> None:
        return None

    def close(self) -> None:
        return None

    def cancel(self) -> None:
        self.cancelled.set()

    def execute(self, sql: str, _params: Any = None) -> _Trino:
        self.ran.append(sql)
        if self.hangs:
            assert self.cancelled.wait(10)
            raise TrinoUserError({"errorName": "USER_CANCELED", "message": "Query was canceled"})
        if self.fails is not None:
            raise self.fails
        return self

    def fetchall(self) -> list[list[Any]]:
        return self.views if "information_schema.views" in self.ran[-1] else self.rows


@pytest.fixture
def trino(monkeypatch: pytest.MonkeyPatch) -> _Trino:
    for name in ("PHLO_QUERY_AUTH", "TRINO_USER", "TRINO_PASSWORD", "TRINO_CATALOG"):
        monkeypatch.delenv(name, raising=False)
    fake = _Trino()
    monkeypatch.setattr(resource, "connect", fake.connect)
    monkeypatch.setattr(writes, "project_policies", lambda: None)
    monkeypatch.setattr(writes, "policies_for_reader", lambda: None)
    return fake


def _change(sql: str, *, ref: str = "main", seconds: float = 20, **options: Any) -> int | None:
    change = read_change(sql, dialect="trino", catalog="iceberg_prod")
    assert change is not None
    done = TrinoSqlWrite().change(
        change,
        scope="iceberg_prod",
        ref=ref,
        by=ChangedBy("ana@x.org"),
        seconds=seconds,
        **options,
    )
    return asyncio.run(done).rows


def test_the_plugin_declares_it() -> None:
    (spec,) = TrinoResourceProvider().get_sql_writers()
    assert spec.name == "trino"
    assert isinstance(spec.provider, SqlWriteEngine)


def test_a_change_runs_as_the_person_on_the_catalog_that_can_change(trino: _Trino) -> None:
    ids: list[str] = []
    sql = "INSERT INTO iceberg_prod.gold.a SELECT * FROM gold.b"

    assert _change(sql, on_query_id=ids.append) == 2
    assert trino.ran == ['INSERT INTO "iceberg".gold.a SELECT * FROM gold.b']
    assert (trino.opened[0]["user"], trino.opened[0]["catalog"]) == ("person:ana@x.org", "iceberg")
    assert ids == ["20261224_1"]


def test_only_what_counts_rows_says_how_many(trino: _Trino) -> None:
    trino.rows = [[True]]
    assert _change("DROP TABLE gold.a") is None
    assert _change("CREATE SCHEMA iceberg_prod.team") is None
    assert trino.ran[-1] == 'CREATE SCHEMA "iceberg".team'


def test_a_branch_gets_a_catalog_of_its_own_that_the_stack_makes(trino: _Trino) -> None:
    _change("DELETE FROM gold.a", ref="staging")

    made, changed = trino.opened
    assert trino.ran[0].startswith('CREATE CATALOG IF NOT EXISTS "iceberg_staging" USING iceberg')
    assert made["user"] != "person:ana@x.org"
    assert (changed["user"], changed["catalog"]) == ("person:ana@x.org", "iceberg_staging")


def test_trinos_reason_is_said(trino: _Trino) -> None:
    trino.fails = TrinoUserError(
        {"errorName": "COLUMN_NOT_FOUND", "message": "line 1:8: Column 'x' cannot be resolved"}
    )
    with pytest.raises(ReadOnlyQueryRejected, match="Column 'x' cannot be resolved") as caught:
        _change("DELETE FROM gold.a WHERE x = 1")
    assert caught.value.error_name == "COLUMN_NOT_FOUND"


def test_a_lost_race_asks_to_run_it_again(trino: _Trino) -> None:
    trino.fails = TrinoUserError({"errorName": "ICEBERG_COMMIT_ERROR", "message": "conflict"})
    with pytest.raises(ReadOnlyQueryRejected, match="Run it again"):
        _change("DELETE FROM gold.a")


def test_a_trino_that_does_not_answer_is_unavailable(trino: _Trino) -> None:
    trino.fails = ConnectionError("refused by 10.0.0.1")
    with pytest.raises(ReadOnlyQueryUnavailable, match="could not be reached") as caught:
        _change("DELETE FROM gold.a")
    assert "10.0.0.1" not in str(caught.value)


def test_a_change_that_takes_too_long_is_stopped(trino: _Trino) -> None:
    trino.hangs = True
    with pytest.raises(ReadOnlyQueryLimitExceeded):
        _change("DELETE FROM gold.a", seconds=0.3)
    assert trino.cancelled.is_set()


def test_a_cancelled_change_is_stopped(trino: _Trino) -> None:
    trino.hangs = True
    with pytest.raises(ReadOnlyQueryUnavailable, match="cancelled"):
        _change("DELETE FROM gold.a", should_cancel=lambda: bool(trino.ran))
    assert trino.cancelled.is_set()


class TestHiddenColumns:
    @pytest.fixture(autouse=True)
    def _policies(self, trino: _Trino, monkeypatch: pytest.MonkeyPatch) -> None:
        policies = parse_access_policies({"access_policies": HIDDEN})
        assert policies is not None
        self.keys = [entry.key for entry in policies.tables]
        monkeypatch.setattr(writes, "project_policies", lambda: policies)
        monkeypatch.setattr(
            writes, "policies_for_reader", lambda: policies.for_reader(current_reader())
        )

    def test_a_table_with_hidden_columns_cannot_be_changed(self, trino: _Trino) -> None:
        with pytest.raises(ReadOnlyQueryInvalid, match="sales.customers are hidden from you"):
            _change("DELETE FROM sales.customers")
        assert trino.ran == []

    def test_an_entry_for_another_catalog_does_not_count(
        self, trino: _Trino, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for catalog, refused in (("archive", False), ("iceberg", True)):
            policies = parse_access_policies(
                {"access_policies": [{**HIDDEN[0], "catalog": catalog}]}
            )
            monkeypatch.setattr(writes, "policies_for_reader", lambda found=policies: found)
            with pytest.raises(ReadOnlyQueryInvalid) if refused else nullcontext():
                _change("DELETE FROM sales.customers")

    def test_whoever_sees_all_of_it_can_change_it(self, trino: _Trino) -> None:
        with reading_as(Reader(frozenset({"boss"}), frozenset(), frozenset())):
            _change("DELETE FROM sales.customers")
        assert trino.opened[-1]["user"] == engine_user("ana@x.org", self.keys)

    def test_a_copy_is_left_to_trinos_own_rules(self, trino: _Trino) -> None:
        assert _change("CREATE TABLE team.c AS SELECT * FROM sales.customers") == 2

    def test_a_view_could_show_what_is_hidden(self, trino: _Trino) -> None:
        trino.views = [["gold.everyone"]]
        with pytest.raises(ReadOnlyQueryInvalid, match="gold.everyone is a view"):
            _change("CREATE TABLE team.c AS SELECT * FROM gold.everyone")
        assert len(trino.ran) == 1

    def test_an_error_does_not_repeat_a_value(self, trino: _Trino) -> None:
        trino.fails = TrinoUserError(
            {"errorName": "INVALID_CAST_ARGUMENT", "message": "Cannot cast 'ann@x.org' to INT"}
        )
        with pytest.raises(ReadOnlyQueryRejected) as caught:
            _change("INSERT INTO team.c VALUES (1)")
        assert "ann@x.org" not in str(caught.value)


@pytest.mark.parametrize("person", ["ana@x.org", "admin", "Zoë Á:b", "phlo-api"])
def test_a_person_is_never_a_user_of_the_stack(person: str) -> None:
    user = engine_user(person)
    assert user.isascii() and user.startswith("person:")
    assert person_of(user) == person
    assert person_of(engine_user(person, ["0123456789ab"])) == person
    assert person_of(person) is None and person_of(None) is None
