"""WAP selections resolve to concrete asset keys against Dagster's asset graph."""

import asyncio

import pytest

from phlo_dagster.wap_selection import (
    WapSelectionError,
    resolve_selection_from_nodes,
    resolve_wap_selection,
)

JOB = "__ASSET_JOB"


def node(path, *, deps=(), group="default", tags=None, partitioned=True, **overrides):
    payload = {
        "assetKey": {"path": path.split("/")},
        "dependencyKeys": [{"path": dep.split("/")} for dep in deps],
        "groupName": group,
        "tags": [{"key": key, "value": value} for key, value in (tags or {}).items()],
        "kinds": [],
        "owners": [{"__typename": "TeamAssetOwner", "team": "data"}],
        "jobNames": [JOB],
        "isMaterializable": True,
        "isPartitioned": partitioned,
        "partitionDefinition": {"description": "Daily, starting 2024-01-01 UTC."}
        if partitioned
        else None,
        "repository": {"name": "__repository__", "location": {"name": "code"}},
    }
    payload.update(overrides)
    return payload


NODES = [
    node("dlt_orders", group="orders", tags={"layer": "bronze"}),
    node("stg/orders", deps=["dlt_orders"], group="orders"),
    node("fct_orders", deps=["stg/orders"], group="marts"),
    node("raw_source", isMaterializable=False),
    node("elsewhere", repository={"name": "__repository__", "location": {"name": "other"}}),
    node("seed_regions", partitioned=False),
]


@pytest.mark.parametrize(
    ("selection", "keys"),
    [
        ("dlt_orders", ("dlt_orders",)),
        ("group:orders", ("dlt_orders", "stg/orders")),
        ("tag:layer=bronze", ("dlt_orders",)),
        ("+fct_orders", ("dlt_orders", "fct_orders", "stg/orders")),
        ("*fct_orders", ("dlt_orders", "fct_orders", "stg/orders")),
        ("++fct_orders", ("dlt_orders", "fct_orders", "stg/orders")),
        ("dlt_orders+", ("dlt_orders", "fct_orders", "stg/orders")),
        ("+stg/orders+", ("dlt_orders", "fct_orders", "stg/orders")),
        ("dlt_orders, fct_orders", ("dlt_orders", "fct_orders")),
    ],
)
def test_selection_syntax_matches_non_wap_materialize(selection, keys):
    resolved = resolve_selection_from_nodes(NODES, selection, job_name=JOB, location="code")
    assert resolved.keys == keys
    assert resolved.partitioned


@pytest.mark.parametrize(
    "selection",
    ["raw_source", "elsewhere", "missing", " , ", "group:typo", "dlt_orders,group:typo"],
)
def test_unlaunchable_or_unknown_selection_is_refused(selection):
    with pytest.raises(WapSelectionError):
        resolve_selection_from_nodes(NODES, selection, job_name=JOB, location="code")


def test_unpartitioned_selection_is_reported():
    resolved = resolve_selection_from_nodes(NODES, "seed_regions", job_name=JOB, location="code")
    assert resolved.keys == ("seed_regions",)
    assert not resolved.partitioned


def test_unpartitioned_assets_join_a_partitioned_run():
    # Seeds upstream, daily marts, an unpartitioned export downstream: one run,
    # as Dagster runs it without WAP.
    nodes = [
        *NODES,
        node("orders_export", deps=["fct_orders"], group="orders", partitioned=False),
    ]
    resolved = resolve_selection_from_nodes(
        nodes,
        "seed_regions,dlt_orders,fct_orders,orders_export",
        job_name=JOB,
        location="code",
    )
    assert resolved.keys == ("dlt_orders", "fct_orders", "orders_export", "seed_regions")
    assert resolved.partitioned_keys == ("dlt_orders", "fct_orders")
    assert resolved.partitioned


def test_a_selection_says_which_assets_can_rebuild_their_table():
    nodes = [
        node("dlt_orders"),
        node("orders", deps=["dlt_orders"], tags={"phlo/full_refresh": "supported"}),
    ]
    resolved = resolve_selection_from_nodes(nodes, "+orders", job_name=JOB, location="code")
    assert resolved.refreshable_keys == ("orders",)


def test_two_partitionings_cannot_be_one_run():
    monthly = node(
        "monthly_rollup",
        partitionDefinition={"description": "Monthly, starting 2024-01-01 UTC."},
    )
    with pytest.raises(WapSelectionError, match="different partitionings") as refused:
        resolve_selection_from_nodes(
            [*NODES, monthly],
            "dlt_orders,monthly_rollup,seed_regions",
            job_name=JOB,
            location="code",
        )
    assert "Daily, starting 2024-01-01 UTC." in str(refused.value)
    assert "Monthly, starting 2024-01-01 UTC." in str(refused.value)


def test_resolution_reads_the_launch_endpoint(monkeypatch):
    calls = []

    async def graphql(url, query, variables, *, access_token=None):
        calls.append((url, access_token))
        return {"data": {"assetNodes": NODES}}

    monkeypatch.setattr("phlo_dagster.wap_selection._graphql", graphql)
    resolved = asyncio.run(
        resolve_wap_selection(
            dagster_url="http://dagster:3000/graphql",
            selection="group:orders",
            job_name=JOB,
            location="code",
            access_token="token",
        )
    )
    assert resolved.keys == ("dlt_orders", "stg/orders")
    assert calls == [("http://dagster:3000/graphql", "token")]


def test_what_is_turned_off_is_left_out_and_refused_by_name():
    off = {"phlo/turned_off": "true"}
    nodes = [
        node("orders", group="shop"),
        node("sales", deps=["orders"], group="shop", tags=off),
        node("report", deps=["sales"], group="shop"),
    ]
    for selection in ("orders+", "group:shop", "+report"):
        resolved = resolve_selection_from_nodes(nodes, selection, job_name=JOB, location="code")
        assert (resolved.keys, resolved.left_out) == (("orders", "report"), ("sales",))
    with pytest.raises(WapSelectionError, match="phlo assets on sales"):
        resolve_selection_from_nodes(nodes, "orders,sales", job_name=JOB, location="code")
