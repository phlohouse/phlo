"""Tests for reading ``--select`` values as Dagster selection terms."""

import pytest

from phlo_dagster.selection import selection_terms


@pytest.mark.parametrize(
    ("selection", "terms"),
    [
        ("fct_orders", ["fct_orders"]),
        ("+fct_orders", ["*fct_orders"]),
        ("stg/orders+", ["stg/orders*"]),
        ("+orders+", ["*orders*"]),
        # An explicit depth of two or more, and the whole lineage, stay as written.
        ("++fct_orders++", ["++fct_orders++"]),
        ("*fct_orders", ["*fct_orders"]),
        ("*", ["*"]),
        ("tag:layer=c++", ["tag:layer=c++"]),
        ("+marts.orders", ["*marts/orders"]),
        ("tag:phlo.kind=a", ["tag:phlo.kind=a"]),
        ("group:orders, +fct_orders ,", ["group:orders", "*fct_orders"]),
    ],
)
def test_a_single_plus_means_the_whole_lineage(selection, terms):
    assert selection_terms(selection) == terms
