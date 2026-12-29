"""The pipeline wizard scaffolds a phlo-transform model and its key tests."""

from __future__ import annotations

import sqlite3
from contextlib import closing

from phlo.capabilities import PipelineScaffoldContext

from phlo_transform.plugin import TransformProvider
from phlo_transform.wizard import CONTRIBUTION_ID, scaffold


def _context(**values: str) -> PipelineScaffoldContext:
    return PipelineScaffoldContext(
        pipeline_name="orders",
        domain="shop",
        table_name="orders",
        unique_key="order_id",
        fields=["order_id", "amount", "_loaded_at"],
        values=dict(values),
    )


def _run(sql: str, connection: sqlite3.Connection) -> list[tuple]:
    return connection.execute(sql).fetchall()


def test_provider_offers_the_model_contribution() -> None:
    contributions = TransformProvider().get_pipeline_wizard_contributions()
    assert [item.id for item in contributions] == [CONTRIBUTION_ID]
    assert contributions[0].stage == "transform"
    assert "scaffold" not in contributions[0].to_browser_dict()


def test_scaffold_keeps_the_newest_row_per_key_and_tests_the_key() -> None:
    result = scaffold(_context(order_by="_loaded_at"))
    files = {item.path: item.content for item in result.files}
    assert set(files) == {
        "domains/shop/transform/staging/orders_clean.sql",
        "domains/shop/checks/orders_clean_order_id_not_null.sql",
        "domains/shop/checks/orders_clean_order_id_unique.sql",
    }
    assert result.planned_models == ["staging.orders_clean"]

    # Plain SQL the stack's engines share; SQLite stands in for them here.
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.execute("attach ':memory:' as raw")
        connection.execute("attach ':memory:' as staging")
        connection.execute(
            "create table raw.orders (order_id integer, amount integer, _loaded_at text)"
        )
        connection.executemany(
            "insert into raw.orders values (?, ?, ?)",
            [(1, 10, "2025-01-01"), (1, 12, "2025-01-02"), (2, 5, "2025-01-01")],
        )
        model = files["domains/shop/transform/staging/orders_clean.sql"]
        connection.execute(f"create table staging.orders_clean as {model}")
        assert _run("select order_id, amount from staging.orders_clean order by 1", connection) == [
            (1, 12),
            (2, 5),
        ]
        for path in (
            "domains/shop/checks/orders_clean_order_id_not_null.sql",
            "domains/shop/checks/orders_clean_order_id_unique.sql",
        ):
            assert _run(files[path], connection) == []


def test_scaffold_without_order_removes_duplicates_and_cleans_names() -> None:
    result = scaffold(
        _context(model_name="Orders Clean!", schema="Mart", source_relation="lake.raw.Orders")
    )
    model = result.files[0]
    assert model.path == "domains/shop/transform/mart/orders_clean.sql"
    assert model.content.startswith("select distinct")
    assert "from lake.raw.orders" in model.content
