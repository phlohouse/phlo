"""A small shop semantic layer and DuckDB tables to run its compiled SQL on."""

from __future__ import annotations

from typing import TYPE_CHECKING

import duckdb
import pytest

from phlo.semantic import SemanticLayer, load_semantic_layer

if TYPE_CHECKING:
    from pathlib import Path

SHOP = """
semantic_models:
  - name: orders
    description: One row per order.
    table: marts.orders
    entities:
      - {name: order, type: primary, expr: order_id}
      - {name: customer, type: foreign, expr: customer_id}
    dimensions:
      - {name: status, label: Order status}
      - name: ordered_at
        type: time
        type_params: {time_granularity: day}
    measures:
      - {name: order_total, agg: sum, expr: amount}
      - {name: order_count, agg: count}
      - {name: buyers, agg: count_distinct, expr: customer_id}
      - {name: paid_orders, agg: sum_boolean, expr: "status = 'done'"}
  - name: customers
    table: marts.customers
    entities:
      - {name: customer, type: primary, expr: customer_id}
    dimensions:
      - {name: region}
      - {name: status, expr: tier}
  - name: refunds
    table: marts.refunds
    entities:
      - {name: refund, type: primary, expr: refund_id}
      - {name: customer, type: foreign, expr: customer_id}
    dimensions:
      - {name: refunded_at, type: time}
    measures:
      - {name: refund_total, agg: sum, expr: amount}
metrics:
  - name: revenue
    label: Revenue
    type: simple
    type_params: {measure: order_total}
    filter: "{{ Dimension('order__status') }} = 'done'"
  - {name: order_volume, type: simple, measure: order_count}
  - name: open_value
    type: simple
    measure: {name: order_total, filter: "orders__status = 'open'"}
  - {name: customers_ordering, type: simple, measure: buyers}
  - {name: paid, type: simple, measure: paid_orders}
  - name: aov
    type: ratio
    numerator: revenue
    denominator: {name: order_volume, filter: "orders__status = 'done'"}
  - {name: refunded, type: simple, measure: refund_total}
  - {name: net_revenue, type: derived, expr: "revenue - coalesce(refunded, 0)"}
"""


@pytest.fixture
def shop_project(tmp_path: Path) -> Path:
    (tmp_path / "domains/shop/metrics").mkdir(parents=True, exist_ok=True)
    (tmp_path / "domains/shop/metrics" / "shop.yml").write_text(SHOP)
    return tmp_path


@pytest.fixture
def shop(shop_project: Path) -> SemanticLayer:
    layer = load_semantic_layer(shop_project)
    assert layer is not None
    return layer


@pytest.fixture
def shop_db() -> duckdb.DuckDBPyConnection:
    connection = duckdb.connect()
    connection.execute(
        """
        CREATE SCHEMA marts;
        CREATE TABLE marts.orders AS SELECT * FROM (VALUES
          (1, 10, 'done', 100.0, TIMESTAMP '2026-01-03 10:00'),
          (2, 10, 'open', 50.0, TIMESTAMP '2026-02-03 11:00'),
          (3, 11, 'done', 30.0, TIMESTAMP '2026-02-05 12:00'),
          (4, 12, 'done', 5.0, TIMESTAMP '2026-02-06 12:00')
        ) t(order_id, customer_id, status, amount, ordered_at);
        CREATE TABLE marts.customers AS SELECT * FROM (VALUES
          (10, 'EU', 'gold'), (11, 'US', 'basic')
        ) t(customer_id, region, tier);
        CREATE TABLE marts.refunds AS SELECT * FROM (VALUES
          (1, 10, 20.0, TIMESTAMP '2026-02-01')
        ) t(refund_id, customer_id, amount, refunded_at);
        """
    )
    return connection
