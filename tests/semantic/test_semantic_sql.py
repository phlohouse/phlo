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


@pytest.mark.parametrize(
    "clause",
    [
        "GROUP BY status",
        "GROUP BY region, orders.status",
        "GROUP BY ROLLUP (region)",
        "ORDER BY region NULLS FIRST",
        "LIMIT 40 PERCENT",
        "QUALIFY row_number() OVER () = 1",
        "USING SAMPLE 1 ROWS",
    ],
)
def test_a_clause_that_would_change_the_answer_is_not_left_out(shop, clause) -> None:
    with pytest.raises(SemanticQueryError):
        parse_semantic_sql(
            f"SELECT region, revenue FROM semantic.metrics {clause}", shop, dialect="duckdb"
        )
    with pytest.raises(SemanticQueryError, match="NULLS FIRST"):
        parse_semantic_sql(
            "SELECT region, revenue FROM semantic.metrics ORDER BY region DESC nulls first",
            shop,
            dialect="snowflake",
        )
    with pytest.raises(SemanticQueryError, match="DISTINCT ON"):
        parse_semantic_sql(
            "SELECT DISTINCT ON (region) region, revenue FROM semantic.metrics", shop
        )


def test_the_result_is_what_the_sql_says(shop, shop_db) -> None:
    def rows(sql: str):
        compiled = rewrite_semantic_sql(sql, shop, dialect="duckdb")
        assert compiled is not None
        found = shop_db.execute(compiled.sql)
        names = [column[0] for column in found.description]
        assert names == [column.name for column in compiled.columns]
        return names, found.fetchall()

    assert rows("SELECT region FROM semantic.metrics LIMIT 1 OFFSET 1") == (["region"], [("US",)])
    # The columns come in the order of the SELECT.
    assert rows(
        "SELECT M.Order_Volume AS n, m.region FROM semantic.metrics AS m "
        "WHERE m.Region = 'EU' GROUP BY m.region ORDER BY m.n"
    ) == (["n", "region"], [(2, "EU")])
    grouped = "SELECT order_volume AS n, region AS r FROM semantic.metrics GROUP BY "
    assert rows(grouped + "r") == rows(grouped + "2") == rows(grouped + "ALL")
