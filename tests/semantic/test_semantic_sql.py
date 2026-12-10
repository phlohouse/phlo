"""SELECT … FROM semantic.metrics compiles like the equivalent API query."""

from __future__ import annotations

from decimal import Decimal

import pytest

from phlo.semantic import SemanticQueryError, parse_semantic_sql, rewrite_semantic_sql


def test_semantic_select_reads_as_a_query(shop) -> None:
    query = parse_semantic_sql(
        "SELECT region, revenue AS rev FROM semantic.metrics "
        "WHERE orders.status <> 'x' GROUP BY region HAVING rev > 1 ORDER BY rev DESC LIMIT 5",
        shop,
    )
    assert query is not None
    assert query.metrics == ("revenue",)
    assert query.dimensions == ("region",)
    assert query.aliases == (("revenue", "rev"),)
    assert query.order_by == ("-rev",)
    assert query.limit == 5


def test_rewrite_runs_on_the_engine(shop, shop_db) -> None:
    compiled = rewrite_semantic_sql(
        "select region, net_revenue from semantic.metrics order by net_revenue desc",
        shop,
        dialect="duckdb",
    )
    assert compiled is not None
    assert shop_db.execute(compiled.sql).fetchall()[0] == ("EU", Decimal("80.0"))


def test_other_sql_is_left_alone(shop) -> None:
    assert rewrite_semantic_sql("SELECT * FROM marts.orders", shop, dialect="trino") is None
    assert rewrite_semantic_sql("SELECT 1 FROM semantic.metrics", None, dialect="trino") is None


@pytest.mark.parametrize(
    ("sql", "message"),
    [
        ("SELECT * FROM semantic.metrics", "SELECT \\* is not supported"),
        ("SELECT revenue + 1 FROM semantic.metrics", "names only"),
        ("SELECT revenue FROM semantic.metrics JOIN marts.x ON true", "one table"),
        ("SELECT revenue FROM semantic.nothing", "unknown semantic table"),
        ("SELECT * FROM marts.orders WHERE id IN (SELECT 1 FROM semantic.metrics)", "one table"),
    ],
)
def test_unsupported_semantic_sql_is_refused(shop, sql, message) -> None:
    with pytest.raises(SemanticQueryError, match=message):
        parse_semantic_sql(sql, shop)
