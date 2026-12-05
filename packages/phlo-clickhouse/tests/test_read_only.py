"""ClickHouse's read-only query path: what it accepts and how it reports types."""

from __future__ import annotations

import pytest
from phlo.capabilities.read_only_query import ReadOnlyQueryInvalid, ReadOnlyQueryUnavailable

from phlo_clickhouse import read_only
from phlo_clickhouse.read_only import ClickHouseReadOnlyQuery, _neutral_type

path = ClickHouseReadOnlyQuery()


def test_accepts_one_select_inside_the_scope():
    assert path.validate("SELECT a FROM gold.trials WHERE a > 1", "gold") == (
        "SELECT a FROM gold.trials WHERE a > 1"
    )
    assert path.validate("SELECT a FROM trials", "gold").startswith("SELECT")


@pytest.mark.parametrize(
    "sql",
    [
        "",
        "SELECT 1; SELECT 2",
        "INSERT INTO gold.t VALUES (1)",
        "DROP TABLE gold.t",
        "SELECT * FROM other.t",
        "SELECT * FROM system.users",
        "SELECT * FROM url('http://x', CSV)",
        "SELECT * FROM file('x')",
        "SELECT 1 INTO OUTFILE 'x'",
    ],
)
def test_refuses_anything_else(sql):
    with pytest.raises(ReadOnlyQueryInvalid):
        path.validate(sql, "gold")


def test_serves_only_the_default_environment(monkeypatch):
    monkeypatch.setattr(read_only, "get_default_environment", lambda: "prod")
    assert path.scope("prod", "main")
    with pytest.raises(ReadOnlyQueryUnavailable, match="'staging'"):
        path.scope("staging", "dev")


@pytest.mark.parametrize(
    ("clickhouse", "neutral"),
    [
        ("Nullable(Date)", "date"),
        ("Date32", "date"),
        ("LowCardinality(Nullable(String))", "string"),
        ("DateTime64(3, 'UTC')", "timestamp"),
        ("Decimal(10, 2)", "decimal(10, 2)"),
        ("Int64", "int64"),
    ],
)
def test_types_use_sql_names_notebooks_understand(clickhouse, neutral):
    assert _neutral_type(clickhouse) == neutral
