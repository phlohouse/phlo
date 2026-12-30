"""The driver by which Superset asks phlo's API, as the Superset container runs it."""

from __future__ import annotations

import json
import sys
import threading
from datetime import UTC, date, datetime, time
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import import_module
from importlib.metadata import distributions
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlsplit

import pytest
import requests

import phlo_superset

if TYPE_CHECKING:
    from collections.abc import Iterator
    from types import ModuleType

DRIVER = Path(phlo_superset.__file__).parent / "container" / "driver"


@pytest.fixture
def phlo_sql(monkeypatch: pytest.MonkeyPatch) -> Iterator[ModuleType]:
    monkeypatch.syspath_prepend(str(DRIVER))
    yield import_module("phlo_sql.dbapi")
    for name in [name for name in sys.modules if name.split(".")[0] == "phlo_sql"]:
        del sys.modules[name]


@pytest.fixture
def api() -> Iterator[dict[str, Any]]:
    """An API with one answer, which keeps what it was asked."""
    state: dict[str, Any] = {"status": 200, "answer": {}, "asked": []}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers.get("content-length") or 0))
            asked = urlsplit(self.path)
            query = {key: value[0] for key, value in parse_qs(asked.query).items()}
            state["asked"].append((asked.path, query, json.loads(body) if body else None))
            state["token"] = self.headers["authorization"]
            answer = state["answer"]
            sent = json.dumps(answer(query) if callable(answer) else answer).encode()
            self.send_response(state["status"])
            self.send_header("content-length", str(len(sent)))
            self.end_headers()
            self.wfile.write(sent)

        do_GET = do_POST

        def log_message(self, *_args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state["port"] = server.server_port
    yield state
    server.shutdown()
    server.server_close()


def _rows(*columns: tuple[str, str, Any], has_more: bool = False) -> dict[str, Any]:
    return {
        "columns": [{"name": name, "type": kind} for name, kind, _ in columns],
        "rows": [{name: value for name, _, value in columns}],
        "has_more": has_more,
    }


def test_a_query_gives_rows_of_pythons_own_values(phlo_sql, api) -> None:
    api["answer"] = _rows(
        ("day", "date", "2026-01-02"),
        ("at", "timestamp", "2026-01-02T03:04:05"),
        ("there", "timestamp with time zone", "2026-01-02T03:04:05Z"),
        ("clock", "time", "03:04:05"),
        ("price", "decimal(4,2)", "1.50"),
        ("share", "double", "NaN"),
        ("far", "date", "20000-01-01"),
        ("big", "hugeint", 2**100),
        ("name", "varchar", "2026-01-02"),
        ("nothing", "date", None),
    )
    cursor = phlo_sql.connect("127.0.0.1", api["port"], token="t", env="prod").cursor()
    cursor.execute("select 1")

    row = cursor.fetchone()
    assert row[:5] == (
        date(2026, 1, 2),
        datetime.fromisoformat("2026-01-02T03:04:05"),
        datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC),
        time(3, 4, 5),
        Decimal("1.50"),
    )
    assert row[5] != row[5]
    assert row[6:] == ("20000-01-01", Decimal(2**100), "2026-01-02", None)
    assert cursor.fetchone() is None and cursor.fetchall() == []
    assert cursor.description[7][:2] == ("big", "decimal(38,0)")
    assert api["token"] == "Bearer t"
    assert api["asked"] == [
        ("/api/v1/queries/rows", {"env": "prod"}, {"sql": "select 1", "row_limit": 100_000})
    ]


def test_what_goes_wrong_is_said_in_the_apis_words(phlo_sql, api) -> None:
    cursor = phlo_sql.connect("127.0.0.1", api["port"]).cursor()
    api.update(status=422, answer={"error": {"message": "This changes data."}})
    with pytest.raises(phlo_sql.ProgrammingError, match="^This changes data.$"):
        cursor.execute("delete from t")
    api["status"] = 401
    with pytest.raises(phlo_sql.OperationalError, match="does not take the token"):
        cursor.execute("select 1")
    api.update(status=502, answer=[])
    with pytest.raises(phlo_sql.OperationalError, match="status 502"):
        cursor.execute("select 1")
    # Half an answer would make a wrong chart.
    api.update(status=200, answer=_rows(("a", "integer", 1), has_more=True))
    with pytest.raises(phlo_sql.ProgrammingError, match="more than 100,000 rows"):
        cursor.execute("select 1")
    with pytest.raises(phlo_sql.OperationalError, match="phlo services status"):
        phlo_sql.connect("127.0.0.1", 1).cursor().execute("select 1")


def test_a_proxy_for_the_internet_is_not_used(phlo_sql, api, monkeypatch) -> None:
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    with pytest.raises(requests.exceptions.ProxyError):
        requests.get(f"http://127.0.0.1:{api['port']}/", timeout=5)
    api["answer"] = _rows(("a", "integer", 1))
    cursor = phlo_sql.connect("127.0.0.1", api["port"]).cursor()
    assert cursor.execute("select 1").fetchall() == [(1,)]


def test_every_engine_of_the_driver_is_announced_to_sqlalchemy(phlo_sql) -> None:
    """Superset finds a database by these names, in the metadata beside the code."""
    pytest.importorskip("sqlalchemy")
    found = {
        entry.name: entry.load()
        for one in distributions(path=[str(DRIVER)])
        for entry in one.entry_points
        if entry.group == "sqlalchemy.dialects"
    }
    assert {name: (kind.name, kind.driver) for name, kind in found.items()} == {
        "duckdb.phlo": ("duckdb", "phlo"),
        "clickhouse.phlo": ("clickhouse", "phlo"),
    }


def test_tables_and_columns_are_listed_to_the_last_page(phlo_sql, api) -> None:
    sqlalchemy = pytest.importorskip("sqlalchemy")

    def answer(query: dict[str, str]) -> dict[str, Any]:
        if "table" in query:
            items = [{"name": "n", "data_type": "hugeint", "nullable": True}]
            return {"items": items if query["table"] == "one" else [], "next_offset": None}
        if "schema" not in query:
            return {"items": [{"name": "gold"}], "next_offset": None}
        if query["offset"] == "0":
            return {"items": [{"name": "one", "kind": "table"}], "next_offset": 1}
        return {
            "items": [{"name": "two", "kind": "table"}, {"name": "seen", "kind": "view"}],
            "next_offset": None,
        }

    api["answer"] = answer
    dialect = import_module("phlo_sql.dialect").DuckDBByPhlo()
    url = sqlalchemy.engine.make_url(f"duckdb+phlo://superset:a%2Fb@127.0.0.1:{api['port']}/prod")
    arguments, named = dialect.create_connect_args(url)
    assert (arguments, named["token"], named["env"]) == ([], "a/b", "prod")

    class Connected:
        connection = phlo_sql.connect(**named)

    assert dialect.do_ping(Connected.connection)
    assert dialect.get_schema_names(Connected) == ["gold"]
    assert dialect.get_table_names(Connected, "gold") == ["one", "two"]
    assert dialect.get_view_names(Connected) == ["seen"]
    assert dialect.has_table(Connected, "one", "gold")
    assert not dialect.has_table(Connected, "three", "gold")
    column = dialect.get_columns(Connected, "one", "gold")[0]
    assert column["type"].get_col_spec() == "decimal(38,0)" and column["nullable"]
    for missing in (("three", "gold"), ("one", None)):
        with pytest.raises(sqlalchemy.exc.NoSuchTableError):
            dialect.get_columns(Connected, *missing)
    api.update(status=502, answer={"error": {"message": "Query catalogue is unavailable."}})
    with pytest.raises(sqlalchemy.exc.OperationalError, match="Query catalogue is unavailable"):
        dialect.get_schema_names(Connected)
    # SQLAlchemy gives the schema by its place.
    assert dialect.get_pk_constraint(Connected, "one", "gold")["constrained_columns"] == []
    assert dialect.get_indexes(Connected, "one", "gold") == []
