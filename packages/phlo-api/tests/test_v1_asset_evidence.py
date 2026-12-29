"""What an orchestrator says about a table is believed only when it is whole and about this table."""

from __future__ import annotations

import base64
import hashlib
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException

from phlo_api.api import v1_assets as assets
from phlo_api.errors import BackendUnavailableError, BadGatewayError

LOCATION, REPOSITORY, REF = "shop", "__repository__", "main"
KEY = {"path": ["raw", "orders"]}


def _run(**changes: Any) -> dict[str, Any]:
    return {
        "__typename": "Run",
        "runId": "r1",
        "status": "SUCCESS",
        "pipelineName": "daily",
        "repositoryOrigin": {
            "repositoryLocationName": LOCATION,
            "repositoryName": REPOSITORY,
        },
        "tags": [{"key": "phlo/ref", "value": REF}],
        "assetSelection": [KEY],
        "creationTime": 100,
        "startTime": 110,
        "endTime": 130,
        **changes,
    }


def _write(run: dict[str, Any] | None = None, **changes: Any) -> dict[str, Any]:
    return {
        "runId": "r1",
        "timestamp": "1000",
        "partition": None,
        "runOrError": run or _run(),
        "metadataEntries": [],
        **changes,
    }


def _node(**changes: Any) -> dict[str, Any]:
    return {
        "assetKey": KEY,
        "repository": {"name": REPOSITORY, "location": {"name": LOCATION}},
        "isPartitioned": False,
        "assetMaterializations": [],
        "metadataEntries": [],
        **changes,
    }


def _text(label: str, text: Any) -> dict[str, Any]:
    return {"__typename": "TextMetadataEntry", "label": label, "text": text}


def _json(label: str, value: Any) -> dict[str, Any]:
    return {"__typename": "JsonMetadataEntry", "label": label, "jsonString": json.dumps(value)}


NOTHING = {"__typename": "NullMetadataEntry", "label": "x"}


# -- cursors ---------------------------------------------------------------------------------


def _packed(value: Any) -> str:
    return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")


def test_a_cursor_leads_on_only_in_the_list_that_made_it() -> None:
    made = assets._cursor("dev", "assets", 25)
    assert assets._offset(made, "dev", "assets") == 25
    assert assets._offset(None, "dev", "assets") == 0
    for env, kind in (("prod", "assets"), ("dev", "layers")):
        with pytest.raises(HTTPException, match="400"):
            assets._offset(made, env, kind)
    for offset in (-1, True, "1", None):
        with pytest.raises(HTTPException, match="400"):
            assets._offset(
                _packed({"env": "dev", "kind": "assets", "offset": offset}), "dev", "assets"
            )


def test_a_cursor_of_runs_is_about_one_asset() -> None:
    made = assets._asset_run_cursor("dev", "raw/orders", "next")
    assert assets._decode_asset_run_cursor(made, "dev", "raw/orders") == "next"
    assert assets._decode_asset_run_cursor(None, "dev", "raw/orders") is None
    whole = {"env": "dev", "asset_id": "raw/orders", "dagster_cursor": "next"}
    for change in (
        {"env": "prod"},
        {"asset_id": "raw/other"},
        {"dagster_cursor": ""},
        {"dagster_cursor": 1},
        {"dagster_cursor": "x" * 4096},
    ):
        with pytest.raises(HTTPException, match="400"):
            assets._decode_asset_run_cursor(_packed(whole | change), "dev", "raw/orders")


# -- runs of an asset ------------------------------------------------------------------------

ASSET: Any = SimpleNamespace(key=["raw", "orders"], repository_name=REPOSITORY, job_names=["daily"])


def test_a_run_of_an_asset_with_its_times() -> None:
    run = assets._asset_run_view(_run(), ASSET, LOCATION, REF)
    assert run is not None
    assert (run.run_id, run.job_id, run.status) == ("r1", "daily", "SUCCESS")
    assert (run.duration_seconds, run.selected_assets) == (20, [["raw", "orders"]])
    going = assets._asset_run_view(_run(status="STARTED", endTime=None), ASSET, LOCATION, REF)
    assert going is not None and (going.ended_at, going.duration_seconds) == (None, None)
    whole_job = assets._asset_run_view(_run(assetSelection=None), ASSET, LOCATION, REF)
    assert whole_job is not None and whole_job.selected_assets == []


@pytest.mark.parametrize(
    "changes",
    [
        {"repositoryOrigin": {"repositoryLocationName": "other", "repositoryName": REPOSITORY}},
        {"repositoryOrigin": {"repositoryLocationName": LOCATION, "repositoryName": "other"}},
        {"tags": [{"key": "phlo/ref", "value": "feature"}]},
        {"assetSelection": None, "pipelineName": "weekly"},
        {"assetSelection": [{"path": ["raw", "customers"]}]},
    ],
)
def test_a_run_of_something_else_is_left_out(changes) -> None:
    assert assets._asset_run_view(_run(**changes), ASSET, LOCATION, REF) is None


@pytest.mark.parametrize(
    "changes",
    [
        {"__typename": "RunNotFoundError"},
        {"repositoryOrigin": None},
        {"repositoryOrigin": {"repositoryLocationName": LOCATION}},
        {"assetSelection": "raw"},
        {"status": "DONE"},
        {"runId": ""},
        {"runId": 3},
        {"startTime": 200},
    ],
)
def test_a_run_that_makes_no_sense_is_refused(changes) -> None:
    with pytest.raises(ValueError):
        assets._asset_run_view(_run(**changes), ASSET, LOCATION, REF)


# -- what a definition declares --------------------------------------------------------------


@pytest.mark.parametrize("key", [None, {}, {"path": []}, {"path": "raw"}, {"path": ["raw", 1]}])
def test_an_asset_key_is_a_list_of_names(key) -> None:
    assert assets._key_path(KEY) == ["raw", "orders"]
    with pytest.raises(BadGatewayError):
        assets._key_path(key)


@pytest.mark.parametrize("repository", [None, {}, {"location": {}}, {"location": {"name": 1}}])
def test_an_asset_says_where_it_is_from(repository) -> None:
    assert assets._repository_location(_node()) == LOCATION
    with pytest.raises(BadGatewayError):
        assets._repository_location(_node(repository=repository))


def test_the_table_that_an_asset_declares() -> None:
    both = [_text("phlo/relation", "raw.orders"), _text("target_table", "raw.orders")]
    assert assets._declared_relation(both) == "raw.orders"
    assert assets._declared_relation(both[:1]) == "raw.orders"
    assert assets._declared_relation([_text("other", "raw.orders"), None]) is None
    with pytest.raises(BadGatewayError):
        assets._declared_relation(None)
    for entries in (
        [_text("phlo/relation", "raw.orders"), _text("target_table", "raw.other")],
        [both[0], both[0]],
        [_text("phlo/relation", None)],
        [_text("phlo/relation", "orders")],
        [_text("phlo/relation", "raw.orders; drop table x")],
    ):
        with pytest.raises(BackendUnavailableError):
            assets._declared_relation(entries)


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({}, (None, None)),
        ({"metadataEntries": [_text("phlo/layer", "gold")], "groupName": "silver"}, ("gold", None)),
        ({"groupName": "silver"}, ("silver", None)),
        ({"assetKey": {"path": ["bronze", "x"]}}, ("bronze", None)),
        ({"assetKey": {"path": ["bronze", "x"]}, "groupName": "gold"}, (None, None)),
        ({"metadataEntries": [_text("asset_type", "ingestion")]}, ("bronze", None)),
        ({"metadataEntries": [_json("sla", {"freshness_hours": 1.5})]}, (None, 5400)),
        ({"metadataEntries": [_json("sla", {"other": 1})]}, (None, None)),
        (
            {
                "internalFreshnessPolicy": {
                    "__typename": "TimeWindowFreshnessPolicy",
                    "failWindowSeconds": 60,
                }
            },
            (None, 60),
        ),
        ({"internalFreshnessPolicy": {"__typename": "CronFreshnessPolicy"}}, (None, None)),
    ],
)
def test_the_layer_and_the_limit_on_age_of_an_asset(changes, expected) -> None:
    assert assets._declared_asset_policy(_node(**changes)) == expected


@pytest.mark.parametrize(
    "changes",
    [
        {"metadataEntries": [_text("phlo/layer", "gold"), _text("phlo/layer", "gold")]},
        {"metadataEntries": [_text("phlo/layer", "iron")]},
        {"metadataEntries": [_json("sla", {}), _json("sla", {})]},
        {"metadataEntries": [_json("sla", {"freshness_hours": 0})]},
        {"metadataEntries": [_json("sla", {"freshness_hours": True})]},
        {"metadataEntries": [_json("sla", {"freshness_hours": float("inf")})]},
        {"metadataEntries": [{"label": "sla", "jsonString": "{"}]},
        {
            "internalFreshnessPolicy": {
                "__typename": "TimeWindowFreshnessPolicy",
                "failWindowSeconds": 0,
            }
        },
    ],
)
def test_a_layer_or_limit_that_makes_no_sense_is_refused(changes) -> None:
    with pytest.raises(BadGatewayError):
        assets._declared_asset_policy(_node(**changes))


def test_words_numbers_and_json_that_an_asset_declares() -> None:
    assert assets._declared_text([_text("x", "a")], "x") == "a"
    assert assets._declared_json([_json("x", {"a": 1})], "x") == {"a": 1}
    assert assets._declared_int([{"label": "x", "intValue": 0}], "x") == 0
    assert assets._declared_int([{"label": "x"}], "x") is None
    for read in (assets._declared_text, assets._declared_json, assets._declared_int):
        assert read([], "x") is None
        assert read([NOTHING], "x") is None
        assert read([_text("y", "a")], "x") is None
        with pytest.raises(BadGatewayError, match="invalid x metadata"):
            read([NOTHING, NOTHING], "x")
    assert assets._declared_json([_json("x", None)], "x") is None
    for read, entry in (
        (assets._declared_text, _text("x", " ")),
        (assets._declared_text, _text("x", 1)),
        (assets._declared_json, {"label": "x"}),
        (assets._declared_json, {"label": "x", "jsonString": "{"}),
        (assets._declared_int, {"label": "x", "intValue": "3"}),
        (assets._declared_int, {"label": "x", "intValue": True}),
    ):
        with pytest.raises(BadGatewayError, match="invalid x metadata"):
            read([entry], "x")


def test_how_an_asset_is_computed() -> None:
    assert assets._compute_kind({"kinds": ["sql", "dbt"]}) == "dbt · sql"
    assert assets._compute_kind({"kinds": ["sql"], "computeKind": "python"}) == "python"
    assert assets._compute_kind({}) is None
    for kinds in ("sql", [""], [1]):
        with pytest.raises(BadGatewayError):
            assets._compute_kind({"kinds": kinds})


def test_the_assets_that_write_the_sources_of_a_model() -> None:
    entries = [
        _json("transform_source_assets", ["a", "b"]),
        _json(assets.READS_METADATA, {"raw.x": ["b", "c"], "raw.y": None}),
    ]
    assert assets._source_assets(entries) == ["a", "b", "c"]
    assert assets._source_assets([]) == []
    for entry in (
        _json("transform_source_assets", "a"),
        _json("transform_source_assets", [1]),
        _json(assets.READS_METADATA, ["raw.x"]),
    ):
        with pytest.raises(BadGatewayError):
            assets._source_assets([entry])


# -- writes ----------------------------------------------------------------------------------


def test_the_newest_write_of_the_whole_table_in_this_environment() -> None:
    good = _write(runId="r2", run=_run(runId="r2"))
    skipped = [
        _write(partition="2026-01-01"),
        {key: value for key, value in _write().items() if key != "partition"},
        _write(run=_run(status="FAILURE")),
        _write(run=_run(runId="other")),
        _write(runId=""),
        _write(run=_run(repositoryOrigin={"repositoryLocationName": "other"})),
        _write(run=_run(tags=[{"key": "phlo/ref", "value": "feature"}])),
        "nonsense",
    ]
    for event in skipped:
        assert assets._scoped_materialization(_node(assetMaterializations=[event]), REF) is None
    node = _node(assetMaterializations=[*skipped, good, _write()])
    assert assets._scoped_materialization(node, REF) is good
    assert assets._scoped_materialization(node | {"isPartitioned": True}, REF) is None
    with pytest.raises(BadGatewayError):
        assets._scoped_materialization(_node(assetMaterializations=None), REF)


def test_how_many_rows_each_write_put_in_and_took_out() -> None:
    def rows(**counts: Any) -> list[dict[str, Any]]:
        return [{"label": f"rows_{name}", **value} for name, value in counts.items()]

    entries = rows(inserted={"intValue": 5}, deleted={"intRepr": "7"})
    [count] = assets._asset_write_counts(
        _node(
            assetMaterializations=[
                _write(metadataEntries=entries),
                _write(),
                _write(run=_run(status="FAILURE"), metadataEntries=entries),
            ]
        ),
        REF,
    )
    assert (count.rows_inserted, count.rows_deleted, count.job_id) == (5, 7, "daily")
    assert count.timestamp == datetime(1970, 1, 1, 0, 0, 1, tzinfo=UTC)
    for wrong in ([entries[0], entries[0]], rows(inserted={"intValue": -1})):
        with pytest.raises(BadGatewayError):
            assets._asset_write_counts(
                _node(assetMaterializations=[_write(metadataEntries=wrong)]), REF
            )


def test_a_count_is_never_guessed() -> None:
    assert [assets._nonnegative_integer(value) for value in (None, 0, 5, "7")] == [None, 0, 5, 7]
    for value in (-1, True, 1.0, "", "-1", "٣", "1.5"):
        with pytest.raises(BadGatewayError):
            assets._nonnegative_integer(value)


def test_why_the_size_of_a_table_is_not_known() -> None:
    assert assets._table_stats_reason({"row_count": 0, "size_bytes": 0}) is None
    assert "row count" in str(assets._table_stats_reason({"size_bytes": 1}))
    assert "Table size" in str(assets._table_stats_reason({"row_count": 1}))


@pytest.mark.parametrize("name", ["orders", "raw.orders.x", "raw.or ders", "raw.1a", "raw.a;", ""])
def test_a_table_is_named_by_its_schema_and_name(name) -> None:
    assert assets._table_name("raw.orders") == "raw.orders"
    with pytest.raises(HTTPException, match="400"):
        assets._table_name(name)


def _table(**snapshot: Any) -> Any:
    summary = {
        "total-records": "12",
        "total-files-size": "340",
        "total-position-deletes": "0",
        "total-equality-deletes": "0",
        **snapshot.pop("summary", {}),
    }
    found = SimpleNamespace(
        **{
            "summary": SimpleNamespace(additional_properties=summary),
            "snapshot_id": 9,
            "timestamp_ms": 1000,
            **snapshot,
        }
    )
    column = SimpleNamespace(name="id", field_type="long", doc="The id", required=True)
    return SimpleNamespace(
        current_snapshot=lambda: found if snapshot.get("snapshot_id", 9) != "none" else None,
        schema=lambda: SimpleNamespace(fields=[column]),
        sort_order=lambda: SimpleNamespace(fields=["id"]),
    )


@pytest.mark.parametrize(
    ("snapshot", "rows", "reason"),
    [
        ({}, 12, None),
        ({"summary": {"total-position-deletes": "1"}}, None, None),
        ({"summary": {"total-equality-deletes": "1"}}, None, None),
        ({"timestamp_ms": 10**30}, 12, "invalid_observation"),
        ({"timestamp_ms": None}, 12, "invalid_observation"),
        ({"snapshot_id": None}, 12, "invalid_observation"),
        ({"snapshot_id": "none"}, None, "no_observation"),
    ],
)
def test_what_the_newest_version_of_a_table_proves(monkeypatch, snapshot, rows, reason) -> None:
    monkeypatch.setattr("phlo_api.table_revisions.load_table", lambda *_: _table(**snapshot))
    said = assets._iceberg_asset_metadata("raw.orders", REF)
    assert (said["row_count"], said["freshness_reason"]) == (rows, reason)
    at = datetime(1970, 1, 1, 0, 0, 1, tzinfo=UTC)
    assert said["freshness_observed_at"] == (at if reason is None else None)
    assert said["columns"] == [
        {"name": "id", "type": "long", "description": "The id", "nullable": False}
    ]
    assert said["sort_order"] == ["id"]


# -- parts to load again ---------------------------------------------------------------------

DAYS = ["2026-01-04", "2026-01-03", "2026-01-02", "2026-01-01"]


def _day(number: int, hour: int = 0) -> str:
    return datetime(2026, 1, number, hour, tzinfo=UTC).isoformat()


def test_the_parts_between_two_moments() -> None:
    keys = assets._time_range_keys
    assert keys(DAYS, "%Y-%m-%d", _day(2), _day(4)) == ["2026-01-02", "2026-01-03"]
    assert keys(DAYS, "%Y-%m-%d", _day(4), _day(5)) == ["2026-01-04"]
    hours = ["2026-01-01-02", "2026-01-01-01", "2026-01-01-00"]
    assert keys(hours, "%Y-%m-%d-%H", _day(1, 1), _day(1, 3)) == ["2026-01-01-01", "2026-01-01-02"]


@pytest.mark.parametrize(
    ("start", "end", "said"),
    [
        (None, _day(3), "Choose a start"),
        (_day(2), None, "Choose a start"),
        ("2026-01-02", "2026-01-03", "Choose a start"),
        (_day(2), _day(2), "Choose a start"),
        (_day(3), _day(2), "Choose a start"),
        (_day(2, 1), _day(3), "from 2026-01-01 up to and including 2026-01-04"),
        (_day(2), _day(3, 1), "Start where one"),
        (_day(2), _day(6), "Start where one"),
        (_day(6), _day(7), "Start where one"),
    ],
)
def test_a_range_that_fits_no_parts(start, end, said) -> None:
    with pytest.raises(HTTPException) as refused:
        assets._time_range_keys(DAYS, "%Y-%m-%d", start, end)
    assert refused.value.status_code == 422 and said in refused.value.detail


def test_a_range_never_reaches_into_the_future() -> None:
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    keys = [f"{today:%Y-%m-%d}", f"{today - timedelta(days=1):%Y-%m-%d}"]
    yesterday = (today - timedelta(days=1)).isoformat()
    assert assets._time_range_keys(keys, "%Y-%m-%d", yesterday, today.isoformat()) == keys[1:]
    with pytest.raises(HTTPException, match="422"):
        tomorrow = (today + timedelta(days=1)).isoformat()
        assets._time_range_keys(keys, "%Y-%m-%d", yesterday, tomorrow)


def test_one_part_has_no_length_unless_it_is_a_day() -> None:
    assert assets._time_range_keys(DAYS[-1:], "%Y-%m-%d", _day(1), _day(2)) == DAYS[-1:]
    with pytest.raises(HTTPException, match="422"):
        assets._time_range_keys(["2026-01-01-00"], "%Y-%m-%d-%H", _day(1), _day(1, 1))


def _payload(**changes: Any) -> Any:
    return SimpleNamespace(**{"mode": "latest", "from_time": None, "to_time": None, **changes})


PARTS = {"type": "TIME_WINDOW", "fmt": "%Y-%m-%d"}


def _parted(**changes: Any) -> dict[str, Any]:
    given = {
        "isPartitioned": True,
        "partitionDefinition": PARTS,
        "partitionKeyConnection": {"results": DAYS},
    }
    return _node(**given | changes)


def test_which_parts_a_load_takes() -> None:
    take = assets._materialization_partition_keys
    range_ = {"from_time": _day(2), "to_time": _day(4)}
    assert take(_node(), [_node()], _payload()) == [None]
    assert take(_parted(), [_parted()], _payload()) == ["2026-01-04"]
    assert take(_parted(), [], _payload(mode="backfill", **range_)) == ["2026-01-02", "2026-01-03"]
    # What is built from it can be tables that are always built whole.
    assert take(_parted(), [_parted(), _node()], _payload()) == ["2026-01-04"]


@pytest.mark.parametrize(
    ("root", "nodes", "payload", "said"),
    [
        (_node(), [_node()], {"mode": "full"}, "whole-table replacement"),
        (_parted(partitionKeyConnection={"results": []}), [], {}, "No available partitions"),
        (_parted(partitionKeyConnection={"results": [""]}), [], {}, "No available partitions"),
        (_parted(partitionDefinition={"type": "STATIC"}), [], {"mode": "backfill"}, "time-window"),
        (_node(), [], {"mode": "backfill"}, "requires a partitioned asset"),
        (_parted(), [], {"from_time": _day(1)}, "only valid in backfill mode"),
        (_parted(), [], {"to_time": _day(1)}, "only valid in backfill mode"),
        (_parted(), [_parted(partitionDefinition={"type": "STATIC"})], {}, "in other parts"),
        (_node(), [_parted()], {}, "in other parts"),
    ],
)
def test_a_load_whose_parts_cannot_be_chosen(root, nodes, payload, said) -> None:
    with pytest.raises(HTTPException) as refused:
        assets._materialization_partition_keys(root, nodes, _payload(**payload))
    assert refused.value.status_code == 422 and said in refused.value.detail


def test_a_load_takes_at_most_500_parts_at_once() -> None:
    first = datetime(2020, 1, 1, tzinfo=UTC)

    def take(days: int) -> list[Any]:
        keys = [f"{first + timedelta(days=number):%Y-%m-%d}" for number in reversed(range(days))]
        until = (first + timedelta(days=days)).isoformat()
        payload = _payload(mode="backfill", from_time=first.isoformat(), to_time=until)
        root = _parted(partitionKeyConnection={"results": keys})
        return assets._materialization_partition_keys(root, [], payload)

    assert len(take(500)) == 500
    with pytest.raises(HTTPException) as refused:
        take(501)
    assert "That is 501 parts" in refused.value.detail
    with pytest.raises(BadGatewayError):
        assets._materialization_partition_keys(_parted(partitionKeyConnection=None), [], _payload())


# -- checks ----------------------------------------------------------------------------------


def test_a_moment_in_seconds_or_in_milliseconds() -> None:
    moment = datetime(2026, 1, 2, tzinfo=UTC)
    assert assets._check_timestamp(moment.timestamp()) == moment
    assert assets._check_timestamp(str(moment.timestamp() * 1000)) == moment
    for value in (None, "soon"):
        with pytest.raises(BadGatewayError):
            assets._check_timestamp(value)


@pytest.mark.parametrize(
    ("entry", "expected"),
    [
        (("Text", "text", "a"), "a"),
        (("Int", "intValue", 3), 3),
        (("Float", "floatValue", 3), 3.0),
        (("Bool", "boolValue", False), False),
        (("Json", "jsonString", '{"a": 1}'), {"a": 1}),
        (("Json", "jsonString", "[1]"), {"value": [1]}),
        (("Json", "jsonString", "null"), None),
        (("Table", "table", "a"), None),
    ],
)
def test_the_value_that_a_check_noted(entry, expected) -> None:
    kind, field, value = entry
    said = assets._check_metadata_value({"__typename": f"{kind}MetadataEntry", field: value})
    assert (said, type(said)) == (expected, type(expected))


@pytest.mark.parametrize(
    "entry",
    [
        ("Text", "text", 1),
        ("Int", "intValue", True),
        ("Float", "floatValue", "1"),
        ("Bool", "boolValue", 1),
        ("Json", "jsonString", "{"),
        ("Json", "jsonString", None),
    ],
)
def test_a_noted_value_of_another_kind_is_refused(entry) -> None:
    kind, field, value = entry
    with pytest.raises(BadGatewayError):
        assets._check_metadata_value({"__typename": f"{kind}MetadataEntry", field: value})


def _export(**changes: Any) -> dict[str, Any]:
    payload = {
        "version": assets._CHECK_INVENTORY_VERSION,
        "asset_key": KEY["path"],
        "complete": True,
        "checks": [{"name": name, "description": None} for name in ("a", "b")],
    } | {key: value for key, value in changes.items() if key != "digest"}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    payload["digest"] = changes.get("digest", hashlib.sha256(canonical).hexdigest())
    return _json(assets._CHECK_INVENTORY_METADATA_KEY, payload)


def test_the_checks_that_the_project_lists_itself() -> None:
    node = _node(metadataEntries=[_export()])
    assert [check.name for check in assets._local_check_export(node, KEY["path"]) or []] == [
        "a",
        "b",
    ]
    assert assets._has_local_check_export([node], KEY["path"])
    assert not assets._has_local_check_export([_node()], KEY["path"])
    assert assets._local_check_export({}, KEY["path"]) is None
    with pytest.raises(BackendUnavailableError, match="not uniquely"):
        assets._has_local_check_export([node, node], KEY["path"])


@pytest.mark.parametrize(
    ("entries", "error"),
    [
        (None, BadGatewayError),
        ([_export(), _export()], BadGatewayError),
        ([_export(version=99)], BadGatewayError),
        ([_export(version=True)], BadGatewayError),
        ([_export(asset_key=["raw", "other"])], BadGatewayError),
        ([_export(digest="0" * 64)], BadGatewayError),
        ([_export(complete="yes")], BadGatewayError),
        ([_export(checks=[{"name": "b"}, {"name": "a"}])], BadGatewayError),
        ([_export(checks=[{"name": "a"}, {"name": "a"}])], BadGatewayError),
        ([_export(complete=False)], BackendUnavailableError),
        ([_export(note="x" * assets._CHECK_INVENTORY_MAX_BYTES)], BackendUnavailableError),
    ],
)
def test_a_list_of_checks_that_is_not_whole_is_refused(entries, error) -> None:
    with pytest.raises(error):
        assets._local_check_export(_node(metadataEntries=entries), KEY["path"])


def _checks(*names: str) -> dict[str, Any]:
    return {"__typename": "AssetChecks", "checks": [{"name": name} for name in names]}


def test_the_checks_that_the_orchestrator_lists() -> None:
    def read(node: dict[str, Any], *, legacy: bool = True) -> list[str]:
        found = assets._check_definitions([node], KEY["path"], allow_legacy=legacy)
        return [check.name for check in found]

    assert read(_node(assetChecksOrError=_checks("a", "b"))) == ["a", "b"]
    assert read(_node(metadataEntries=[_export()]), legacy=False) == ["a", "b"]
    with pytest.raises(BackendUnavailableError, match="Repository-local"):
        read(_node(assetChecksOrError=_checks("a")), legacy=False)
    with pytest.raises(BackendUnavailableError, match="unavailable"):
        read(_node(assetChecksOrError={"__typename": "Other"}))
    with pytest.raises(BackendUnavailableError, match="bound"):
        read(_node(assetChecksOrError=_checks(*(["a"] * (assets._CHECK_DEFINITION_LIMIT + 1)))))
    for checks in (None, [{"nothing": 1}]):
        with pytest.raises(BadGatewayError):
            read(_node(assetChecksOrError={"__typename": "AssetChecks", "checks": checks}))
    with pytest.raises(BackendUnavailableError, match="not uniquely"):
        assets._check_definitions([], KEY["path"], allow_legacy=True)


def _repository(*nodes: Any, **changes: Any) -> dict[str, Any]:
    return {"name": REPOSITORY, "location": {"name": LOCATION}, "assetNodes": list(nodes)} | changes


def test_the_definitions_of_one_repository() -> None:
    def read(*repositories: Any) -> list[dict[str, Any]]:
        return assets._check_nodes_for_location(list(repositories), LOCATION, REPOSITORY)

    assert read(_repository(_node())) == [_node()]
    with pytest.raises(BackendUnavailableError, match="not uniquely"):
        read(_repository(_node(), _node()))
    for wrong in (
        "nonsense",
        _repository(location=None),
        _repository(location={"name": None}),
        _repository(assetNodes=None),
        _repository(name="other"),
        _repository(location={"name": "other"}),
        _repository("nonsense"),
        _repository(_node(repository={"name": "other", "location": {"name": LOCATION}})),
        _repository(_node(repository={"name": REPOSITORY, "location": {"name": "other"}})),
    ):
        with pytest.raises(BadGatewayError):
            read(wrong)


def test_whether_a_check_belongs_to_one_definition() -> None:
    here = _node(hasAssetChecks=True)
    there = _node(hasAssetChecks=True, repository={"name": "two", "location": {"name": LOCATION}})
    second = _repository(there, name="two")

    def scope(selected: dict[str, Any], *repositories: Any) -> str:
        return assets._check_definition_scope(selected, list(repositories))

    assert scope(here, _repository(here)) == "unique"
    assert scope(here, _repository(here), second) == "ambiguous"
    quiet = _repository(there | {"hasAssetChecks": False}, name="two")
    assert scope(here, _repository(here), quiet) == "unique"
    for wrong in (
        _repository(location=None),
        _repository(name=None),
        _repository(location={"name": ""}),
        _repository(there),
        _repository(_node(hasAssetChecks=None)),
    ):
        assert scope(here, wrong) == "unknown"
    assert scope(_node(repository={"name": "", "location": {"name": LOCATION}})) == "unknown"


def _execution(run: Any = None, **changes: Any) -> dict[str, Any]:
    return {
        "runId": "r1",
        "status": "SUCCEEDED",
        "timestamp": 10,
        "run": _run() if run is None else run,
        "evaluation": {
            "success": True,
            "severity": "ERROR",
            "metadataEntries": [
                {"__typename": "IntMetadataEntry", "label": "failed", "intValue": 0}
            ],
        },
        **changes,
    }


def _read(*rows: Any) -> tuple[list[Any], bool]:
    return assets._normalize_check_executions(list(rows), LOCATION, REPOSITORY, REF, "a")


def test_the_history_of_a_check() -> None:
    [said], verified = _read(_execution())
    assert verified
    assert (said.run_id, said.passed, said.severity, said.check_name) == ("r1", True, "ERROR", "a")
    assert [(note.label, note.value) for note in said.metadata] == [("failed", 0)]
    [planned], verified = _read(_execution(evaluation=None))
    assert verified and (planned.passed, planned.severity, planned.metadata) == (None, None, [])


@pytest.mark.parametrize(
    ("row", "verified"),
    [
        ("nonsense", False),
        (_execution(runId=None), False),
        (_execution(run="nonsense"), False),
        (_execution(run=_run(runId="r2")), False),
        (_execution(run=_run(repositoryOrigin=None)), False),
        (_execution(run=_run(repositoryOrigin={"repositoryLocationName": LOCATION})), False),
        (_execution(run=_run(tags=None)), False),
        (_execution(run=_run(tags=[])), False),
        (_execution(run=_run(tags=[{"key": "phlo/ref", "value": ""}])), False),
        (_execution(run=_run(repositoryOrigin={"repositoryLocationName": "other"})), True),
        (
            _execution(
                run=_run(
                    repositoryOrigin={"repositoryLocationName": LOCATION, "repositoryName": "two"}
                )
            ),
            True,
        ),
        (_execution(run=_run(tags=[{"key": "phlo/ref", "value": "feature"}])), True),
        (_execution(status=None), False),
        (_execution(timestamp=None), False),
        (_execution(evaluation={"success": "yes"}), False),
        (_execution(evaluation={"success": True, "metadataEntries": {"a": 1}}), False),
        (_execution(evaluation={"success": True, "metadataEntries": [{"label": 1}]}), False),
    ],
)
def test_history_that_is_not_of_this_check_here_is_left_out(row, verified) -> None:
    assert _read(row) == ([], verified)
    [kept], all_verified = _read(row, _execution())
    assert kept.run_id == "r1" and all_verified is verified


# -- columns ---------------------------------------------------------------------------------


def test_the_columns_of_the_latest_load_or_else_the_declared_ones() -> None:
    def schema(name: str) -> dict[str, Any]:
        return {
            "label": "schema",
            "schema": {"columns": [{"name": name, "type": "long", "description": None}]},
        }

    def columns(node: dict[str, Any]) -> tuple[list[str], str]:
        found, source = assets.node_columns(node, REF)
        return [column.name for column in found], source

    written = _write(metadataEntries=[schema("written")])
    both = _node(metadataEntries=[schema("declared")], assetMaterializations=[written])
    assert columns(both) == (["written"], "materialization")
    assert columns(_node(metadataEntries=[schema("declared")])) == (["declared"], "definition")
    assert columns(_node()) == ([], "unavailable")
    with pytest.raises(BadGatewayError):
        assets._schema_columns([{"schema": {"columns": [{"type": "long"}]}}])


def test_the_columns_that_a_column_is_made_from() -> None:
    dependency = {"assetKey": KEY, "columnName": "price"}
    lineage = {"lineage": [{"columnName": "total", "columnDeps": [dependency]}]}
    found = assets._column_lineage([{"label": "other"}, lineage])
    assert found is not None and list(found) == ["total"]
    assert (found["total"][0].asset_key, found["total"][0].column_name) == (KEY["path"], "price")
    assert assets._column_lineage([{"label": "other"}]) is None
    for wrong in (
        ["nonsense"],
        [{"columnName": "total"}],
        [{"columnName": "total", "columnDeps": [{"assetKey": KEY}]}],
        [{"columnDeps": []}],
    ):
        with pytest.raises(BadGatewayError):
            assets._column_lineage([{"lineage": wrong}])


# -- how fresh -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("age", "own", "policy", "default", "expected"),
    [
        (60, 60, None, None, ("fresh", None)),
        (61, 60, None, None, ("stale", None)),
        (61, 60, 100, None, ("fresh", None)),
        (61, None, None, 60, ("stale", None)),
        (61, None, None, None, ("unknown", "missing_sla")),
        (-1, 60, None, None, ("unknown", "future_observation")),
        (None, 60, None, None, ("unknown", "no_observation")),
    ],
)
def test_how_fresh_a_table_is(age, own, policy, default, expected) -> None:
    now = datetime(2026, 1, 2, tzinfo=UTC)
    asset: Any = SimpleNamespace(
        id="raw/orders",
        layer="bronze",
        freshness_sla_seconds=own,
        freshness_from=None if own is None else "code",
        freshness_observed_at=None if age is None else now - timedelta(seconds=age),
        freshness_reason=None,
        turned_off=False,
    )
    policies = {} if policy is None else {"raw/orders": policy}
    defaults: Any = default and SimpleNamespace(freshness_sla_seconds=lambda _: default)
    assert assets._freshness_state(asset, policies, defaults, now) == expected
    asset.turned_off = True
    assert assets._freshness_state(asset, policies, defaults, now)[0] == "unknown"
    asset.turned_off = False
    counts = assets._count_freshness([asset, asset], policies, defaults, now)
    assert getattr(counts, expected[0]) == 2
