"""Selection and run planning for ``phlo materialize`` on Airflow."""

from __future__ import annotations

import pytest
from phlo.capabilities.specs import AssetSpec, PartitionSpec, RunGroupSpec, RunSpec
from phlo.orchestrators.asset_selection import SelectionError, resolve_selection

from phlo_airflow.naming import asset_dag_ids
from phlo_airflow.runs import plan_runs


def _asset(key, deps=(), **extra):
    return AssetSpec(
        key=key,
        group=extra.pop("group", "sales"),
        description=None,
        deps=list(deps),
        run=RunSpec(fn=lambda ctx: []),
        **extra,
    )


ASSETS = [
    _asset("raw_orders", kinds={"dlt"}),
    _asset("orders", ["raw_orders"], kinds={"dbt"}),
    _asset("revenue", ["orders"], kinds={"dbt"}, group="finance", tags={"tier": "gold"}),
]


@pytest.mark.parametrize(
    ("selection", "expected"),
    [
        ("orders", ["orders"]),
        ("raw_orders+", ["raw_orders", "orders", "revenue"]),
        ("+orders", ["raw_orders", "orders"]),
        ("group:finance", ["revenue"]),
        ("kind:dbt", ["orders", "revenue"]),
        ("tag:tier=gold", ["revenue"]),
        ("revenue,raw_orders", ["raw_orders", "revenue"]),
        ("*", ["raw_orders", "orders", "revenue"]),
    ],
)
def test_selection(selection, expected):
    assert resolve_selection(selection, ASSETS) == expected


@pytest.mark.parametrize("selection", ["", "missing", "group:none"])
def test_bad_selection_fails(selection):
    with pytest.raises(SelectionError):
        resolve_selection(selection, ASSETS)


def test_plan_runs_once_per_dag_and_partition():
    group = RunGroupSpec(name="shop", fn=lambda ctx, keys: None)
    assets = [
        AssetSpec(
            key="a",
            group=None,
            description=None,
            run=RunSpec(fn=lambda c: [], group=group),
            partitions=PartitionSpec(kind="daily"),
        ),
        AssetSpec(
            key="b",
            group=None,
            description=None,
            run=RunSpec(fn=lambda c: [], group=group),
            partitions=PartitionSpec(kind="daily"),
        ),
        AssetSpec(key="c", group=None, description=None, deps=["a"], run=RunSpec(fn=lambda c: [])),
    ]
    runs = plan_runs(["a", "b", "c"], assets, asset_dag_ids(assets), ["2026-01-01", "2026-01-02"])
    assert [(r.assets, r.partition) for r in runs] == [
        (["a", "b"], "2026-01-01"),
        (["a", "b"], "2026-01-02"),
        (["c"], None),
    ]


def test_unpartitioned_upstream_runs_first_and_once():
    assets = [
        AssetSpec(key="lookup", group=None, description=None, run=RunSpec(fn=lambda c: [])),
        AssetSpec(
            key="events",
            group=None,
            description=None,
            deps=["lookup"],
            run=RunSpec(fn=lambda c: []),
            partitions=PartitionSpec(kind="daily"),
        ),
    ]
    runs = plan_runs(["lookup", "events"], assets, asset_dag_ids(assets), ["d1", "d2"])
    assert [(r.assets, r.partition) for r in runs] == [
        (["lookup"], None),
        (["events"], "d1"),
        (["events"], "d2"),
    ]
