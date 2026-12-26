"""Which assets a run rebuilds, and in what order they build beside the others."""

from __future__ import annotations

import pytest

from phlo.capabilities.full_refresh import full_refresh_parts, full_refresh_tags, is_full_refresh
from phlo.orchestrators.asset_selection import SelectionError, plan_full_refresh


def test_the_run_tag_names_every_asset_to_rebuild() -> None:
    tags = full_refresh_tags(["sales.orders", "stg"])

    assert is_full_refresh(tags, "sales.orders") and is_full_refresh(tags, "stg")
    assert not is_full_refresh(tags, "orders")
    # phlo-api writes the key as Dagster does.
    assert is_full_refresh({"phlo/full_refresh_asset": "sales/orders"}, "sales.orders")
    assert not is_full_refresh({"phlo/full_refresh_asset": ""}, "orders")
    assert not is_full_refresh({}, "orders")


def test_rebuilds_get_calls_of_their_own_between_what_they_read_and_the_rest() -> None:
    upstream = {"mid": ["stg"], "orders": ["mid"], "late": ["orders"], "last": ["late"]}

    # mid is not selected, and still puts stg before orders.
    assert full_refresh_parts(
        {"stg", "orders", "late", "last"}, full_refresh_tags(["orders", "last"]), upstream
    ) == [({"stg"}, False), ({"orders"}, True), ({"late"}, False), ({"last"}, True)]
    everything = {"stg", "orders", "late"}
    assert full_refresh_parts(everything, full_refresh_tags(everything), upstream) == [
        (everything, True)
    ]
    assert full_refresh_parts(everything, {}, upstream) == [(everything, False)]


def test_an_asset_that_cannot_rebuild_is_refused_by_name() -> None:
    with pytest.raises(SelectionError, match="No full refresh of dlt_orders: it does not support"):
        plan_full_refresh(["dlt_orders", "orders"], {"orders"})
