"""A DuckDB that waits for the next statement was used by nobody, and serves one."""

from __future__ import annotations

import asyncio
import threading
from typing import TYPE_CHECKING, Any

import duckdb
import pytest
from phlo.capabilities.read_only_query import ReadOnlyQueryBudget
from phlo.config.env import resolve_project_root, use_project_root

from phlo_duckdb import engine, ready
from phlo_duckdb.read_only import DuckDBReadOnlyQuery
from phlo_duckdb.settings import DuckDBSettings

if TYPE_CHECKING:
    from phlo.capabilities.interfaces import EngineAttachment


def _query(sql: str = "SELECT count(*) AS n FROM raw.events") -> list[dict[str, Any]]:
    budget = ReadOnlyQueryBudget(rows=100, seconds=10, response_bytes=1_000_000)
    try:
        result = asyncio.run(DuckDBReadOnlyQuery().run(sql, scope="lake", limit=10, budget=budget))
    finally:
        _wait()
    return result["rows"]


def _wait() -> None:
    for thread in threading.enumerate():
        if thread.name == "duckdb-ready":
            thread.join()


def _waiting() -> list[duckdb.DuckDBPyConnection]:
    return [conn for kept in ready._ready.values() for conn in kept]


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> list[duckdb.DuckDBPyConnection]:
    made: list[duckdb.DuckDBPyConnection] = []
    real = engine.start_duckdb

    def start(attachment: EngineAttachment, directory: str) -> duckdb.DuckDBPyConnection:
        made.append(real(attachment, directory))
        return made[-1]

    monkeypatch.setattr(engine, "start_duckdb", start)
    return made


def _is_closed(conn: duckdb.DuckDBPyConnection) -> bool:
    try:
        conn.execute("SELECT 1")
    except duckdb.ConnectionException:
        return True
    return False


def test_one_statement_leaves_none_waiting(attachment, started) -> None:
    assert _query() == [{"n": 3}]
    assert len(started) == 1
    assert _waiting() == []


def test_each_duckdb_serves_one_statement(attachment, started) -> None:
    _query()
    _query()
    waiting = _waiting()
    assert len(waiting) == ready.MAX_READY

    assert _query() == [{"n": 3}]
    used = [conn for conn in waiting if _is_closed(conn)]
    assert len(used) == 1
    assert not set(map(id, used)) & set(map(id, _waiting()))
    assert len(_waiting()) == ready.MAX_READY


def test_one_that_waits_has_nothing_of_anyone_in_it(attachment, started) -> None:
    for _ in range(3):
        _query("SELECT name FROM raw.events")
    for conn in _waiting():
        found = conn.execute(
            "SELECT (SELECT count(*) FROM duckdb_databases() WHERE NOT internal), "
            "(SELECT count(*) FROM duckdb_secrets()), (SELECT count(*) FROM duckdb_tables()), "
            "(SELECT count(*) FROM duckdb_variables())"
        ).fetchall()
        # Its own empty memory is the one database.
        assert found == [(1, 0, 0, 0)]


def test_a_refused_query_uses_its_duckdb_up_too(attachment, started) -> None:
    _query()
    _query()
    waiting = _waiting()
    with pytest.raises(Exception, match="missing"):
        _query("SELECT * FROM missing")
    assert sum(map(_is_closed, waiting)) == 1


def test_changed_settings_are_not_served_from_before(
    attachment, started, monkeypatch, tmp_path
) -> None:
    _query()
    _query()
    before = _waiting()
    settings = DuckDBSettings(duckdb_extension_directory=str(tmp_path / "ext"), duckdb_threads=3)
    monkeypatch.setattr(engine, "get_settings", lambda: settings)
    assert _query("SELECT current_setting('threads') AS n") == [{"n": 3}]
    assert _query("SELECT current_setting('threads') AS n") == [{"n": 3}]
    assert all(map(_is_closed, before))


def test_a_start_that_fails_in_the_background_is_tried_again(
    attachment, started, monkeypatch
) -> None:
    _query()
    working = engine.start_duckdb

    def broken(*_args: Any) -> duckdb.DuckDBPyConnection:
        raise duckdb.IOException("no extension")

    monkeypatch.setattr(engine, "start_duckdb", broken)
    ready.start_next(engine.table_store_attachment(read_only=True))
    _wait()
    assert _waiting() == []
    monkeypatch.setattr(engine, "start_duckdb", working)
    assert _query() == [{"n": 3}]
    assert len(_waiting()) == ready.MAX_READY


def test_the_next_ones_are_started_for_the_same_project(attachment, monkeypatch, tmp_path) -> None:
    roots = []
    real = engine.start_duckdb

    def start(store: EngineAttachment, directory: str) -> duckdb.DuckDBPyConnection:
        roots.append(resolve_project_root(None))
        return real(store, directory)

    monkeypatch.setattr(engine, "start_duckdb", start)
    with use_project_root(tmp_path):
        _query()
        _query()
    assert len(roots) == 2 + ready.MAX_READY
    assert {str(root) for root in roots} == {str(tmp_path.resolve())}


def test_one_started_while_the_settings_changed_is_not_kept(
    attachment, started, monkeypatch, tmp_path
) -> None:
    _query()
    settings = DuckDBSettings(duckdb_extension_directory=str(tmp_path / "ext"), duckdb_threads=3)
    real = engine.start_duckdb

    def start(store: EngineAttachment, directory: str) -> duckdb.DuckDBPyConnection:
        monkeypatch.setattr(engine, "get_settings", lambda: settings)
        return real(store, directory)

    store = engine.table_store_attachment(read_only=True)
    monkeypatch.setattr(engine, "start_duckdb", start)
    ready.start_next(store)
    _wait()
    assert _waiting() == []
    assert _is_closed(started[-1])
