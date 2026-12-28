"""Behavioral rules for DuckDB SQL access-policy rewriting, CTE shadowing, and mask validation."""

from __future__ import annotations

import pytest
from phlo.security.access_policy import AccessPolicies, TableAccessPolicy

from phlo_duckdb import access_policies
from phlo_duckdb.access_policies import AccessPolicyViolation, LakeLayout


def _policies() -> AccessPolicies:
    return AccessPolicies(
        tables=[
            TableAccessPolicy(
                table="sales.customers",
                roles=["analyst"],
                column_masks={"email": "'***'"},
                row_filter="region = 'uk'",
            ),
        ]
    )


def _layout() -> LakeLayout:
    return LakeLayout(
        catalog="lake",
        current_schema="sales",
        schemas=frozenset({"sales"}),
        views={},
        relations=frozenset({("sales", "customers")}),
        _columns={("sales", "customers"): ["id", "email", "region"]},
    )


def test_duckdb_access_policies_rejects_cte_shadowing_protected_table() -> None:
    sql = "WITH customers AS (SELECT 1 AS id) SELECT * FROM customers"
    with pytest.raises(AccessPolicyViolation, match="customers"):
        access_policies.apply_access_policies(sql, _policies(), _layout())


def test_duckdb_access_policies_preserves_alias_and_rewrites_unaliased_columns() -> None:
    import sqlglot
    from sqlglot import exp

    rewritten_aliased = access_policies.apply_access_policies(
        "SELECT c.id, c.email FROM sales.customers AS c",
        _policies(),
        _layout(),
    )
    parsed_aliased = sqlglot.parse_one(rewritten_aliased, read="duckdb")
    subqueries = list(parsed_aliased.find_all(exp.Subquery))
    assert len(subqueries) == 1
    assert subqueries[0].alias == "c"
    outer_cols = [
        (col.table, col.name) for col in parsed_aliased.expressions if isinstance(col, exp.Column)
    ]
    assert outer_cols == [("c", "id"), ("c", "email")]
    inner_select = subqueries[0].this
    assert isinstance(inner_select, exp.Select)
    masked_email = [
        expr
        for expr in inner_select.expressions
        if isinstance(expr, exp.Alias) and expr.alias == "email"
    ]
    assert len(masked_email) == 1
    assert masked_email[0].this == exp.Literal.string("***")

    rewritten_unaliased = access_policies.apply_access_policies(
        "SELECT sales.customers.id, sales.customers.email FROM sales.customers",
        _policies(),
        _layout(),
    )
    parsed_unaliased = sqlglot.parse_one(rewritten_unaliased, read="duckdb")
    unaliased_subqueries = list(parsed_unaliased.find_all(exp.Subquery))
    assert len(unaliased_subqueries) == 1
    assert unaliased_subqueries[0].alias == "customers"
    unaliased_cols = [
        (col.db, col.table, col.name)
        for col in parsed_unaliased.expressions
        if isinstance(col, exp.Column)
    ]
    assert unaliased_cols == [("", "customers", "id"), ("", "customers", "email")]


def test_duckdb_access_policies_rejects_malicious_mask_expressions() -> None:
    for bad_mask in ("1, 2", "1 FROM other_table"):
        with pytest.raises(ValueError, match="single SQL expression"):
            access_policies._check_expression(bad_mask, "column mask")


def test_duckdb_access_policies_rejects_views_nested_beyond_max_depth() -> None:
    depth = access_policies._MAX_VIEW_DEPTH + 2
    views = {
        ("sales", f"v{i}"): f"CREATE VIEW sales.v{i} AS SELECT * FROM sales.v{i + 1}"
        for i in range(depth)
    }
    views[("sales", f"v{depth}")] = f"CREATE VIEW sales.v{depth} AS SELECT * FROM sales.customers"
    layout = LakeLayout(
        catalog="lake",
        current_schema="sales",
        schemas=frozenset({"sales"}),
        views=views,
        relations=frozenset({("sales", "customers"), *views.keys()}),
        _columns={("sales", "customers"): ["id", "email", "region"]},
    )
    with pytest.raises(AccessPolicyViolation, match="Views nest too deeply"):
        access_policies.apply_access_policies("SELECT * FROM sales.v0", _policies(), layout)
