"""The read-only query path follows the selected query engine, never a name."""

from __future__ import annotations

import pytest

from phlo.capabilities import (
    QueryEngineSpec,
    ReadOnlyQuerySpec,
    ReadOnlyQueryUnavailable,
    resolve_read_only_query,
)
from phlo.capabilities.registry import CapabilityRegistry
from phlo.capabilities.resolver import resolve_capability


class _Path:
    sql_dialect = "ansi"
    display_name = "Fake"

    def scope(self, env, ref):
        return env

    def validate(self, sql, scope):
        return sql

    async def run(self, sql, *, scope, limit, budget, should_cancel=None):
        return {"columns": [], "rows": [], "has_more": False}


@pytest.fixture
def registry(monkeypatch):
    fresh = CapabilityRegistry()
    monkeypatch.setattr("phlo.capabilities.resolver.get_capability_registry", lambda: fresh)
    return fresh


def test_the_path_belongs_to_the_selected_engine(registry):
    registry.register("query_engine", QueryEngineSpec(name="duckdb", provider=object()))
    registry.register("read_only_query", ReadOnlyQuerySpec(name="duckdb", provider=_Path()))
    name, path = resolve_read_only_query()
    assert name == "duckdb"
    assert path.display_name == "Fake"


def test_an_engine_without_a_path_is_refused_not_replaced(registry):
    registry.register("query_engine", QueryEngineSpec(name="trino", provider=object()))
    registry.register("read_only_query", ReadOnlyQuerySpec(name="duckdb", provider=_Path()))
    with pytest.raises(ReadOnlyQueryUnavailable, match="'trino' has no read-only"):
        resolve_read_only_query()
    assert resolve_capability("read_only_query", "trino") is None


def test_no_engine_selected_is_refused(registry):
    with pytest.raises(ReadOnlyQueryUnavailable, match="No query engine"):
        resolve_read_only_query()


@pytest.mark.parametrize(
    ("sql", "says"),
    [("select * form gold.x", "near 'gold', on line 1"), ("select 'abc", "may still be open")],
)
def test_sql_that_cannot_be_read_says_where(sql: str, says: str) -> None:
    from sqlglot import parse
    from sqlglot.errors import SqlglotError

    from phlo.capabilities.read_only_query import unreadable_sql

    with pytest.raises(SqlglotError) as refused:
        parse(sql, read="duckdb")
    assert says in unreadable_sql(refused.value)
