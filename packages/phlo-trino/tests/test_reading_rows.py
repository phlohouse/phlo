"""Reading rows from Trino: pages, column names, and when a failed start is worth another try."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import phlo.telemetry as phlo_observe
import pytest

from phlo_trino import resource
from phlo_trino import telemetry as trino_telemetry
from phlo_trino.resource import TrinoResource, _is_transient_trino_error, _ObservedCursor


class _Scope:
    def __init__(self, ended: list[Any]) -> None:
        self.ended = ended

    def __enter__(self) -> _Scope:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.ended.append(exc_type)

    def set(self, **attributes: Any) -> None:
        pass


class _Cursor:
    arraysize = 2

    def __init__(self, rows: list[tuple], description: Any = (("id", "bigint"),)) -> None:
        self.rows = list(rows)
        self.description = description
        self.statements: list[tuple[str, Any]] = []

    def execute(self, sql: str, params: Any = None) -> None:
        self.statements.append((sql, params))

    def fetchmany(self, size: int | None = None) -> list[tuple]:
        size = self.arraysize if size is None else size
        page, self.rows = self.rows[:size], self.rows[size:]
        return page

    def fetchall(self) -> list[tuple]:
        page, self.rows = self.rows, []
        return page

    def __enter__(self) -> _Cursor:
        return self

    def __exit__(self, *exc: Any) -> None:
        return None


@pytest.fixture
def ended(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """How each observed query ended, in order."""
    found: list[Any] = []
    monkeypatch.setattr(trino_telemetry, "trino_query", lambda **kw: _Scope(found))
    monkeypatch.setattr(phlo_observe, "bind_run_entity", lambda event: None)
    return found


@pytest.mark.parametrize("size", [None, 2])
def test_a_short_page_is_the_last_one(ended: list[Any], size: int | None) -> None:
    cursor = _ObservedCursor(_Cursor([(1,), (2,), (3,)]), catalog=None, schema=None)
    cursor.execute("select id from t")
    assert cursor.fetchmany(size) == [(1,), (2,)]
    assert ended == []
    assert cursor.fetchmany(size) == [(3,)]
    assert ended == [None]


def test_a_page_that_fails_ends_the_query_as_failed(ended: list[Any]) -> None:
    inner = _Cursor([(1,)])
    inner.fetchmany = lambda size=None: (_ for _ in ()).throw(OSError("gone"))
    cursor = _ObservedCursor(inner, catalog=None, schema=None)
    cursor.execute("select id from t")
    with pytest.raises(OSError, match="gone"):
        cursor.fetchmany(5)
    assert ended == [OSError]


def _reading(monkeypatch: pytest.MonkeyPatch, cursor: _Cursor) -> tuple[TrinoResource, list[dict]]:
    asked: list[dict] = []

    def open_cursor(self: TrinoResource, **options: Any) -> _Cursor:
        asked.append(options)
        return cursor

    monkeypatch.setattr(TrinoResource, "cursor", open_cursor)
    return TrinoResource(), asked


def test_a_query_brings_names_types_and_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    cursor = _Cursor([(1, "a"), [2, "b"]], [("id", "bigint"), ("name", "varchar")])
    trino, _ = _reading(monkeypatch, cursor)
    found = trino.query("select * from t")
    assert found.columns == ["id", "name"]
    assert found.column_types == ["bigint", "varchar"]
    assert found.rows == [(1, "a"), (2, "b")]


@pytest.mark.parametrize("description", [None, []])
def test_a_query_without_columns_is_an_error(monkeypatch: pytest.MonkeyPatch, description) -> None:
    trino, _ = _reading(monkeypatch, _Cursor([], description))
    with pytest.raises(ValueError, match="did not return column metadata"):
        trino.query("create table t (id int)")


def test_a_statement_without_rows_gives_an_empty_list(monkeypatch: pytest.MonkeyPatch) -> None:
    trino, _ = _reading(monkeypatch, _Cursor([(9,)], None))
    assert trino.execute("create table t (id int)") == []


@pytest.mark.parametrize(
    ("limit", "offset", "rows", "statement", "shown", "more"),
    [
        (2, 0, 3, "SELECT * FROM lake.t LIMIT 3", 2, True),
        (2, 0, 2, "SELECT * FROM lake.t LIMIT 3", 2, False),
        (2, 4, 1, "SELECT * FROM lake.t OFFSET 4 LIMIT 3", 1, False),
        (0, 0, 1, "SELECT * FROM lake.t LIMIT 2", 1, False),
        (9000, 0, 501, "SELECT * FROM lake.t LIMIT 501", 500, True),
    ],
)
def test_a_preview_reads_one_row_more_than_it_shows(
    monkeypatch: pytest.MonkeyPatch,
    limit: int,
    offset: int,
    rows: int,
    statement: str,
    shown: int,
    more: bool,
) -> None:
    cursor = _Cursor([(n,) for n in range(rows)], [("id",)])
    trino, asked = _reading(monkeypatch, cursor)
    page = trino.preview("lake.t", limit=limit, offset=offset, schema="silver")
    assert cursor.statements == [(statement, [])]
    assert asked == [{"schema": "silver"}]
    assert page.rows == [{"id": n} for n in range(shown)]
    assert page.has_more is more
    assert page.column_types == ["unknown"]


def test_columns_are_looked_up_in_lower_case(monkeypatch: pytest.MonkeyPatch) -> None:
    cursor = _Cursor([("Id", "bigint")])
    trino, _ = _reading(monkeypatch, cursor)
    assert trino.relation_columns("lake", "Silver", "Orders") == [("Id", "bigint")]
    ((sql, params),) = cursor.statements
    assert '"lake".information_schema.columns' in sql
    assert params == ["silver", "orders"]


class ConnectionLost(Exception):
    pass


def _with(**attributes: Any) -> Exception:
    error = Exception("query failed")
    for name, value in attributes.items():
        setattr(error, name, value)
    return error


@pytest.mark.parametrize(
    "error",
    [
        Exception("Connection refused"),
        Exception("read timed out"),
        Exception("SERVER_STARTING_UP: Trino server is still initializing"),
        _with(errno=111),
        _with(error_code=SimpleNamespace(name="SERVER_STARTING_UP")),
        _with(error_code=SimpleNamespace(name=None, code="server_starting_up")),
        _with(error_name="SERVER_STARTING_UP"),
        ConnectionLost("bye"),
        type("ReadError", (Exception,), {"__module__": "urllib3.exceptions"})("bye"),
    ],
)
def test_a_server_that_is_starting_is_tried_again(error: Exception) -> None:
    assert _is_transient_trino_error(error)
    outer = RuntimeError("the check failed")
    outer.__cause__ = error
    assert _is_transient_trino_error(outer)


@pytest.mark.parametrize(
    "error",
    [
        Exception("Access Denied: cannot select from t"),
        _with(errno=2),
        _with(error_code=SimpleNamespace(name="SYNTAX_ERROR", code=1), error_name="SYNTAX_ERROR"),
    ],
)
def test_an_answer_that_will_not_change_is_not_tried_again(error: Exception) -> None:
    assert not _is_transient_trino_error(error)


def _waiting(monkeypatch: pytest.MonkeyPatch, answers: list[Exception | None]) -> list[float]:
    clock = SimpleNamespace(now=100.0)
    slept: list[float] = []

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        clock.now += seconds

    left = iter(answers)

    def execute(self: TrinoResource, sql: str, **options: Any) -> list:
        assert (sql, options) == ("SELECT 1", {"schema": "silver"})
        answer = next(left)
        if answer is not None:
            raise answer
        return [(1,)]

    monkeypatch.setattr(resource, "time", SimpleNamespace(monotonic=lambda: clock.now, sleep=sleep))
    monkeypatch.setattr(TrinoResource, "execute", execute)
    return slept


def test_waiting_ends_when_trino_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    refused = ConnectionRefusedError("connection refused")
    slept = _waiting(monkeypatch, [refused, refused, None])
    TrinoResource().wait_ready(timeout=30, interval=2, schema="silver")
    assert slept == [2, 2]


def test_waiting_gives_up_and_keeps_the_last_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    reasons = [ConnectionRefusedError(f"connection refused {n}") for n in range(3)]
    slept = _waiting(monkeypatch, list(reasons))
    with pytest.raises(TimeoutError, match=r"not ready after 6\.0s") as error:
        TrinoResource().wait_ready(timeout=6, interval=2, schema="silver")
    assert slept == [2, 2, 2]
    assert error.value.__cause__ is reasons[-1]


def test_waiting_does_not_hide_a_refusal(monkeypatch: pytest.MonkeyPatch) -> None:
    slept = _waiting(monkeypatch, [PermissionError("access denied")])
    with pytest.raises(PermissionError):
        TrinoResource().wait_ready(timeout=30, interval=2, schema="silver")
    assert slept == []
