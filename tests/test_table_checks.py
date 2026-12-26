"""A table's checks as SQL that runs again after a change by hand."""

from __future__ import annotations

import duckdb
import pandera.pandas as pa
import pytest

from phlo.table_checks import (
    TableCheck,
    compared,
    one_of,
    read_table_checks,
    schema_checks,
    table_checks_metadata,
    unique,
)


class Orders(pa.DataFrameModel):
    id: int = pa.Field(unique=True, ge=1)
    state: str = pa.Field(isin=["paid", "it's late"], nullable=True)
    share: float = pa.Field(in_range={"min_value": 0, "max_value": 1})

    @pa.check("state")
    def only_python(cls, values):  # noqa: N805 # reason: Pandera passes the class
        return values.notna()


def _broken(checks: list[TableCheck], rows: str) -> dict[str, int]:
    with duckdb.connect() as db:
        db.execute("CREATE SCHEMA raw")
        db.execute(f"CREATE TABLE raw.orders AS SELECT * FROM (VALUES {rows}) t(id, state, share)")
        return {
            check.name: db.sql(f"SELECT count(*) FROM ({check.failing_rows})").fetchall()[0][0]
            for check in checks
        }


def test_a_schema_is_checked_by_the_rows_that_break_it():
    checks = schema_checks("raw.orders", Orders)

    good = _broken(checks, "(1, 'paid', 0.5), (2, NULL, 1.0), (3, 'it''s late', 0)")
    bad = _broken(checks, "(1, 'lost', 0.5), (1, 'paid', NULL), (0, 'paid', 3)")

    assert set(good.values()) == {0}
    assert bad == {
        "id_not_empty": 0,
        "id_unique": 2,
        "id_>=_1": 1,
        "state_accepted_values": 1,
        "share_not_empty": 1,
        "share_>=_0": 0,
        "share_<=_1": 1,
    }


def test_empty_values_are_not_the_same_as_each_other():
    check = unique("raw.orders", ["id", "state"])

    assert _broken([check], "(1, NULL, 1), (1, NULL, 1), (2, 'a', 1), (2, 'a', 1)") == {
        "id_state_unique": 2
    }


@pytest.mark.parametrize("value", ["2020-01-01", float("inf"), None, object()])
def test_a_limit_without_plain_sql_is_left_out(value):
    assert compared("raw.orders", "id", ">=", value) is None
    assert one_of("raw.orders", "id", []) is None


def test_checks_travel_in_an_assets_metadata():
    checks = schema_checks("raw.orders", Orders)

    [value] = table_checks_metadata(checks).values()

    assert read_table_checks(value) == checks
    assert table_checks_metadata([]) == {}
    with pytest.raises(ValueError):
        read_table_checks("[{}]")


@pytest.mark.parametrize(
    ("operator", "broken"), [(">=", [1]), (">", [1, 2]), ("<=", [3]), ("<", [2, 3])]
)
def test_a_bound_finds_the_rows_on_its_wrong_side(operator: str, broken: list[int]) -> None:
    connection = duckdb.connect()
    connection.execute("CREATE TABLE amounts AS SELECT unnest([1, 2, 3, NULL]) AS amount")
    check = compared("amounts", "amount", operator, 2)

    assert check is not None
    rows = connection.execute(check.failing_rows.replace("1 AS broken", "amount")).fetchall()
    assert sorted(row[0] for row in rows) == broken
