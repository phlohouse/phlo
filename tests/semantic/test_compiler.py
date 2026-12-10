"""Compiled queries give the right numbers and are written per engine dialect."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

import pytest

from phlo.semantic import (
    SemanticCompiler,
    SemanticQuery,
    SemanticQueryError,
    available_dimensions,
    resolve_dimension,
)
from phlo.semantic.compiler import build_dataset


def _rows(shop, shop_db, **query):
    compiled = SemanticCompiler(shop).compile(SemanticQuery(**query), "duckdb")
    return shop_db.execute(compiled.sql).fetchall()


def test_simple_ratio_and_filtered_metrics_by_a_joined_dimension(shop, shop_db) -> None:
    rows = _rows(
        shop,
        shop_db,
        metrics=("revenue", "order_volume", "aov", "paid", "customers_ordering"),
        dimensions=("region",),
    )
    assert rows == [
        ("EU", Decimal("100.0"), 2, 100.0, 1, 1),
        ("US", Decimal("30.0"), 1, 30.0, 1, 1),
        (None, Decimal("5.0"), 1, 5.0, 1, 1),
    ]


def test_metrics_from_two_models_join_on_the_requested_dimensions(shop, shop_db) -> None:
    rows = _rows(shop, shop_db, metrics=("net_revenue",), dimensions=("region",))
    assert rows == [("EU", Decimal("80.0")), ("US", Decimal("30.0")), (None, Decimal("5.0"))]
    assert _rows(shop, shop_db, metrics=("net_revenue", "refunded")) == [
        (Decimal("115.0"), Decimal("20.0"))
    ]


def test_time_grain_where_having_order_and_limit(shop, shop_db) -> None:
    rows = _rows(
        shop,
        shop_db,
        metrics=("revenue",),
        dimensions=("ordered_at__month",),
        where=("orders__status = 'done'",),
        having=("revenue > 10",),
        order_by=("-revenue",),
        limit=1,
    )
    month = datetime(2026, 1, 1)  # noqa: DTZ001 - DuckDB TIMESTAMP values are naive
    assert rows == [(month, Decimal("100.0"))]


def test_dimensions_alone_list_their_combinations(shop, shop_db) -> None:
    rows = _rows(shop, shop_db, dimensions=("region", "orders__status"))
    assert rows == [("EU", "done"), ("EU", "open"), ("US", "done"), (None, "done")]


def test_dimension_references(shop) -> None:
    assert resolve_dimension(shop, "ordered_at__month").grain == "month"
    assert resolve_dimension(shop, "ordered_at").grain == "day"
    assert resolve_dimension(shop, "order__status").model.name == "orders"
    assert resolve_dimension(shop, "customer").model.name == "customers"
    with pytest.raises(SemanticQueryError, match="ambiguous"):
        resolve_dimension(shop, "status")
    with pytest.raises(SemanticQueryError, match="unknown dimension"):
        resolve_dimension(shop, "colour")
    assert "orders__status" in available_dimensions(shop)
    assert "customers__status" in available_dimensions(shop)


@pytest.mark.parametrize(
    ("query", "message"),
    [
        ({"metrics": ("nope",)}, "unknown metric"),
        ({"metrics": ("refunded",), "dimensions": ("orders__status",)}, "cannot be reached"),
        ({"metrics": ("revenue",), "where": ("lower(region) = 'eu'",)}, "uses lower"),
        ({"metrics": ("revenue",), "where": ("region IN (SELECT 1)",)}, "uses"),
        ({"metrics": ("revenue",), "order_by": ("region",)}, "order by one of"),
        ({"metrics": ("revenue",), "having": ("region = 'x'",)}, "having can only"),
        ({}, "at least one"),
    ],
)
def test_bad_queries_are_refused_with_a_reason(shop, query, message) -> None:
    with pytest.raises(SemanticQueryError, match=message):
        SemanticCompiler(shop).compile(SemanticQuery(**query), "trino")


@pytest.mark.parametrize("dialect", ["trino", "duckdb", "clickhouse", None])
def test_every_dialect_gets_one_read_only_select(shop, dialect) -> None:
    import sqlglot
    from sqlglot import exp

    compiled = SemanticCompiler(shop).compile(
        SemanticQuery(metrics=("net_revenue", "aov"), dimensions=("region",)), dialect
    )
    statement = sqlglot.parse_one(compiled.sql, read=dialect)
    assert isinstance(statement, exp.Select)
    assert not any(isinstance(node, (exp.DDL, exp.DML)) for node in statement.walk())
    assert [column.name for column in compiled.columns] == ["region", "net_revenue", "aov"]
    assert compiled.models == ("orders", "refunds")


def test_flattened_dataset_reproduces_the_metrics(shop, shop_db) -> None:
    dataset = build_dataset(shop, shop.model("orders"), "duckdb")
    assert dataset.main_time_column == "ordered_at"
    assert {metric.name for metric in dataset.metrics} >= {"revenue", "aov", "paid"}
    assert dict(dataset.skipped)["net_revenue"].startswith("it also needs measures of refunds")
    expressions = ", ".join(f"{metric.expression} AS {metric.name}" for metric in dataset.metrics)
    rows = shop_db.execute(
        f"SELECT region, {expressions} FROM ({dataset.sql}) GROUP BY 1 ORDER BY 1 NULLS LAST"
    ).fetchall()
    direct = _rows(
        shop,
        shop_db,
        metrics=tuple(metric.name for metric in dataset.metrics),
        dimensions=("region",),
    )
    assert rows == direct
