"""Changes that a person writes in SQL, on DuckDB."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from dataclasses import replace
from typing import TYPE_CHECKING, Any

import duckdb
import pytest
from phlo.capabilities.read_only_query import (
    ReadOnlyQueryInvalid,
    ReadOnlyQueryLimitExceeded,
    ReadOnlyQueryRejected,
    ReadOnlyQueryUnavailable,
)
from phlo.capabilities.sql_write import ChangedBy, GivenRows, SqlWriteEngine
from phlo.security.access_policy import parse_access_policies
from phlo.sql_changes import read_change

from phlo_duckdb import access_policies, engine
from phlo_duckdb.plugin import DuckDBResourceProvider
from phlo_duckdb.sessions import Session, bounded
from phlo_duckdb.writes import DuckDBSqlWrite

if TYPE_CHECKING:
    from phlo.capabilities.interfaces import EngineAttachment


def _change(sql: str, seconds: float = 20, **options: Any) -> int | None:
    change = read_change(sql, dialect="duckdb", catalog="lake")
    assert change is not None
    done = DuckDBSqlWrite().change(
        change, scope="lake", ref="main", by=ChangedBy("ann"), seconds=seconds, **options
    )
    return asyncio.run(done).rows


def _rows(attachment: EngineAttachment, sql: str) -> list[tuple]:
    with duckdb.connect(attachment.path, read_only=True) as conn:
        return conn.execute(sql).fetchall()


@pytest.fixture(autouse=True)
def _no_policies(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(access_policies, "configured_policies", lambda project_config=None: None)


def test_the_plugin_declares_it() -> None:
    (spec,) = DuckDBResourceProvider().get_sql_writers()
    assert spec.name == "duckdb"
    assert isinstance(spec.provider, SqlWriteEngine)


def test_tables_are_made_changed_and_dropped(attachment: EngineAttachment) -> None:
    _change("CREATE SCHEMA team")
    assert _change("CREATE TABLE team.notes AS SELECT id, name FROM raw.events") == 3
    assert _change("INSERT INTO team.notes VALUES (4, 'd')") == 1
    assert _change("UPDATE team.notes SET name = 'z' WHERE id < 3") == 2
    assert _change("DELETE FROM team.notes WHERE id = 3") == 1
    assert _rows(attachment, "SELECT * FROM team.notes ORDER BY id") == [
        (1, "z"),
        (2, "z"),
        (4, "d"),
    ]
    _change("ALTER TABLE team.notes RENAME TO kept")
    _change("DROP TABLE team.kept")
    _change("DROP SCHEMA team")


def test_rows_of_a_data_frame_are_read_by_its_name(attachment: EngineAttachment) -> None:
    given = GivenRows(
        (("id", "bigint"), ('odd "name', "varchar"), ("at", "timestamp with time zone")),
        json.dumps([["1", "it's", "2026-01-02 12:00:00.000000+00:00"], ["2", None, None]]),
    )
    tidy = {"tidy": DuckDBSqlWrite().rows_query(given)}
    change = read_change(
        "CREATE TABLE raw.kept AS SELECT t.* FROM tidy AS t JOIN tidy USING (id)",
        dialect="duckdb",
        catalog="lake",
        given=tidy,
    )
    assert change is not None
    assert not change.reads
    made = DuckDBSqlWrite().change(
        change, scope="lake", ref="main", by=ChangedBy("ann"), seconds=20
    )
    assert asyncio.run(made).rows == 2
    assert _rows(attachment, 'SELECT id, "odd ""name" FROM raw.kept ORDER BY id') == [
        (1, "it's"),
        (2, None),
    ]


def test_a_failed_change_leaves_the_table_as_it_was(attachment: EngineAttachment) -> None:
    with pytest.raises(ReadOnlyQueryRejected, match=r"has 3 columns but 1 values"):
        _change("INSERT INTO raw.events VALUES (1)")
    with pytest.raises(ReadOnlyQueryRejected):
        _change("UPDATE raw.events SET id = CAST(name AS INTEGER)")
    assert _rows(attachment, "SELECT count(*) FROM raw.events") == [(3,)]


def test_a_change_that_takes_too_long_is_undone(attachment: EngineAttachment) -> None:
    sql = "CREATE TABLE raw.big AS SELECT sum(a.range) FROM range(1000000) a, range(1000000) b"
    # The reader refuses table functions, so this goes straight to the engine.
    change = read_change("CREATE TABLE raw.big AS SELECT 1", dialect="duckdb", catalog="lake")
    assert change is not None
    with pytest.raises(ReadOnlyQueryLimitExceeded):
        asyncio.run(
            DuckDBSqlWrite().change(
                replace(change, sql=sql), scope="lake", ref="main", by=ChangedBy("ann"), seconds=0.5
            )
        )
    assert _rows(attachment, "SELECT count(*) FROM duckdb_tables() WHERE table_name = 'big'") == [
        (0,)
    ]


def test_a_statement_that_starts_after_the_stop_stops_too() -> None:
    over = threading.Event()

    def slow_to_start(session: Session) -> None:
        try:
            with duckdb.connect() as conn:
                session.opened(conn)
                time.sleep(0.6)
                conn.execute("SELECT sum(a.range) FROM range(1000000) a, range(1000000) b")
        finally:
            session.ended()
            over.set()

    with pytest.raises(ReadOnlyQueryLimitExceeded):
        asyncio.run(bounded(slow_to_start, seconds=0.1, should_cancel=None))
    assert over.wait(5)


def test_a_stop_between_two_statements_is_not_lost(
    attachment: EngineAttachment, monkeypatch: pytest.MonkeyPatch
) -> None:
    from phlo_duckdb import writes

    def slow_check(change: Any, policies: Any, layout: Any) -> str:
        time.sleep(1)  # no statement runs when the time is up
        return change.sql

    monkeypatch.setattr(writes, "apply_to_change", slow_check)
    change = read_change("CREATE TABLE raw.late AS SELECT 1", dialect="duckdb", catalog="lake")
    assert change is not None
    with pytest.raises(ReadOnlyQueryLimitExceeded):
        asyncio.run(
            DuckDBSqlWrite().change(
                change, scope="lake", ref="main", by=ChangedBy("ann"), seconds=0.3
            )
        )
    assert _rows(attachment, "SELECT count(*) FROM duckdb_tables() WHERE table_name = 'late'") == [
        (0,)
    ]


@pytest.mark.parametrize(
    "sql",
    [
        "CREATE TABLE raw.x AS SELECT * FROM read_text('/etc/hostname')",
        "INSERT INTO raw.events SELECT 1, getenv('HOME'), 1",
    ],
)
def test_the_session_is_locked_even_past_the_check(attachment: EngineAttachment, sql: str) -> None:
    change = read_change("CREATE TABLE raw.x AS SELECT 1", dialect="duckdb", catalog="lake")
    assert change is not None
    with pytest.raises((ReadOnlyQueryRejected, ReadOnlyQueryInvalid)):
        asyncio.run(
            DuckDBSqlWrite().change(
                replace(change, sql=sql), scope="lake", ref="main", by=ChangedBy("ann"), seconds=20
            )
        )


def test_the_store_signs_the_change(
    attachment: EngineAttachment, monkeypatch: pytest.MonkeyPatch
) -> None:
    _change("CREATE TABLE raw.signed (who VARCHAR)")
    signed = replace(
        attachment, commit_note=lambda who, note: f"INSERT INTO raw.signed VALUES ('{who}: {note}')"
    )
    monkeypatch.setattr(engine, "table_store_attachment", lambda **_: signed)
    _change("DELETE FROM raw.events")
    assert _rows(attachment, "SELECT * FROM raw.signed") == [("ann: Changed with SQL",)]


class TestHiddenColumns:
    @pytest.fixture(autouse=True)
    def _policy(self, monkeypatch: pytest.MonkeyPatch) -> None:
        policies = parse_access_policies(
            {
                "access_policies": [
                    {"table": "raw.events", "users": ["ann"], "column_masks": {"name": "'***'"}}
                ]
            }
        )
        monkeypatch.setattr(
            access_policies, "configured_policies", lambda project_config=None: policies
        )

    def test_a_table_with_hidden_columns_cannot_be_changed(self, attachment) -> None:
        for sql in (
            "UPDATE raw.events SET score = 0",
            "DELETE FROM raw.events WHERE name = 'a'",
            "ALTER TABLE raw.events RENAME TO open_events",
            "DROP TABLE raw.events",
        ):
            with pytest.raises(ReadOnlyQueryInvalid, match="hidden"):
                _change(sql)

    def test_a_copy_holds_what_is_not_hidden(self, attachment) -> None:
        _change("CREATE TABLE raw.copy AS SELECT * FROM raw.events")
        assert _rows(attachment, "SELECT DISTINCT name FROM raw.copy") == [("***",)]

    def test_an_error_does_not_repeat_a_value(self, attachment) -> None:
        _change("CREATE TABLE raw.plain (n INTEGER)")
        with pytest.raises(ReadOnlyQueryRejected) as refused:
            _change("INSERT INTO raw.plain SELECT CAST(name AS INTEGER) FROM raw.events")
        assert "***" not in str(refused.value)
        assert str(refused.value) == "DuckDB rejected the change (ConversionException)."


def test_a_store_that_duckdb_only_reads_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    from phlo.exceptions import PhloConfigError

    def refuse(**_: Any) -> EngineAttachment:
        raise PhloConfigError("DuckDB only reads this store.")

    monkeypatch.setattr(engine, "table_store_attachment", refuse)
    with pytest.raises(ReadOnlyQueryUnavailable, match="only reads this store"):
        _change("DELETE FROM raw.events")
