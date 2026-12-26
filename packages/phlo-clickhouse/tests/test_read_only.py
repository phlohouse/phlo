"""ClickHouse's read-only query path: what it accepts and how it reports types."""

from __future__ import annotations

import pytest
from phlo.capabilities.read_only_query import ReadOnlyQueryInvalid, ReadOnlyQueryUnavailable

from phlo_clickhouse import read_only
from phlo_clickhouse.read_only import ClickHouseReadOnlyQuery, _neutral_type

path = ClickHouseReadOnlyQuery()


def test_accepts_one_select_on_any_database_of_the_project():
    assert path.validate("SELECT a FROM gold.trials WHERE a > 1", "gold") == (
        "SELECT a FROM gold.trials WHERE a > 1"
    )
    assert path.validate("SELECT a FROM trials", "gold").startswith("SELECT")
    # phlo loads into raw and models build into marts, whatever the default database is.
    assert path.validate("SELECT * FROM raw.a JOIN marts.b USING (id)", "default")


@pytest.mark.parametrize(
    "sql",
    [
        "",
        "SELECT 1; SELECT 2",
        "INSERT INTO gold.t VALUES (1)",
        "DROP TABLE gold.t",
        "SELECT * FROM system.users",
        "SELECT * FROM INFORMATION_SCHEMA.tables",
        "SELECT * FROM (SELECT * FROM system.query_log)",
        "SELECT * FROM gold.t WHERE 0 IN system.one",
        "SELECT * FROM gold.t WHERE 0 NOT IN (system.one)",
        "SELECT joinGet('system.one', 'dummy', 0)",
        "SELECT * FROM url('http://x', CSV)",
        "SELECT * FROM file('x')",
        "SELECT 1 INTO OUTFILE 'x'",
    ],
)
def test_refuses_anything_else(sql):
    with pytest.raises(ReadOnlyQueryInvalid):
        path.validate(sql, "gold")


def test_serves_only_the_default_environment(monkeypatch):
    monkeypatch.setattr(read_only, "get_default_environment_ref", lambda: ("prod", "main"))
    assert path.scope("prod", "main")
    with pytest.raises(ReadOnlyQueryUnavailable, match="'staging'"):
        path.scope("staging", "dev")


@pytest.mark.parametrize(
    ("clickhouse", "neutral"),
    [
        ("Nullable(Date)", "date"),
        ("Date32", "date"),
        ("LowCardinality(Nullable(String))", "string"),
        ("DateTime64(3)", "timestamp"),
        ("Nullable(DateTime64(3, 'UTC'))", "timestamp with time zone"),
        ("Decimal(10, 2)", "decimal(10, 2)"),
        ("Int64", "int64"),
    ],
)
def test_types_use_sql_names_notebooks_understand(clickhouse, neutral):
    assert _neutral_type(clickhouse) == neutral


class _Result:
    column_names = ("a",)
    column_types = (("Int64"),)
    result_rows = [(1,), (2,), (3,)]


class _Client:
    def __init__(self, slow=False):
        self.queries = []
        self.commands = []
        self.slow = slow

    def query(self, sql, **kwargs):
        import time

        self.queries.append((sql, kwargs))
        if self.slow:
            time.sleep(1.0)
        return _Result()

    def command(self, sql, **kwargs):
        self.commands.append((sql, kwargs))

    def close(self):
        pass


def _patch(monkeypatch, client):
    class _Resource:
        def __init__(self, database=None):
            pass

        def get_client(self):
            return client

    monkeypatch.setattr(read_only, "ClickHouseResource", _Resource)


def test_the_row_limit_goes_to_the_server(monkeypatch):
    import asyncio

    from phlo.capabilities.read_only_query import ReadOnlyQueryBudget

    client = _Client()
    _patch(monkeypatch, client)
    result = asyncio.run(
        path.run("SELECT a FROM t", scope="db", limit=2, budget=ReadOnlyQueryBudget())
    )
    assert client.queries[0][0] == "SELECT * FROM (SELECT a FROM t) LIMIT 3"
    assert client.queries[0][1]["settings"]["readonly"] == 1
    # Outer joins give NULL for unmatched rows, as on every other engine.
    assert client.queries[0][1]["settings"]["join_use_nulls"] == 1
    assert client.queries[0][1]["settings"]["max_query_size"] > 1_000_000
    assert [row["a"] for row in result["rows"]] == [1, 2]
    assert result["has_more"] is True


def test_a_result_without_rows_still_has_its_columns(monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from phlo.capabilities.read_only_query import ReadOnlyQueryBudget

    class _Empty(_Client):
        def query(self, sql, **kwargs):
            self.queries.append((sql, kwargs))
            described = sql.startswith("DESCRIBE")
            rows = [("at", "Nullable(DateTime64(3, 'UTC'))", "")] if described else []
            return SimpleNamespace(column_names=(), column_types=(), result_rows=rows)

    client = _Empty()
    _patch(monkeypatch, client)
    result = asyncio.run(
        path.run("SELECT at FROM t LIMIT 0", scope="db", limit=2, budget=ReadOnlyQueryBudget())
    )
    assert result == {
        "columns": [{"name": "at", "type": "timestamp with time zone"}],
        "rows": [],
        "has_more": False,
    }
    assert client.queries[1][1]["settings"]["readonly"] == 1


def test_a_time_in_another_zone_is_written_the_way_clickhouse_reads_it():
    assert path.validate("SELECT (at) AT TIME ZONE 'Europe/London' FROM t", "db") == (
        "SELECT toTimeZone((at), 'Europe/London') FROM t"
    )


def test_cancelling_kills_the_server_query(monkeypatch):
    import asyncio

    from phlo.capabilities.read_only_query import ReadOnlyQueryBudget

    client = _Client(slow=True)
    _patch(monkeypatch, client)
    with pytest.raises(ReadOnlyQueryUnavailable, match="cancelled"):
        asyncio.run(
            path.run(
                "SELECT a FROM t",
                scope="db",
                limit=2,
                budget=ReadOnlyQueryBudget(),
                should_cancel=lambda: True,
            )
        )
    assert client.commands[0][0].startswith("KILL QUERY")
    assert client.commands[0][1]["parameters"]["id"].startswith("phlo-notebook-")
