"""What phlo reads from an orchestrator about an asset, and every answer that it does not trust."""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest
from fastapi import HTTPException

from phlo_api.api import v1_assets as assets
from phlo_api.errors import BackendUnavailableError, BadGatewayError, NotFoundError

if TYPE_CHECKING:
    from collections.abc import Callable

    from phlo_api.api.v1_assets import AssetView


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


HERE = {"name": "repo", "location": {"name": "shop"}}
MODEL = {
    "transform_model": "orders",
    "transform_engine": "dbt",
    "transform_path": "models/orders.sql",
}


def _text(label: str, value: str) -> dict[str, Any]:
    return {"label": label, "text": value}


def _json(label: str, value: Any) -> dict[str, Any]:
    return {"label": label, "jsonString": json.dumps(value)}


def _event(run_id: str = "r1", **changes: Any) -> dict[str, Any]:
    now = datetime.now(UTC)
    run = {
        "__typename": "Run",
        "runId": run_id,
        "status": "SUCCESS",
        "repositoryOrigin": {"repositoryLocationName": "shop", "repositoryName": "repo"},
        "tags": [{"key": "phlo/ref", "value": "main"}],
    }
    return {
        "runId": run_id,
        "timestamp": str(int(now.timestamp() * 1000)),
        "partition": None,
        "metadataEntries": [],
        "runOrError": run,
        **changes,
    }


def _node(**changes: Any) -> dict[str, Any]:
    return {
        "assetKey": {"path": ["silver", "orders"]},
        "isMaterializable": True,
        "isPartitioned": False,
        "dependencyKeys": [{"path": ["bronze", "orders"]}],
        "jobNames": ["nightly"],
        "repository": copy.deepcopy(HERE),
        "metadataEntries": [],
        "assetMaterializations": [],
        "tags": [],
        "kinds": ["sql", "dbt"],
        **changes,
    }


def test_an_asset_is_read_whole() -> None:
    declared = [
        *[_text(label, value) for label, value in MODEL.items()],
        _json("transform_tags", ["daily"]),
        _text("owner", "ana"),
        _text("phlo/layer", "gold"),
        _text("phlo/relation", "silver.orders"),
        _text("target_table", "silver.orders"),
        _json("sla", {"freshness_hours": 1.5}),
        _json("phlo/reports", ["Sales"]),
    ]
    wrote = [
        _text("transform_status", "success"),
        _text("transform_run_id", "t-1"),
        _json("transform_counts", {"rows": 3}),
        {"label": "transform_duration_ms", "intValue": 12},
    ]
    view = assets._asset_view(
        _node(
            metadataEntries=declared,
            assetMaterializations=[_event(metadataEntries=wrote)],
            tags=[{"key": "asset_type", "value": "ingestion"}],
        ),
        "main",
    )
    assert (view.id, view.key, view.owner) == ("silver/orders", ["silver", "orders"], "ana")
    assert (view.layer, view.freshness_sla_seconds) == ("gold", 5400)
    assert (view.relation, view.reports, view.compute_kind) == (
        "silver.orders",
        ["Sales"],
        "dbt · sql",
    )
    assert view.last_run_id == "r1" and view.is_ingestion and not view.is_source
    assert view.dependencies == [["bronze", "orders"]] and view.load_modes == ["latest"]
    assert view.transform is not None and view.transform.last_run is not None
    assert (view.transform.engine, view.transform.tags) == ("dbt", ["daily"])
    assert (view.transform.last_run.counts, view.transform.last_run.duration_ms) == (
        {"rows": 3},
        12,
    )


def test_a_source_and_a_partitioned_asset() -> None:
    source = assets._asset_view(_node(isMaterializable=False), "main")
    assert source.is_source and source.load_modes == []
    days = assets._asset_view(_node(isPartitioned=True), "main")
    # One day of a table says nothing about when the whole table was written.
    assert days.load_modes == ["latest", "backfill"] and days.last_materialization_at is None


@pytest.mark.parametrize(
    ("changes", "layer"),
    [
        ({"assetKey": {"path": ["gold", "x"]}}, "gold"),
        ({"assetKey": {"path": ["x"]}, "groupName": "bronze"}, "bronze"),
        ({"assetKey": {"path": ["gold", "x"]}, "groupName": "bronze"}, None),
        ({"assetKey": {"path": ["x"]}}, None),
        (
            {
                "assetKey": {"path": ["x"]},
                "metadataEntries": [_text("asset_type", "ingestion")],
            },
            "bronze",
        ),
    ],
)
def test_the_layer_comes_from_what_is_declared(changes: dict[str, Any], layer: str | None) -> None:
    assert assets._declared_asset_policy(_node(**changes))[0] == layer


def test_the_freshness_comes_from_the_policy_without_an_sla() -> None:
    policy = {"__typename": "TimeWindowFreshnessPolicy", "failWindowSeconds": 60}
    assert assets._declared_asset_policy(_node(internalFreshnessPolicy=policy))[1] == 60
    other = {**policy, "__typename": "CronFreshnessPolicy"}
    assert assets._declared_asset_policy(_node(internalFreshnessPolicy=other))[1] is None
    declared = _node(
        internalFreshnessPolicy=policy, metadataEntries=[_json("sla", {"freshness_hours": 1})]
    )
    assert assets._declared_asset_policy(declared)[1] == 3600


@pytest.mark.parametrize(
    "changes",
    [
        {"isMaterializable": None},
        {"isMaterializable": "yes"},
        {"dependencyKeys": None},
        {"dependencyKeys": [{"path": []}]},
        {"dependencyKeys": ["orders"]},
        {"assetKey": None},
        {"assetKey": {"path": [1]}},
        {"repository": None},
        {"repository": {"name": "repo", "location": {"name": 1}}},
        {"jobNames": "nightly"},
        {"jobNames": [1]},
        {"assetMaterializations": None},
        {"assetMaterializations": "none"},
        {"assetMaterializations": [_event(timestamp="soon")]},
        {"assetMaterializations": [_event(timestamp=None)]},
        {"kinds": "dbt"},
        {"kinds": [""]},
        {"metadataEntries": [_text("phlo/layer", "platinum")]},
        {"metadataEntries": [_text("phlo/layer", "gold"), _text("phlo/layer", "gold")]},
        {"metadataEntries": [_json("sla", {}), _json("sla", {})]},
        {"metadataEntries": [_json("sla", {"freshness_hours": 0})]},
        {"metadataEntries": [_json("sla", {"freshness_hours": "1"})]},
        {"metadataEntries": [_json("sla", {"freshness_hours": True})]},
        {"metadataEntries": [{"label": "sla", "jsonString": "{"}]},
        {
            "internalFreshnessPolicy": {
                "__typename": "TimeWindowFreshnessPolicy",
                "failWindowSeconds": 0,
            }
        },
        {"metadataEntries": [_text("owner", " ")]},
        {"metadataEntries": [_text("owner", "a"), _text("owner", "b")]},
        {"metadataEntries": [_json("phlo/reports", "Sales")]},
        {"metadataEntries": [_json("phlo/reports", [" "])]},
        {"metadataEntries": [_text("phlo/reports", "{")]},
        {"metadataEntries": [_text("transform_model", "m"), _json("transform_tags", "daily")]},
        {"metadataEntries": [_text("transform_model", "m"), _json("transform_tags", [1])]},
        {"metadataEntries": [_text("transform_model", "m"), _text("transform_tags", "daily")]},
        {
            "metadataEntries": [
                _text("transform_model", "m"),
                {"label": "transform_tags", "jsonString": "["},
            ]
        },
    ],
)
def test_an_asset_that_is_not_well_formed_is_refused(changes: dict[str, Any]) -> None:
    assets._asset_view(_node(), "main")
    with pytest.raises(BadGatewayError):
        assets._asset_view(_node(**changes), "main")


@pytest.mark.parametrize(
    "wrote",
    [
        [_json("transform_counts", [1])],
        [_json("transform_counts", {"rows": -1})],
        [_json("transform_counts", {"rows": True})],
        [_json("transform_counts", {"rows": 1}), _json("transform_counts", {"rows": 1})],
        [_text("transform_status", "ok"), {"label": "transform_duration_ms", "intValue": "3"}],
        [_text("transform_status", "ok"), *[{"label": "transform_duration_ms"}] * 2],
    ],
)
def test_facts_of_a_model_that_are_not_well_formed_are_refused(wrote: list[Any]) -> None:
    node = _node(
        metadataEntries=[_text("transform_model", "m")],
        assetMaterializations=[_event(metadataEntries=wrote)],
    )
    with pytest.raises(BadGatewayError):
        assets._asset_view(node, "main")


@pytest.mark.parametrize(
    "entry",
    [
        {"label": "transform_duration_ms"},
        {"label": "transform_duration_ms", "__typename": "NullMetadataEntry", "intValue": 3},
    ],
)
def test_a_duration_that_was_not_measured_is_none(entry: dict[str, Any]) -> None:
    assert assets._declared_int([entry], "transform_duration_ms") is None
    null = {"label": "a", "__typename": "NullMetadataEntry", "text": "x"}
    assert assets._declared_text([null], "a") is None and assets._declared_json([null], "a") is None


@pytest.mark.parametrize(
    "entries",
    [
        [_text("phlo/relation", "orders")],
        [_text("phlo/relation", "a.b.c")],
        [_text("phlo/relation", "a.b; drop")],
        [{"label": "phlo/relation"}],
        [_text("phlo/relation", "a.b"), _text("target_table", "a.c")],
        [_text("phlo/relation", "a.b"), _text("phlo/relation", "a.b")],
        [_text("phlo/relation", "a.b"), *[_text("target_table", "a.b")] * 2],
    ],
)
def test_a_table_that_is_not_named_once_is_not_guessed(entries: list[Any]) -> None:
    with pytest.raises(BackendUnavailableError, match="no valid declared physical relation"):
        assets._declared_relation(entries)
    with pytest.raises(BadGatewayError):
        assets._declared_relation(None)
    assert assets._declared_relation([_text("owner", "ana"), "odd"]) is None


# --- which writes and runs count ---------------------------------------------------------------


def _changed(change: Callable[[dict[str, Any]], Any]) -> dict[str, Any]:
    event = _event("newest")
    change(event)
    return event


@pytest.mark.parametrize(
    "event",
    [
        None,
        {},
        _event("newest", runOrError=None),
        _event("newest", partition="2026-01-01"),
        _event(""),
        _changed(lambda event: event.pop("partition")),
        _changed(lambda event: event["runOrError"].update(__typename="RunNotFoundError")),
        _changed(lambda event: event["runOrError"].update(status="FAILURE")),
        _changed(lambda event: event["runOrError"].update(runId="other")),
        _changed(lambda event: event["runOrError"].update(repositoryOrigin=None)),
        _changed(
            lambda event: event["runOrError"]["repositoryOrigin"].update(
                repositoryLocationName="other"
            )
        ),
    ],
)
def test_only_a_successful_write_of_the_whole_table_here_counts(event: Any) -> None:
    older = _event("older")
    found = assets._scoped_materialization(_node(assetMaterializations=[event, older]), "main")
    assert found is older


def _run(**changes: Any) -> dict[str, Any]:
    return {
        "__typename": "Run",
        "runId": "r1",
        "status": "SUCCESS",
        "pipelineName": "nightly",
        "repositoryOrigin": {"repositoryLocationName": "shop", "repositoryName": "repo"},
        "assetSelection": [{"path": ["silver", "orders"]}],
        "tags": [{"key": "phlo/ref", "value": "main"}],
        "creationTime": 10.0,
        "startTime": 20.0,
        "endTime": 50.0,
        **changes,
    }


@pytest.fixture
def asset(monkeypatch: pytest.MonkeyPatch) -> AssetView:
    monkeypatch.setattr(assets, "_run_on_ref", lambda row, ref, **_k: row["tags"] == _run()["tags"])
    return assets._asset_view(_node(), "main")


def test_a_run_of_the_asset_is_read(asset: AssetView) -> None:
    run = assets._asset_run_view(_run(), asset, "shop", "main")
    assert run is not None
    assert (run.run_id, run.job_id, run.duration_seconds) == ("r1", "nightly", 30)
    assert run.selected_assets == [["silver", "orders"]]
    going = assets._asset_run_view(_run(status="STARTED", endTime=None), asset, "shop", "main")
    assert going is not None and going.ended_at is None and going.duration_seconds is None
    whole_job = assets._asset_run_view(_run(assetSelection=None), asset, "shop", "main")
    assert whole_job is not None and whole_job.selected_assets == []
    at_once = assets._asset_run_view(_run(endTime=20.0), asset, "shop", "main")
    assert at_once is not None and at_once.duration_seconds == 0


@pytest.mark.parametrize(
    "changes",
    [
        {"repositoryOrigin": {"repositoryLocationName": "x", "repositoryName": "repo"}},
        {"repositoryOrigin": {"repositoryLocationName": "shop", "repositoryName": "x"}},
        {"tags": []},
        {"assetSelection": [{"path": ["other"]}]},
        {"assetSelection": None, "pipelineName": "other"},
    ],
)
def test_a_run_of_something_else_is_left_out(asset: AssetView, changes: dict[str, Any]) -> None:
    assert assets._asset_run_view(_run(**changes), asset, "shop", "main") is None


@pytest.mark.parametrize(
    "changes",
    [
        {"__typename": "RunNotFoundError"},
        {"repositoryOrigin": None},
        {"assetSelection": "all"},
        {"status": "DONE"},
        {"runId": ""},
        {"runId": 1},
        {"pipelineName": ""},
        {"pipelineName": None},
        {"creationTime": "soon"},
        {"endTime": 19.0},
    ],
)
def test_a_run_that_is_not_well_formed_is_refused(
    asset: AssetView, changes: dict[str, Any]
) -> None:
    with pytest.raises(ValueError):
        assets._asset_run_view(_run(**changes), asset, "shop", "main")


# --- an asset's definition, before phlo runs it ------------------------------------------------


class Dagster:
    """Answers questions one after the other, and keeps what was asked."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.answers: list[Any] = []
        self.asked: list[dict[str, Any]] = []
        monkeypatch.setattr(assets, "active_read_model", lambda: None)
        monkeypatch.setattr(assets, "_graphql", self._answer)

    async def _answer(self, _query: str, variables: dict[str, Any] | None = None) -> Any:
        self.asked.append(variables or {})
        return {"data": self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]}


@pytest.fixture
def dagster(monkeypatch: pytest.MonkeyPatch) -> Dagster:
    return Dagster(monkeypatch)


def _repository(
    keys: Any = None, more: bool = False, cursor: str = "c", **changes: Any
) -> dict[str, Any]:
    node = _node(
        hasMaterializePermission=True,
        partitionKeyConnection={"results": keys or [], "cursor": cursor, "hasMore": more},
        **changes,
    )
    return {"repositoryOrError": {"__typename": "Repository", **HERE, "assetNodes": [node]}}


@pytest.mark.anyio
async def test_every_partition_is_read_page_by_page(dagster: Dagster) -> None:
    dagster.answers = [
        _repository(["d3", "d2"], more=True, cursor="c1"),
        _repository(["d1"], more=False, cursor="c2"),
    ]
    node = await assets._scoped_operation_node(
        "silver/orders", "shop", "repo", every_partition=True
    )
    assert node["partitionKeyConnection"]["results"] == ["d3", "d2", "d1"]
    assert [asked["cursor"] for asked in dagster.asked] == [None, "c1"]
    assert dagster.asked[0]["selector"] == {
        "repositoryLocationName": "shop",
        "repositoryName": "repo",
    }


@pytest.mark.parametrize("page", [None, {"results": None}, {"results": ["d1"], "cursor": "c1"}])
@pytest.mark.anyio
async def test_a_page_that_does_not_go_on_is_refused(dagster: Dagster, page: Any) -> None:
    second = _repository()
    second["repositoryOrError"]["assetNodes"][0]["partitionKeyConnection"] = page
    dagster.answers = [_repository(["d2"], more=True, cursor="c1"), second]
    with pytest.raises(BadGatewayError, match="no partition keys"):
        await assets._scoped_operation_node("silver/orders", "shop", "repo", every_partition=True)


@pytest.mark.anyio
async def test_the_latest_partition(dagster: Dagster) -> None:
    dagster.answers = [_repository(["d3"], more=True)]
    assert await assets._latest_asset_partition("silver/orders", "shop", "repo") == "d3"
    assert dagster.asked[0]["limit"] == 1


@pytest.mark.parametrize(
    ("connection", "refused"),
    [
        (None, BackendUnavailableError),
        ({"results": [], "cursor": "", "hasMore": False}, BackendUnavailableError),
        ([], BadGatewayError),
        ({"results": None, "cursor": "", "hasMore": False}, BadGatewayError),
        ({"results": [1], "cursor": "", "hasMore": False}, BadGatewayError),
        ({"results": ["d"], "cursor": None, "hasMore": False}, BadGatewayError),
        ({"results": ["d"], "cursor": "", "hasMore": None}, BadGatewayError),
        ({"results": ["d", "e"], "cursor": "", "hasMore": False}, BadGatewayError),
        ({"results": [" "], "cursor": "", "hasMore": False}, BadGatewayError),
    ],
)
@pytest.mark.anyio
async def test_a_latest_partition_that_is_not_one_is_refused(
    dagster: Dagster, connection: Any, refused: type[Exception]
) -> None:
    answer = _repository()
    answer["repositoryOrError"]["assetNodes"][0]["partitionKeyConnection"] = connection
    dagster.answers = [answer]
    with pytest.raises(refused):
        await assets._latest_asset_partition("silver/orders", "shop", "repo")


@pytest.mark.parametrize(
    ("change", "refused"),
    [
        (lambda repo: repo.update(__typename="PythonError"), NotFoundError),
        (lambda repo: repo.update(name="other"), NotFoundError),
        (lambda repo: repo.update(location={"name": "other"}), NotFoundError),
        (lambda repo: repo.update(assetNodes=None), BadGatewayError),
        (lambda repo: repo.update(assetNodes=[]), NotFoundError),
        (lambda repo: repo.update(assetNodes=repo["assetNodes"] * 2), NotFoundError),
        (lambda repo: repo["assetNodes"][0]["repository"].update(name="other"), NotFoundError),
        (
            lambda repo: repo["assetNodes"][0]["repository"].update(location={"name": "other"}),
            NotFoundError,
        ),
    ],
)
@pytest.mark.anyio
async def test_an_asset_of_another_place_is_not_run(
    dagster: Dagster, change: Callable[[dict[str, Any]], Any], refused: type[Exception]
) -> None:
    answer = _repository()
    change(answer["repositoryOrError"])
    dagster.answers = [answer]
    with pytest.raises(refused):
        await assets._scoped_operation_node("silver/orders", "shop", "repo")


@pytest.mark.anyio
async def test_a_job_with_partitions_is_recognised(dagster: Dagster) -> None:
    right = {
        "__typename": "PartitionSet",
        "pipelineName": "nightly",
        "repositoryOrigin": {"repositoryLocationName": "shop", "repositoryName": "repo"},
    }
    dagster.answers = [{"partitionSetOrError": right}]
    assert await assets._backfill_partition_set("nightly", "shop", "repo") == (
        "nightly_partition_set"
    )
    for change in (
        {"__typename": "PartitionSetNotFoundError"},
        {"pipelineName": "other"},
        {"repositoryOrigin": None},
        {"repositoryOrigin": {"repositoryLocationName": "x", "repositoryName": "repo"}},
        {"repositoryOrigin": {"repositoryLocationName": "shop", "repositoryName": "x"}},
    ):
        dagster.answers = [{"partitionSetOrError": {**right, **change}}]
        with pytest.raises(NotFoundError):
            await assets._backfill_partition_set("nightly", "shop", "repo")


@pytest.mark.anyio
async def test_the_configuration_of_each_partition_is_read(dagster: Dagster) -> None:
    def config(text: Any, kind: str = "PartitionRunConfig") -> dict[str, Any]:
        found = {"runConfigOrError": {"__typename": kind, "yaml": text}}
        return {"pipelineOrError": {"__typename": "Pipeline", "partition": found}}

    dagster.answers = [config("ops: {a: 1}"), config("")]
    runs = await assets._materialization_runs({"x": "y"}, ["silver/orders"], ["d1", "d2", None])
    assert runs == [
        {"partition_key": "d1", "run_config": {"ops": {"a": 1}}},
        {"partition_key": "d2", "run_config": {}},
        {"partition_key": None, "run_config": {}},
    ]
    assert dagster.asked[0]["assets"] == [{"path": ["silver", "orders"]}]
    for answer, refused in (
        (config("{"), BadGatewayError),
        (config("[1]"), BadGatewayError),
        (config(None), BackendUnavailableError),
        (config("", "PythonError"), BackendUnavailableError),
        (
            {"pipelineOrError": {"__typename": "Pipeline", "partition": None}},
            BackendUnavailableError,
        ),
    ):
        dagster.answers = [answer]
        with pytest.raises(refused):
            await assets._materialization_runs({}, ["a"], ["d1"])


# --- which partitions a load covers ------------------------------------------------------------

DAYS = {"type": "TIME_WINDOW", "fmt": "%Y-%m-%d"}
KEYS = ["2026-01-03", "2026-01-02", "2026-01-01"]


def _partitioned(**changes: Any) -> dict[str, Any]:
    known = {
        "isPartitioned": True,
        "partitionDefinition": DAYS,
        "partitionKeyConnection": {"results": KEYS},
    }
    return {**known, **changes}


def _load(mode: str, start: str | None = None, end: str | None = None) -> Any:
    return SimpleNamespace(mode=mode, from_time=start, to_time=end)


def _day(number: int) -> str:
    return f"2026-01-{number:02}T00:00:00+00:00"


def _covers(root: dict[str, Any], load: Any, *others: dict[str, Any]) -> list[str | None]:
    return assets._materialization_partition_keys(root, [root, *others], load)


def test_a_load_covers_the_newest_partition_or_the_range() -> None:
    root = _partitioned()
    assert _covers(root, _load("latest")) == ["2026-01-03"]
    assert _covers(root, _load("backfill", _day(1), _day(3))) == ["2026-01-01", "2026-01-02"]
    # The end of the last day is not a key, but it is where that day ends.
    assert _covers(root, _load("backfill", _day(3), _day(4))) == ["2026-01-03"]
    assert _covers({"isPartitioned": False}, _load("latest")) == [None]
    full = {"tags": [{"key": assets.FULL_REFRESH_TAG, "value": assets.SUPPORTED}]}
    assert _covers(full, _load("full")) == [None]


def test_an_hourly_range_uses_the_hours_there_are() -> None:
    keys = ["2026-01-01-02:00", "2026-01-01-01:00", "2026-01-01-00:00"]
    root = _partitioned(
        partitionDefinition={"type": "TIME_WINDOW", "fmt": "%Y-%m-%d-%H:%M"},
        partitionKeyConnection={"results": keys},
    )
    hour = "2026-01-01T{:02}:00:00+00:00".format
    assert _covers(root, _load("backfill", hour(1), hour(3))) == [keys[1], keys[0]]
    root["partitionKeyConnection"] = {"results": keys[:1]}
    with pytest.raises(HTTPException):  # One hour alone does not say how long an hour is.
        _covers(root, _load("backfill", hour(2), hour(3)))


@pytest.mark.parametrize(
    ("root", "load", "says"),
    [
        (_partitioned(), _load("full"), "whole-table replacement"),
        (_partitioned(partitionKeyConnection={"results": []}), _load("latest"), "No available"),
        (_partitioned(partitionKeyConnection={"results": [""]}), _load("latest"), "No available"),
        (_partitioned(partitionDefinition=None), _load("backfill"), "time-window partition"),
        (_partitioned(partitionDefinition={"type": "STATIC"}), _load("backfill"), "time-window"),
        ({"isPartitioned": False}, _load("backfill"), "requires a partitioned asset"),
        (_partitioned(), _load("latest", _day(1)), "only valid in backfill mode"),
        (_partitioned(), _load("latest", None, _day(1)), "only valid in backfill mode"),
        (_partitioned(), _load("backfill"), "Choose a start and an end"),
        (_partitioned(), _load("backfill", _day(2), _day(2)), "Choose a start and an end"),
        (_partitioned(), _load("backfill", "2026-01-01", "2026-01-02"), "Choose a start"),
        (_partitioned(), _load("backfill", _day(1), _day(9)), "from 2026-01-01 up to"),
        (_partitioned(), _load("backfill", _day(9), _day(10)), "including 2026-01-03"),
        (
            _partitioned(),
            _load("backfill", "2026-01-01T12:00:00+00:00", _day(3)),
            "Start where one of them starts",
        ),
    ],
)
def test_a_load_that_fits_no_partition_says_why(root: Any, load: Any, says: str) -> None:
    with pytest.raises(HTTPException, match="422") as refused:
        _covers(root, load)
    assert says in str(refused.value.detail)


def test_loads_together_have_no_other_partitions_and_a_limit() -> None:
    root = _partitioned()
    assert _covers(root, _load("latest"), {"partitionDefinition": None}) == _covers(
        root, _load("latest")
    )
    with pytest.raises(HTTPException) as refused:
        _covers(root, _load("latest"), {"partitionDefinition": {"type": "STATIC"}})
    assert "in other parts" in str(refused.value.detail)
    with pytest.raises(BadGatewayError):
        _covers(_partitioned(partitionKeyConnection=None), _load("latest"))

    first = datetime(2024, 1, 1, tzinfo=UTC)
    days = [(first + timedelta(days=number)).strftime("%Y-%m-%d") for number in range(501)]
    many = _partitioned(partitionKeyConnection={"results": days[::-1]})

    def until(number: int) -> Any:
        return _load("backfill", first.isoformat(), (first + timedelta(days=number)).isoformat())

    assert len(_covers(many, until(500))) == 500
    with pytest.raises(HTTPException) as refused:
        _covers(many, until(501))
    assert "That is 501 parts. phlo loads at most 500 at once." in str(refused.value.detail)


def test_the_job_nobody_named() -> None:
    assert assets._automatic_job(["nightly", "__ASSET_JOB"], best_first=False) == "__ASSET_JOB"
    assert assets._automatic_job(["nightly", "other"], best_first=True) == "nightly"
    for jobs, best_first in (([], True), (["nightly"], False), (["__ASSET_JOB_1"] * 2, False)):
        with pytest.raises(HTTPException):
            assets._automatic_job(jobs, best_first=best_first)


def test_an_answer_to_an_action() -> None:
    assert assets._action_result({"a": 1}) == {"a": 1}
    assert assets._action_result(SimpleNamespace(model_dump=lambda mode: {"mode": mode})) == {
        "mode": "json"
    }
    with pytest.raises(BadGatewayError):
        assets._action_result("done")


def test_a_place_in_the_runs_belongs_to_one_asset() -> None:
    cursor = assets._asset_run_cursor("prod", "a", "c9")
    assert assets._decode_asset_run_cursor(cursor, "prod", "a") == "c9"
    assert assets._decode_asset_run_cursor(None, "prod", "a") is None
    empty = assets._asset_run_cursor("prod", "a", "")
    for bad, env, name in (
        (cursor, "staging", "a"),
        (cursor, "prod", "b"),
        (empty, "prod", "a"),
        ("%%", "prod", "a"),
        ("e30", "prod", "a"),
        ("a" * 4097, "prod", "a"),
    ):
        with pytest.raises(HTTPException, match="400"):
            assets._decode_asset_run_cursor(bad, env, name)
