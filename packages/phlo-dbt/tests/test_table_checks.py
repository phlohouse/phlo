"""dbt tests as SQL that runs again after a change by hand."""

from __future__ import annotations

from phlo_dbt.table_checks import dbt_table_checks

MODEL = "model.shop.orders"


def _test(name: str, kind: str | None = None, *, about: str = MODEL, **more) -> dict:
    return {
        "name": name,
        "attached_node": about if kind else None,
        "depends_on": {"nodes": [about]},
        "test_metadata": {"name": kind, "kwargs": more.pop("kwargs", {})},
        **more,
    }


def _checks(**tests) -> dict[str, str]:
    nodes = {
        MODEL: {
            "name": "orders",
            "schema": "gold",
            "alias": "orders",
            "relation_name": '"iceberg"."gold"."orders"',
        },
        **{f"test.shop.{name}": test for name, test in tests.items()},
    }
    return {
        check.name: check.failing_rows for check in dbt_table_checks(MODEL, "gold.orders", nodes)
    }


def test_generic_tests_become_sql():
    checks = _checks(
        a=_test("a", "not_null", kwargs={"column_name": "id"}),
        b=_test("b", "unique", kwargs={"column_name": "id"}),
        c=_test("c", "accepted_values", kwargs={"column_name": "state", "values": ["paid"]}),
        d=_test(
            "d", "unique_combination_of_columns", kwargs={"combination_of_columns": ["id", "day"]}
        ),
    )

    assert list(checks) == ["a", "b", "c", "d"]
    assert all('"gold"."orders"' in sql for sql in checks.values())
    assert "NOT IN ('paid')" in checks["c"]


def test_a_test_of_ones_own_runs_as_dbt_compiled_it():
    checks = _checks(mine=_test("mine", compiled_code='select * from "iceberg"."gold"."orders" o'))

    # Without the catalog, so that it reads the environment that the person is in.
    assert checks == {"mine": 'select * from "gold"."orders" o'}


def test_what_has_no_sql_or_is_about_something_else_is_left_out():
    checks = _checks(
        raw=_test("raw", raw_code="select * from {{ ref('orders') }}"),
        some=_test("some", "not_null", kwargs={"column_name": "id"}, config={"where": "id > 3"}),
        other=_test("other", "not_null", about="model.shop.other", kwargs={"column_name": "id"}),
    )

    assert checks == {}
