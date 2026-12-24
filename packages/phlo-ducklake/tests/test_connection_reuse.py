"""DuckDB instances are reused between operations; the lake is not kept open."""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Event

import duckdb
import pytest
from phlo.capabilities.interfaces import EngineAttachment, EngineSecret

from phlo_ducklake import connection
from phlo_ducklake.connection import lake_connection
from phlo_ducklake.settings import DuckLakeSettings


@pytest.fixture(autouse=True)
def started(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """Start with no idle instance and record each one that is created."""
    created: list[str] = []
    real = connection.new_connection

    def new_connection(directory: str) -> duckdb.DuckDBPyConnection:
        created.append(directory)
        return real(directory)

    monkeypatch.setattr(connection, "_idle", {})
    monkeypatch.setattr(connection, "new_connection", new_connection)
    yield created
    for idle in connection._idle.values():
        for engine in idle:
            engine.root.close()


def _open_files(directory: Path) -> list[str]:
    found = []
    for descriptor in Path("/proc/self/fd").iterdir():
        try:
            target = str(descriptor.readlink())
        except OSError:
            continue
        if target.startswith(str(directory)):
            found.append(target)
    return found


def test_operations_share_an_engine_and_leave_nothing_behind(
    lake_settings: DuckLakeSettings, tmp_path: Path, started: list[str]
) -> None:
    with lake_connection(lake_settings) as conn:
        conn.execute("CREATE TEMP TABLE scratch AS SELECT 1 AS n")
        conn.execute("USE lake")
        conn.execute("CREATE TABLE main.kept AS SELECT 1 AS n")
    if Path("/proc/self/fd").exists():
        assert _open_files(tmp_path) == []
    with lake_connection(lake_settings, read_only=True) as conn:
        assert conn.execute("SELECT n FROM lake.main.kept").fetchall() == [(1,)]
        with pytest.raises(duckdb.CatalogException):
            conn.execute("SELECT * FROM scratch")
    assert len(started) == 1


def test_secrets_a_person_saved_for_duckdb_stay_out(
    lake_settings: DuckLakeSettings,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    started: list[str],
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    with duckdb.connect() as theirs:
        theirs.execute("SET extension_directory = ?", [lake_settings.extension_directory()])
        connection.load_extensions(theirs, ("ducklake",))
        theirs.execute("CREATE PERSISTENT SECRET mine (TYPE ducklake, METADATA_PATH 'mine.db')")
    for _ in range(2):
        with lake_connection(lake_settings) as conn:
            assert conn.execute("SELECT count(*) FROM duckdb_secrets()").fetchall() == [(0,)]
    assert len(started) == 1


def test_a_read_only_loan_does_not_make_the_next_one_read_only(
    lake_settings: DuckLakeSettings, started: list[str]
) -> None:
    with lake_connection(lake_settings, read_only=True) as conn, pytest.raises(duckdb.Error):
        conn.execute("CREATE TABLE lake.main.t (n INTEGER)")
    with lake_connection(lake_settings) as conn:
        conn.execute("CREATE TABLE lake.main.t (n INTEGER)")
    assert len(started) == 1


def test_an_unfinished_transaction_is_rolled_back(lake_settings: DuckLakeSettings) -> None:
    with lake_connection(lake_settings) as conn:
        conn.execute("CREATE TABLE lake.main.t (n INTEGER)")
        conn.begin()
        conn.execute("INSERT INTO lake.main.t VALUES (1)")
    with lake_connection(lake_settings) as conn:
        assert conn.execute("SELECT count(*) FROM lake.main.t").fetchone() == (0,)


def test_an_engine_that_saw_an_error_is_closed(
    lake_settings: DuckLakeSettings, started: list[str]
) -> None:
    with pytest.raises(KeyboardInterrupt), lake_connection(lake_settings):
        raise KeyboardInterrupt
    with lake_connection(lake_settings):
        pass
    assert len(started) == 2


def test_a_setting_a_borrower_left_does_not_reach_the_next_one(
    lake_settings: DuckLakeSettings, started: list[str]
) -> None:
    with lake_connection(lake_settings) as conn:
        conn.execute("SET enable_external_access = false")
        conn.execute("SET lock_configuration = true")
    with lake_connection(lake_settings) as conn:
        conn.execute("CREATE TABLE lake.main.t (n INTEGER)")
    assert len(started) == 2


@pytest.mark.parametrize(
    "statement",
    [
        "CREATE TABLE memory.main.left_behind AS SELECT 1 AS n",
        "CREATE VIEW memory.main.left_behind AS SELECT 1 AS n",
        "CREATE SCHEMA memory.left_behind",
        "CREATE SEQUENCE memory.main.left_behind",
        "CREATE TYPE memory.main.left_behind AS ENUM ('a')",
        "ATTACH ':memory:' AS left_behind",
        "CREATE SECRET left_behind (TYPE http, BEARER_TOKEN 'abc')",
    ],
)
def test_an_object_a_borrower_left_does_not_reach_the_next_one(
    lake_settings: DuckLakeSettings, started: list[str], statement: str
) -> None:
    with lake_connection(lake_settings) as conn:
        if "SECRET" in statement:
            connection.load_extensions(conn, ["httpfs"])
        conn.execute(statement)
    with lake_connection(lake_settings):
        pass
    assert len(started) == 2


def test_a_lake_that_cannot_be_detached_does_not_fail_the_write(
    lake_settings: DuckLakeSettings, started: list[str]
) -> None:
    with lake_connection(lake_settings) as conn:
        conn.execute("CREATE TABLE lake.main.t (n INTEGER)")
        conn.execute("DETACH lake")
    with lake_connection(lake_settings) as conn:
        assert conn.execute("SELECT count(*) FROM lake.main.t").fetchone() == (0,)
    assert len(started) == 2


def test_writing_a_file_keeps_the_engine(
    lake_settings: DuckLakeSettings, tmp_path: Path, started: list[str]
) -> None:
    """DuckDB loads its Parquet extension by itself, which must not count as a change."""
    source = tmp_path / "rows.parquet"
    for _ in range(3):
        with lake_connection(lake_settings) as conn:
            conn.execute(f"COPY (SELECT 1 AS n) TO '{source}'")
            conn.execute(f"CREATE OR REPLACE TABLE lake.main.t AS FROM '{source}'")
    assert len(started) == 1


def test_operations_at_the_same_time_get_an_engine_each(
    lake_settings: DuckLakeSettings, tmp_path: Path, started: list[str]
) -> None:
    with lake_connection(lake_settings) as conn:
        conn.execute("CREATE TABLE lake.main.t (n INTEGER)")
        with lake_connection(lake_settings, read_only=True) as other:
            assert other.execute("SELECT count(*) FROM lake.main.t").fetchone() == (0,)
    assert len(started) == 2

    def count(_: int) -> tuple[int, ...] | None:
        with lake_connection(lake_settings, read_only=True) as each:
            return each.execute("SELECT count(*) FROM lake.main.t").fetchone()

    with ThreadPoolExecutor(12) as pool:
        assert set(pool.map(count, range(36))) == {(0,)}
    [idle] = connection._idle.values()
    assert len(idle) <= connection.MAX_IDLE


def test_another_process_does_not_use_this_one_s_engines(
    lake_settings: DuckLakeSettings, started: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    with lake_connection(lake_settings):
        pass
    monkeypatch.setattr(connection.os, "getpid", lambda: -1)
    with lake_connection(lake_settings):
        pass
    assert len(started) == 2


def test_secrets_do_not_outlive_the_operation(lake_settings: DuckLakeSettings) -> None:
    secret = EngineSecret(kind="http", options={"bearer_token": "abc"})
    attachment = EngineAttachment(
        alias="lake", path=":memory:", options={}, extensions=("httpfs",), secrets=(secret,)
    )
    directory = lake_settings.extension_directory()
    with connection._borrowed(directory, attachment) as conn:
        assert conn.execute("SELECT count(*) FROM duckdb_secrets()").fetchone() == (1,)
    [[engine]] = connection._idle.values()
    assert engine.root.execute("SELECT count(*) FROM duckdb_secrets()").fetchone() == (0,)


@pytest.mark.parametrize(
    ("first_reads", "second_reads"), [(False, False), (False, True), (True, False)]
)
def test_a_writer_has_the_lake_to_itself(
    lake_settings: DuckLakeSettings, first_reads: bool, second_reads: bool
) -> None:
    opened = Event()

    def second() -> None:
        with lake_connection(lake_settings, read_only=second_reads):
            opened.set()

    with lake_connection(lake_settings):
        pass
    with ThreadPoolExecutor(1) as pool:
        with lake_connection(lake_settings, read_only=first_reads):
            waiting = pool.submit(second)
            assert not opened.wait(0.3)
        waiting.result(timeout=30)
    assert opened.is_set()


def test_readers_share_the_lake(lake_settings: DuckLakeSettings) -> None:
    together = Barrier(2, timeout=30)

    def read(_: int) -> None:
        with lake_connection(lake_settings, read_only=True):
            together.wait()

    with lake_connection(lake_settings):
        pass
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(read, range(2)))


def test_a_reader_that_comes_after_a_waiting_writer_waits_too() -> None:
    order: list[str] = []

    def use(name: str, read_only: bool) -> None:
        with connection._turns.take(read_only=read_only):
            order.append(name)

    with ThreadPoolExecutor(2) as pool:
        with connection._turns.take(read_only=True):
            writer = pool.submit(use, "writer", False)
            while not connection._turns._queue:
                time.sleep(0.01)
            reader = pool.submit(use, "reader", True)
            while len(connection._turns._queue) < 2:
                time.sleep(0.01)
            assert order == []
        writer.result(timeout=30)
        reader.result(timeout=30)
    assert order == ["writer", "reader"]


def test_the_next_one_gets_its_turn_after_an_error(lake_settings: DuckLakeSettings) -> None:
    with pytest.raises(ZeroDivisionError), lake_connection(lake_settings):
        _ = 1 / 0

    def write() -> None:
        with lake_connection(lake_settings):
            pass

    with ThreadPoolExecutor(1) as pool:
        pool.submit(write).result(timeout=30)


def test_a_writer_can_open_the_lake_again(lake_settings: DuckLakeSettings) -> None:
    with lake_connection(lake_settings), lake_connection(lake_settings) as inner:
        inner.execute("CREATE TABLE lake.main.t (n INTEGER)")


@pytest.mark.skipif(not hasattr(os, "fork"), reason="needs fork")
def test_a_forked_child_does_not_wait_for_its_parent_s_writer() -> None:
    with connection._turns.take(read_only=False):
        child = os.fork()
        if child == 0:
            os._exit(1 if connection._turns._writing else 0)
        assert os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]) == 0
