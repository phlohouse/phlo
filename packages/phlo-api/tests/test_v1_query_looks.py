"""DESCRIBE, SHOW and EXPLAIN on the Query page, and the answers that JSON has no numbers for."""

from __future__ import annotations

import asyncio
import json

import pytest
from phlo.capabilities.read_only_query import ReadOnlyCatalogRelations, ReadOnlyQueryInvalid

from phlo_api.api.v1_query_looks import Look, explained_query, look_sql, read_look
from phlo_api.plain_values import csv_cell, finite


@pytest.mark.parametrize("dialect", ["duckdb", "trino", "clickhouse"])
@pytest.mark.parametrize(
    ("sql", "look"),
    [
        ("describe raw.customers;", Look("columns", "raw", "customers")),
        ("-- what is in it\nDESC TABLE lake.raw.customers", Look("columns", "raw", "customers")),
        ("describe customers", Look("columns", None, "customers")),
        ('describe raw."Odd name"', Look("columns", "raw", "Odd name")),
        ("show columns from raw.customers", Look("columns", "raw", "customers")),
        ("show tables", Look("tables")),
        ("show all tables", Look("tables")),
        ("show tables from raw like 'cust%'", Look("tables", "raw", like="cust%")),
        ("SHOW SCHEMAS", Look("schemas")),
        ("select 1", None),
        ("show roles", None),
        ("drop table raw.customers", None),
    ],
)
def test_a_look_is_read_the_same_for_every_engine(dialect, sql, look):
    assert read_look(sql, dialect=dialect, scope="lake") == look


@pytest.mark.parametrize(
    "sql",
    [
        "show create table raw.customers",
        "describe",
        "describe select 1",
        "describe other.raw.customers",
        "describe raw.customers; drop table raw.customers",
        "show tables from raw where 1 = 1",
    ],
)
def test_a_look_that_is_not_known_says_what_is(sql):
    with pytest.raises(ReadOnlyQueryInvalid):
        read_look(sql, dialect="duckdb", scope="lake")


def test_the_query_after_explain_is_left_as_typed():
    assert explained_query("/* why */ explain\nselect 1 -- one", "duckdb") == "select 1 -- one"
    assert explained_query("select 'explain'", "duckdb") is None
    with pytest.raises(ReadOnlyQueryInvalid):
        explained_query("explain analyze delete from raw.customers", "duckdb")


def _look(look: Look, rows: list[dict[str, str]]) -> str:
    async def read(sql: str, limit: int) -> dict:
        assert "SEEN_TABLES" in sql
        return {"rows": rows}

    seen = ReadOnlyCatalogRelations(
        schemas="SEEN_SCHEMAS", tables="SEEN_TABLES", columns="SEEN_COLUMNS"
    )
    return asyncio.run(look_sql(look, seen, read))


def test_a_look_reads_only_the_lists_the_caller_may_see():
    assert "SEEN_COLUMNS" in _look(
        Look("columns", None, "it's"), [{"table_schema": "raw", "table_name": "it's"}]
    )
    assert "'it''s'" in _look(
        Look("columns", None, "it's"), [{"table_schema": "raw", "table_name": "it's"}]
    )
    with pytest.raises(ReadOnlyQueryInvalid, match="that you can see"):
        _look(Look("columns", "raw", "secrets"), [])
    with pytest.raises(ReadOnlyQueryInvalid, match="Say which"):
        _look(
            Look("columns", None, "a"),
            [
                {"table_schema": "raw", "table_name": "a"},
                {"table_schema": "gold", "table_name": "a"},
            ],
        )


def test_infinity_nan_and_nested_values_can_be_kept_and_downloaded():
    rows = finite([{"a": float("inf"), "b": [float("nan"), 1.5], "c": {"d": float("-inf")}}])
    assert rows == [{"a": "Infinity", "b": ["NaN", 1.5], "c": {"d": "-Infinity"}}]
    json.dumps(rows, allow_nan=False)
    assert [csv_cell(value) for value in (True, False, [1, 2], {"a": 1}, None, 1)] == [
        "true",
        "false",
        "[1, 2]",
        '{"a": 1}',
        None,
        1,
    ]
