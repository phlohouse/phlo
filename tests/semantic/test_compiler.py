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
    load_semantic_layer,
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
    month = datetime.fromisoformat("2026-01-01")
    assert rows == [(month, Decimal("100.0"))]


def test_having_leaves_out_results_and_a_measure_filter_leaves_out_rows(shop, shop_db) -> None:
    assert _rows(
        shop, shop_db, metrics=("revenue",), dimensions=("region",), having=("revenue > 10",)
    ) == [("EU", Decimal("100.0")), ("US", Decimal("30.0"))]
    assert _rows(shop, shop_db, metrics=("open_value",)) == [(Decimal("50.0"),)]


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


def test_a_count_is_zero_where_one_of_two_models_has_no_rows(shop_project, shop_db) -> None:
    file = shop_project / "domains/shop/metrics" / "shop.yml"
    layer_text = file.read_text().replace(
        "agg: sum, expr: amount}\nmetrics:",
        "agg: sum, expr: amount}\n      - {name: refund_rows, agg: count}\nmetrics:",
    )
    file.write_text(
        layer_text
        + "  - {name: refund_count, type: simple, measure: refund_rows}\n"
        + '  - {name: kept_orders, type: derived, expr: "order_volume - refund_count"}\n'
    )
    layer = load_semantic_layer(shop_project)

    rows = _rows(
        layer, shop_db, metrics=("refund_count", "kept_orders", "refunded"), dimensions=("region",)
    )

    # A sum over nothing stays NULL, as in SQL.
    assert rows == [("EU", 1, 1, Decimal("20.0")), ("US", 0, 1, None), (None, 0, 1, None)]


def test_a_division_by_zero_in_a_derived_metric_is_null(shop_project, shop_db) -> None:
    file = shop_project / "domains/shop/metrics" / "shop.yml"
    file.write_text(
        file.read_text()
        + '  - {name: per_order, type: derived, expr: "1 / done", '
        + "metrics: [{name: order_volume, alias: done, filter: \"orders__status = 'done'\"}]}\n"
    )
    rows = _rows(
        load_semantic_layer(shop_project),
        shop_db,
        metrics=("per_order",),
        dimensions=("orders__status",),
    )
    assert rows == [("done", pytest.approx(1 / 3)), ("open", None)]


@pytest.mark.parametrize("zero", ["0", "0.0"])
def test_a_division_by_a_written_zero_is_null(shop_project, shop_db, zero) -> None:
    file = shop_project / "domains/shop/metrics" / "shop.yml"
    file.write_text(
        file.read_text()
        + f'  - {{name: odd, type: derived, expr: "order_volume / {zero}", '
        + "metrics: [{name: order_volume}]}\n"
    )
    assert _rows(load_semantic_layer(shop_project), shop_db, metrics=("odd",)) == [(None,)]


def test_a_foreign_key_keeps_the_values_its_table_does_not_know(shop, shop_db) -> None:
    rows = _rows(shop, shop_db, metrics=("order_volume",), dimensions=("customer",))
    assert (
        rows
        == shop_db.execute(
            "SELECT customer_id, count(*) FROM marts.orders GROUP BY 1 ORDER BY 1"
        ).fetchall()
    )


def test_a_dimension_named_like_an_entity_is_listed_under_its_own_name(shop_project) -> None:
    file = shop_project / "domains/shop/metrics" / "shop.yml"
    file.write_text(
        file.read_text().replace("- {name: region}", "- {name: region}\n      - {name: order}")
    )
    layer = load_semantic_layer(shop_project)
    assert layer is not None
    names = available_dimensions(layer)
    assert len(set(names)) == len(names)
    assert resolve_dimension(layer, "customers__order").model.name == "customers"
    assert "customers__order" in names
