"""What each table must look like. A row that does not fit is never saved."""

from __future__ import annotations

import pandera.pandas as pa


class CustomerSchema(pa.DataFrameModel):
    version_id: str
    customer_id: str
    name: str
    email: str
    city: str
    updated_at: str


class ProductSchema(pa.DataFrameModel):
    product_id: str
    name: str
    category: str
    price: float = pa.Field(gt=0)
    updated_at: str


class OrderSchema(pa.DataFrameModel):
    order_id: int
    customer_id: str
    status: str = pa.Field(isin=["paid", "returned"])
    ordered_at: str
    updated_at: str
    channel: str | None = pa.Field(nullable=True)


class OrderItemSchema(pa.DataFrameModel):
    item_id: str
    order_id: int
    product_id: str
    quantity: int = pa.Field(gt=0)
    unit_price: float = pa.Field(ge=0)


class PaymentSchema(pa.DataFrameModel):
    payment_id: str
    order_id: int
    method: str
    amount: float
    paid_at: str
