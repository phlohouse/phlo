"""Loads from the shop's database and from the payment company's files."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import dlt
import pandas as pd

import phlo
from workflows.schemas.shop import (
    CustomerSchema,
    OrderItemSchema,
    OrderSchema,
    PaymentSchema,
    ProductSchema,
)

SOURCE = Path("source")


def read_shop(name: str, query: str, *values: str):
    """Run a query on the shop's database and hand the rows to dlt."""
    with closing(sqlite3.connect(SOURCE / "shop.db")) as database:
        rows = pd.read_sql(query, database, params=values)
    return dlt.resource(rows.to_dict(orient="records"), name=name)


@phlo.ingest.dlt(
    table_name="products",
    unique_key="product_id",
    validation_schema=ProductSchema,
    group="shop",
    owner="Sales",
    partitioned=False,
    cron="0 6 * * *",
)
def products():
    """Everything the shop sells."""
    return read_shop("products", "select * from products")


@phlo.ingest.dlt(
    table_name="customers",
    unique_key="version_id",
    validation_schema=CustomerSchema,
    group="shop",
    owner="Sales",
    partitioned=False,
    pii={"email": "hash"},
    cron="0 6 * * *",
)
def customers():
    """Every version of every customer that a load has seen."""
    return read_shop(
        "customers",
        "select customer_id || ' ' || updated_at as version_id, * from customers",
    )


@phlo.ingest.dlt(
    table_name="orders",
    unique_key="order_id",
    validation_schema=OrderSchema,
    group="shop",
    owner="Sales",
    cron="0 6 * * *",
    freshness_hours=(26, 48),
    on_schema_change="evolve",
)
def orders(partition_date: str):
    """Orders that were placed or changed on one day."""
    return read_shop("orders", "select * from orders where date(updated_at) = ?", partition_date)


@phlo.ingest.dlt(
    table_name="order_items",
    unique_key="item_id",
    validation_schema=OrderItemSchema,
    group="shop",
    owner="Sales",
    cron="0 6 * * *",
)
def order_items(partition_date: str):
    """What was in the orders that were placed or changed on one day."""
    query = """
        select order_items.*
        from order_items join orders using (order_id)
        where date(orders.updated_at) = ?
    """
    return read_shop("order_items", query, partition_date)


@phlo.ingest.dlt(
    table_name="payments",
    unique_key="payment_id",
    validation_schema=PaymentSchema,
    group="shop",
    owner="Finance",
    cron="0 6 * * *",
)
def payments(partition_date: str):
    """The payment company's file for one day."""
    rows = pd.read_csv(SOURCE / "payments" / f"{partition_date}.csv")
    return dlt.resource(rows.to_dict(orient="records"), name="payments")
