"""What the protection of ``main`` lets through, and what it refuses."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from phlo_trino import sql_policy


@pytest.fixture(autouse=True)
def _protected_main(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        sql_policy, "get_operational_settings", lambda: SimpleNamespace(protect_main=True)
    )


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1",
        "VALUES 1, 2",
        "DESCRIBE orders",
        "SHOW COLUMNS FROM orders",
        "EXPLAIN SELECT 1",
        "EXPLAIN DELETE FROM orders",
        "EXPLAIN ANALYZE SELECT 1",
        "/* slow? */ explain analyze -- why\n verbose SELECT * FROM orders",
    ],
)
def test_reading_main_is_allowed(sql: str) -> None:
    sql_policy.require_governed_sql(sql, ref="main", catalog="lake")


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM orders",
        "EXPLAIN ANALYZE DELETE FROM orders",
        "EXPLAIN ANALYZE VERBOSE INSERT INTO orders SELECT 1",
        "EXPLAIN ANALYZE SELECT * FROM TABLE(system.query(query => 'DELETE FROM orders'))",
        "EXPLAIN ANALYZE EXPLAIN ANALYZE DELETE FROM orders",
        "CREATE SCHEMA raw",
        "SELECT * FROM TABLE(system.query(query => 'DELETE FROM orders'))",
        "SELECT 1; DELETE FROM orders",
    ],
)
def test_changing_main_is_refused(sql: str) -> None:
    with pytest.raises(PermissionError):
        sql_policy.require_governed_sql(sql, ref="main", catalog="lake")


@pytest.mark.parametrize(
    ("sql", "allowed"),
    [
        ("CREATE SCHEMA IF NOT EXISTS raw", True),
        ("CREATE SCHEMA lake_dev.raw", True),
        ("CREATE SCHEMA lake.raw", False),
        ("DROP SCHEMA lake.raw", False),
        ("DELETE FROM raw.orders", True),
        ("DELETE FROM lake.raw.orders", False),
        ("CALL system.rollback()", False),
    ],
)
def test_a_branch_changes_only_its_own_catalog(sql: str, allowed: bool) -> None:
    if allowed:
        sql_policy.require_governed_sql(sql, ref="dev", catalog="lake_dev")
        return
    with pytest.raises(PermissionError):
        sql_policy.require_governed_sql(sql, ref="dev", catalog="lake_dev")
