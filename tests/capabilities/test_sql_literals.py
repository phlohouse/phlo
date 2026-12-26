"""Decimal literals keep their digits on the way through the SQL parser."""

from __future__ import annotations

import pytest

from phlo.sql_changes import read_change
from phlo.sql_literals import with_exact_decimals


@pytest.mark.parametrize(
    ("literal", "digits"),
    [
        ("0.5", "1, 1"),
        ("001.10", "3, 2"),
        ("0", "1, 0"),
        ("-2.50", "3, 2"),
        (".5", "1, 1"),
        ("5.", "1, 0"),
        ("0.00", "2, 2"),
    ],
)
def test_a_literal_has_the_precision_that_trino_gives_it(literal: str, digits: str) -> None:
    assert with_exact_decimals(f"SELECT DECIMAL '{literal}'", "trino") == (
        f"SELECT CAST( '{literal}' AS DECIMAL({digits}))"
    )


def test_only_literals_change() -> None:
    sql = "SELECT 'DECIMAL ''1.10''' -- DECIMAL '1.10'\nFROM t WHERE x = CAST('1' AS DECIMAL(4, 1))"
    assert with_exact_decimals(sql, "trino") == sql
    assert with_exact_decimals("SELECT DECIMAL '1.10'", "postgres") == "SELECT DECIMAL '1.10'"


def test_a_price_is_written_with_its_cents() -> None:
    change = read_change(
        "UPDATE shop.p SET price = DECIMAL '1.10'", dialect="trino", catalog="lake"
    )
    assert "CAST('1.10' AS DECIMAL(3, 2))" in change.sql
