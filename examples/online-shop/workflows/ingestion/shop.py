"""Loads from the shop's database and from the payment company's files."""

import sqlite3
from contextlib import closing

import pandas as pd
import pandera.pandas as pa

import phlo


def ask_shop(query: str, *values: str) -> pd.DataFrame:
    """Run a query on the shop's database."""
    with closing(sqlite3.connect("source/shop.db")) as database:
        return pd.read_sql(query, database, params=values)


class Payment(pa.DataFrameModel):
    payment_id: str
    order_id: int
    method: str = pa.Field(isin=["card", "wallet"])
    amount: float = pa.Field(gt=0)
    paid_at: str


@phlo.ingest.dlt(
    table_name="payments",
    unique_key="payment_id",
    validation_schema=Payment,
    group="shop",
    owner="Finance",
    cron="0 6 * * *",
)
def payments(partition_date: str):
    """The payment company's file for one day."""
    return pd.read_csv(f"source/payments/{partition_date}.csv")


class Order(pa.DataFrameModel):
    order_id: int
    customer_id: str
    status: str = pa.Field(isin=["paid", "returned"])
    ordered_at: str
    updated_at: str
    channel: str | None = pa.Field(nullable=True)


@phlo.ingest.dlt(
    table_name="orders",
    unique_key="order_id",
    validation_schema=Order,
    group="shop",
    owner="Sales",
    cron="0 6 * * *",
    freshness_hours=(26, 48),
    on_schema_change="evolve",
)
def orders(partition_date: str):
    """Orders that were placed or changed on one day."""
    return ask_shop("select * from orders where date(updated_at) = ?", partition_date)


class Customer(pa.DataFrameModel):
    version_id: str
    customer_id: str
    name: str
    email: str
    city: str
    updated_at: str


@phlo.ingest.dlt(
    table_name="customers",
    unique_key="version_id",
    validation_schema=Customer,
    group="shop",
    owner="Sales",
    partitioned=False,
    pii={"email": "hash"},
    cron="0 6 * * *",
)
def customers():
    """Every version of every customer that a load has seen."""
    return ask_shop("select customer_id || ' ' || updated_at as version_id, * from customers")


class Product(pa.DataFrameModel):
    product_id: str
    name: str
    category: str
    price: float = pa.Field(gt=0)
    updated_at: str


@phlo.ingest.dlt(
    table_name="products",
    unique_key="product_id",
    validation_schema=Product,
    group="shop",
    owner="Sales",
    partitioned=False,
    cron="0 6 * * *",
)
def products():
    """Everything the shop sells."""
    return ask_shop("select * from products")


class OrderItem(pa.DataFrameModel):
    item_id: str
    order_id: int
    product_id: str
    quantity: int = pa.Field(gt=0)
    unit_price: float = pa.Field(ge=0)


@phlo.ingest.dlt(
    table_name="order_items",
    unique_key="item_id",
    validation_schema=OrderItem,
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
    return ask_shop(query, partition_date)
