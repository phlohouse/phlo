"""What phlo looks up in the tables before it counts a metric."""

from __future__ import annotations

import asyncio
import datetime as dt
from typing import TYPE_CHECKING, Any

import pytest

from phlo.capabilities.read_only_query import ReadOnlyQueryInvalid, ReadOnlyQueryRejected
from phlo.semantic import SemanticQuery, SemanticQueryError
from phlo.semantic.run import rewrite_query_sql
from phlo.semantic.tables import compile_on

if TYPE_CHECKING:
    from pathlib import Path

_ZONED = """
    CREATE OR REPLACE TABLE marts.orders AS SELECT * FROM (VALUES
      (1, 10, 'done', 100.0, TIMESTAMPTZ '2026-06-30 22:30:00+00'),
      (2, 10, 'done', 50.0, TIMESTAMPTZ '2026-06-30 23:30:00+00'),
      (3, 11, 'done', 30.0, TIMESTAMPTZ '2026-12-31 23:30:00+00')
    ) AS t(order_id, customer_id, status, amount, ordered_at)
"""


class _Engine:
    sql_dialect = "duckdb"
    display_name = "DuckDB"

    def __init__(self, connection) -> None:
        self.connection = connection
        connection.execute("SET TimeZone = 'UTC'")
        self.ran: list[str] = []

    def scope(self, env: str, ref: str) -> str:
        return "lake"

    def validate(self, sql: str, scope: str) -> str:
        return sql

    async def run(self, sql: str, **_more: Any) -> dict[str, Any]:
        self.ran.append(sql)
        found = self.connection.execute(sql)
        names = [column[0] for column in found.description]
        types = [str(column[1]).lower() for column in found.description]
        return {
            "columns": [{"name": n, "type": t} for n, t in zip(names, types, strict=True)],
            "rows": [dict(zip(names, row, strict=True)) for row in found.fetchall()],
            "has_more": False,
        }


@pytest.fixture
def engine(shop_db) -> _Engine:
    return _Engine(shop_db)


def _in_london(project: Path) -> None:
    (project / "phlo.yaml").write_text("name: shop\ntimezone: Europe/London\n")


def _rows(shop, shop_project, engine: _Engine, **query: Any) -> list[tuple[Any, ...]]:
    compiled = asyncio.run(
        compile_on(shop, SemanticQuery(**query), engine, "lake", root=shop_project)
    )
    return engine.connection.execute(compiled.sql).fetchall()


def test_days_and_months_are_those_of_the_project(shop, shop_project, engine) -> None:
    engine.connection.execute(_ZONED)
    _in_london(shop_project)

    by_day = _rows(
        shop, shop_project, engine, metrics=("revenue",), dimensions=("ordered_at__day",)
    )
    by_month = _rows(
        shop,
        shop_project,
        engine,
        metrics=("revenue",),
        dimensions=("ordered_at__month",),
        where=("ordered_at__day >= DATE '2026-07-01'",),
    )

    # London is an hour ahead in June, and not in December.
    assert [str(day) for day, _ in by_day] == [
        "2026-06-30 00:00:00",
        "2026-07-01 00:00:00",
        "2026-12-31 00:00:00",
    ]
    assert [(str(month), float(revenue)) for month, revenue in by_month] == [
        ("2026-07-01 00:00:00", 50.0),
        ("2026-12-01 00:00:00", 30.0),
    ]


def test_a_time_without_a_zone_and_an_hour_stay_as_they_are(shop, shop_project, engine) -> None:
    _in_london(shop_project)
    query: dict[str, Any] = {"metrics": ("revenue",), "dimensions": ("ordered_at__day",)}
    assert str(_rows(shop, shop_project, engine, **query)[0][0]) == "2026-01-03 00:00:00"
    assert len(engine.ran) == 1

    engine.connection.execute(_ZONED)
    engine.ran.clear()
    hours = _rows(
        shop, shop_project, engine, metrics=("revenue",), dimensions=("ordered_at__hour",)
    )
    assert hours[0][0] == dt.datetime(2026, 6, 30, 22, tzinfo=dt.UTC)
    assert engine.ran == []


def test_a_project_in_utc_has_days_in_utc_whatever_zone_a_time_shows(
    shop, shop_project, engine
) -> None:
    (shop_project / "phlo.yaml").write_text("name: shop\n")
    engine.connection.execute(_ZONED)
    engine.connection.execute("SET TimeZone = 'Asia/Tokyo'")
    rows = _rows(shop, shop_project, engine, metrics=("revenue",), dimensions=("ordered_at__day",))
    assert [str(day) for day, _ in rows] == ["2026-06-30 00:00:00", "2026-12-31 00:00:00"]


def test_a_date_written_as_text_is_compared_as_a_time(shop, shop_project, engine) -> None:
    query: dict[str, Any] = {"metrics": ("order_volume",)}
    for where in (
        "ordered_at__month >= '2026-01-01'",
        "ordered_at__day BETWEEN '2026-01-01' AND '2026-12-31 00:00:00'",
        "ordered_at IN ('2026-01-03')",
    ):
        compiled = asyncio.run(
            compile_on(
                shop, SemanticQuery(**query, where=(where,)), engine, "lake", root=shop_project
            )
        )
        assert "AS TIMESTAMP)" in compiled.sql
        engine.connection.execute(compiled.sql)
    # Other text stays text.
    compiled = asyncio.run(
        compile_on(
            shop,
            SemanticQuery(**query, where=("orders__status = '2026-01-01'",)),
            engine,
            "lake",
            root=shop_project,
        )
    )
    assert "TIMESTAMP" not in compiled.sql


def test_a_joined_table_with_a_key_twice_is_refused(shop, shop_project, engine) -> None:
    query: dict[str, Any] = {"metrics": ("revenue",), "dimensions": ("region",)}
    engine.connection.execute("INSERT INTO marts.customers (customer_id) VALUES (NULL), (NULL)")
    assert _rows(shop, shop_project, engine, **query)

    engine.connection.execute("INSERT INTO marts.customers (customer_id) VALUES (10)")
    with pytest.raises(SemanticQueryError, match="several rows where customer_id is 10"):
        _rows(shop, shop_project, engine, **query)
    # Without the join, nothing is counted twice.
    assert _rows(shop, shop_project, engine, metrics=("revenue",))


def test_semantic_sql_is_checked_the_same_way(shop_project, engine) -> None:
    sql = "SELECT region, revenue FROM semantic.metrics"

    def rewritten(sql: str = sql, **more: Any) -> str:
        return asyncio.run(rewrite_query_sql(sql, engine, "lake", shop_project, **more))

    assert "marts" in rewritten()
    assert rewritten("SELECT 1 FROM marts.orders") == "SELECT 1 FROM marts.orders"

    engine.connection.execute("INSERT INTO marts.customers (customer_id) VALUES (10)")
    with pytest.raises(ReadOnlyQueryInvalid, match="several rows"):
        rewritten()

    def no(checked: str) -> None:
        assert "customers" in checked
        raise PermissionError

    engine.ran.clear()
    with pytest.raises(PermissionError):
        rewritten(allowed=no)
    assert engine.ran == []

    async def away(_sql: str, **_more: Any) -> dict[str, Any]:
        raise ReadOnlyQueryRejected("no such table")

    engine.run = away
    with pytest.raises(ReadOnlyQueryInvalid, match="no such table"):
        rewritten()


def test_a_schema_called_semantic_is_left_alone_without_a_layer(tmp_path, engine) -> None:
    sql = "SELECT 1 FROM semantic.metrics"
    assert asyncio.run(rewrite_query_sql(sql, engine, "lake", tmp_path)) == sql
