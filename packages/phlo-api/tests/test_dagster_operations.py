"""What phlo-api asks Dagster to do, and what it says when Dagster would refuse."""

from __future__ import annotations

import json
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi import HTTPException

from phlo_api.api.operation_controls import MutationDeferred
from phlo_api.errors import BackendUnavailableError
from phlo_api.observatory_api import dagster

pytestmark = pytest.mark.anyio
URL = "http://dagster.test/graphql"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class _Launcher:
    """Starts nothing and keeps what it was asked for."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, dict[str, Any]]] = []
        self.partitions: Any = []

    def __getattr__(self, name: str) -> Callable[..., Any]:
        async def ask(**details: Any) -> Any:
            self.asked.append((name, details))
            if name == "list_partitions":
                return self.partitions
            answer = {
                "operation": name,
                "dry_run": False,
                "accepted": True,
                "status": "QUEUED",
                "message": "Started.",
                "run_id": "new",
            }
            return SimpleNamespace(to_dict=lambda: answer)

        return ask


@pytest.fixture
def launcher(monkeypatch: pytest.MonkeyPatch) -> _Launcher:
    launcher = _Launcher()
    monkeypatch.setattr(dagster, "_dagster_operations", lambda: launcher)
    monkeypatch.setattr(dagster, "resolve_dagster_url", lambda: URL)
    monkeypatch.setattr(dagster, "durable_operation_journal", lambda: "journal")
    return launcher


@pytest.fixture
def says(monkeypatch: pytest.MonkeyPatch, launcher: _Launcher) -> Callable[..., list[Any]]:
    """Answer each question to Dagster with this, or raise it, and return the questions."""

    def says(answer: Any) -> list[Any]:
        questions: list[Any] = []

        async def ask(url: str, query: str, variables: Any = None, **options: Any) -> Any:
            assert url == URL
            questions.append((query, variables, options))
            if isinstance(answer, Exception):
                raise answer
            return answer(variables) if callable(answer) else answer

        monkeypatch.setattr(dagster, "graphql_request", ask)
        return questions

    return says


# -- talking to Dagster ---------------------------------------------------------------------------


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    sent: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(500 if request.url.path == "/broken" else 200, json={"data": 1})

    client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    monkeypatch.setattr("phlo_api.observatory_api.http_client._client", client)
    monkeypatch.setattr(dagster, "requires_http_authorization", lambda: False)
    monkeypatch.setattr(dagster, "build_service_headers", lambda *_a, **_k: {"X-Service": "api"})
    return sent


async def test_a_question_is_sent_with_its_variables_and_who_asks(sent) -> None:
    assert await dagster.graphql_request(URL, "query", {"a": 1}) == {"data": 1}
    await dagster.graphql_request(URL, "query")
    assert [json.loads(request.content)["variables"] for request in sent] == [{"a": 1}, {}]
    assert sent[0].headers["X-Service"] == "api"
    with pytest.raises(httpx.HTTPStatusError):
        await dagster.graphql_request("http://dagster.test/broken", "query")


async def test_without_a_service_identity_only_a_plain_project_asks(sent, monkeypatch) -> None:
    def none(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("no credentials")

    monkeypatch.setattr(dagster, "build_service_headers", none)
    await dagster.graphql_request(URL, "query")
    assert "X-Service" not in sent[0].headers

    monkeypatch.setattr(dagster, "requires_http_authorization", lambda: True)
    monkeypatch.setattr(dagster, "load_service_identity_credentials", none)
    with pytest.raises(RuntimeError):
        await dagster.graphql_request(URL, "query")
    assert len(sent) == 1


async def test_a_protected_project_asks_as_itself_for_one_purpose(sent, monkeypatch) -> None:
    asked: dict[str, Any] = {}

    def scoped(name: str, **details: Any) -> dict[str, str]:
        asked.update(details, name=name)
        return {"Authorization": "Bearer t"}

    monkeypatch.setattr(dagster, "requires_http_authorization", lambda: True)
    monkeypatch.setattr(dagster, "load_service_identity_credentials", lambda: "credentials")
    monkeypatch.setattr(dagster, "build_scoped_service_headers", scoped)
    await dagster.graphql_request(URL, "query", initiator="ann")
    assert sent[0].headers["Authorization"] == "Bearer t"
    assert (asked["audience"], asked["scp"]) == ("phlo-dagster", ("dagster:control",))
    assert (asked["credentials"], asked["initiator"]) == ("credentials", "ann")


# -- loading the project again --------------------------------------------------------------------


def _reloaded(status: str = "LOADED", **loaded: Any) -> dict[str, Any]:
    entry = {"loadStatus": status, "locationOrLoadError": loaded}
    return {"data": {"reloadRepositoryLocation": entry}}


async def test_the_project_is_loaded_again_under_its_own_name(says) -> None:
    questions = says(_reloaded(name="shop"))
    await dagster.reload_location("shop")
    assert questions[0][1:] == ({"name": "shop"}, {"timeout": 60.0})


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        (_reloaded(message="Traceback\n  NameError: x\n"), "the project: NameError: x$"),
        (_reloaded("LOADING", name="shop"), r"the project\.$"),
        (_reloaded(name="other"), r"the project\.$"),
        ({"data": {"reloadRepositoryLocation": None}}, r"the project\.$"),
        ({"data": None, "errors": [{"message": "x"}]}, r"the project\.$"),
        (None, r"the project\.$"),
        ([1], r"the project\.$"),
        ({"data": [1]}, r"the project\.$"),
        ({"data": {"reloadRepositoryLocation": "x"}}, r"the project\.$"),
        ({"data": {"reloadRepositoryLocation": {"locationOrLoadError": [1]}}}, r"the project\.$"),
        (httpx.ConnectError("refused"), "did not answer"),
        (json.JSONDecodeError("no json", "", 0), "did not answer"),
    ],
)
async def test_a_project_that_does_not_load_says_that_the_files_are_there(
    says, answer, message
) -> None:
    says(answer)
    with pytest.raises(BackendUnavailableError, match=message) as failed:
        await dagster.reload_location("shop")
    assert str(failed.value).startswith("The files were written, but")


# -- one asset --------------------------------------------------------------------------------------


def _asset(**changes: Any) -> dict[str, Any]:
    definition = {
        "description": "Orders",
        "computeKind": "dbt",
        "groupName": "gold",
        "hasMaterializePermission": True,
        "opNames": ["orders"],
        "metadataEntries": [
            {"label": "owner", "text": "ann"},
            {"label": "note", "description": "see docs"},
            {"label": "empty"},
            {"label": "columns", "schema": {"columns": [{"name": "old", "type": "int"}]}},
        ],
        "partitionDefinition": {"description": "Daily"},
    }
    found = {"id": "1", "key": {"path": ["gold", "orders"]}, "definition": definition}
    return {"data": {"assetOrError": found | changes}}


async def test_an_asset_shows_what_its_last_run_found_before_what_it_declares(says) -> None:
    run = {
        "timestamp": "1000",
        "runId": "r",
        "metadataEntries": [
            {"label": "columns", "schema": {"columns": [{"name": "id", "type": "bigint"}]}},
            {
                "label": "lineage",
                "lineage": [
                    {
                        "columnName": "id",
                        "columnDeps": [{"assetKey": {"path": ["raw", "o"]}, "columnName": "oid"}],
                    }
                ],
            },
        ],
    }
    questions = says(_asset(assetMaterializations=[run]))
    found = await dagster.get_asset_details("gold/orders")
    assert questions[0][1] == {"assetKey": {"path": ["gold", "orders"]}}
    assert [column.name for column in found.columns] == ["id"]
    assert found.column_lineage["id"][0].model_dump() == {
        "asset_key": ["raw", "o"],
        "column_name": "oid",
    }
    assert (found.last_materialization.run_id, found.has_materialize_permission) == ("r", True)
    assert found.metadata == [
        {"key": "owner", "value": "ann"},
        {"key": "note", "value": "see docs"},
        {"key": "empty", "value": ""},
    ]
    assert found.partition_definition == {"description": "Daily"}


async def test_an_asset_that_never_ran_shows_what_it_declares(says) -> None:
    says(_asset())
    found = await dagster.get_asset_details("gold/orders")
    assert [column.name for column in found.columns] == ["old"]
    assert (found.column_lineage, found.last_materialization) == (None, None)

    says(_asset(definition=None))
    bare = await dagster.get_asset_details("gold/orders")
    # An asset without a definition cannot be run.
    assert (bare.has_materialize_permission, bare.op_names, bare.columns) == (False, [], None)


_ERRORS = [
    ({"errors": [{"message": "denied"}]}, "denied"),
    ({"errors": [{}]}, "GraphQL error"),
    (httpx.ConnectError("refused"), "refused"),
]


@pytest.mark.parametrize(
    ("answer", "error"),
    [*_ERRORS, ({"data": {"assetOrError": {"message": "no such asset"}}}, "no such asset")],
)
async def test_an_asset_that_is_not_shown_says_why(says, launcher, answer, error) -> None:
    says(answer)
    assert await dagster.get_asset_details("orders") == {"error": error}
    # Nor is it run.
    live = dagster.MaterializeAssetRequest(dry_run=False, job_name="job")
    assert await dagster.materialize_asset("orders", live) == {"error": error}
    assert launcher.asked == []


async def test_no_asset_is_no_question(says) -> None:
    questions = says({})
    for call in (
        dagster.get_asset_details(""),
        dagster.materialize_asset("", dagster.MaterializeAssetRequest()),
    ):
        assert await call == {"error": "Asset key is required"}
    assert questions == []


# -- running an asset --------------------------------------------------------------------------------


_PLACE = {"repository_name": "repo", "repository_location_name": "shop", "job_name": "job"}


def _repository(*nodes: Any, **changes: Any) -> dict[str, Any]:
    found = {
        "__typename": "Repository",
        "name": "repo",
        "location": {"name": "shop"},
        "assetNodes": list(nodes) or [_node("orders")],
    }
    return {"data": {"repositoryOrError": found | changes}}


def _node(name: str, **changes: Any) -> dict[str, Any]:
    return {
        "assetKey": {"path": [name]},
        "hasMaterializePermission": True,
        "opNames": [name],
        "jobNames": ["job"],
        "repository": {"name": "repo", "location": {"name": "shop"}},
    } | changes


async def test_an_asset_is_run_by_the_job_of_its_own_repository(says, launcher) -> None:
    questions = says(_repository())
    said = await dagster.materialize_asset(
        "orders",
        dagster.MaterializeAssetRequest(
            dry_run=False, partition_key="p", idempotency_key="k", tags={"a": "b"}, **_PLACE
        ),
    )
    assert (said.accepted, said.run_id) == (True, "new")
    selector = {"repositoryName": "repo", "repositoryLocationName": "shop"}
    assert questions[0][1] == {"selector": selector}
    [(name, asked)] = launcher.asked
    assert name == "launch_materialize"
    assert asked == _PLACE | {
        "dagster_url": URL,
        "asset_key_path": "orders",
        "partition_key": "p",
        "run_config": None,
        "idempotency_key": "k",
        "tags": {"a": "b"},
        "asset_selection": None,
        "journal_store": "journal",
    }

    await dagster.materialize_asset(
        "orders", dagster.MaterializeAssetRequest(dry_run=False, **_PLACE)
    )
    assert launcher.asked[1][1]["journal_store"] is None


@pytest.mark.parametrize(
    ("answer", "status"),
    [
        ({"errors": [{"message": "x"}]}, 502),
        ({"data": None}, 404),
        (_repository(__typename="PythonError"), 404),
        (_repository(name="other"), 404),
        (_repository(location={"name": "other"}), 404),
        (_repository(assetNodes=None), 502),
        (_repository(assetNodes=[]), 404),
        (_repository(_node("customers")), 404),
        (_repository(_node("orders"), _node("orders")), 404),
        (_repository(_node("orders", jobNames=["other"])), 404),
        (_repository(_node("orders", repository=None)), 404),
        (_repository(_node("orders", repository={"name": "repo"})), 404),
        (_repository(_node("orders", repository={"name": "x", "location": {"name": "shop"}})), 404),
    ],
)
async def test_an_asset_that_is_not_in_the_named_place_is_not_run(
    says, launcher, answer, status
) -> None:
    says(answer)
    request = dagster.MaterializeAssetRequest(dry_run=False, **_PLACE)
    with pytest.raises(HTTPException) as refused:
        await dagster.materialize_asset("orders", request)
    assert refused.value.status_code == status
    assert launcher.asked == []


@pytest.mark.parametrize("missing", ["repository_name", "repository_location_name"])
async def test_half_a_place_is_refused(says, missing) -> None:
    questions = says(_repository())
    request = dagster.MaterializeAssetRequest(**_PLACE | {missing: None})
    with pytest.raises(HTTPException) as refused:
        await dagster.materialize_asset("orders", request)
    assert (refused.value.status_code, questions) == (422, [])


async def test_an_asset_that_may_not_be_run_is_not(says, launcher) -> None:
    says(_repository(_node("orders", hasMaterializePermission=False)))
    for dry_run, status in ((True, "DRY_RUN"), (False, "NOT_MATERIALIZABLE")):
        said = await dagster.materialize_asset(
            "orders", dagster.MaterializeAssetRequest(dry_run=dry_run, **_PLACE)
        )
        assert (said.accepted, said.dry_run, said.status) == (False, dry_run, status)
        assert "not materializable" in said.message
        assert said.details == {"op_names": ["orders"]}
    assert launcher.asked == []


async def test_a_live_run_needs_its_job(says, launcher) -> None:
    says(_asset())
    checked = await dagster.materialize_asset("orders", dagster.MaterializeAssetRequest())
    assert (checked.accepted, checked.message) == (True, "Materialization request is valid.")
    said = await dagster.materialize_asset("orders", dagster.MaterializeAssetRequest(dry_run=False))
    assert (said.accepted, said.dry_run, said.status) == (False, False, "MISSING_JOB_NAME")
    assert launcher.asked == []


@pytest.mark.parametrize("selection", [[], ["other"], ["orders", "orders"]])
async def test_a_selection_names_each_asset_once_and_the_asked_one(says, selection) -> None:
    says(_repository())
    request = dagster.MaterializeAssetRequest(asset_selection=selection, **_PLACE)
    with pytest.raises(HTTPException) as refused:
        await dagster.materialize_asset("orders", request)
    assert refused.value.status_code == 422


@pytest.mark.parametrize("allowed", [True, False])
async def test_one_asset_that_may_not_be_run_stops_its_whole_selection(
    says, launcher, allowed
) -> None:
    says(_repository(_node("orders"), _node("lines", hasMaterializePermission=allowed)))
    request = dagster.MaterializeAssetRequest(
        dry_run=False, asset_selection=["orders", "lines"], **_PLACE
    )
    assert (await dagster.materialize_asset("orders", request)).accepted is allowed
    assert len(launcher.asked) == allowed


# -- partitions and backfills ---------------------------------------------------------------------


async def test_partitions_are_listed_or_the_reason_is(launcher) -> None:
    launcher.partitions = [{"partition_key": "p", "status": "FAILED"}, {"partition_key": "q"}]
    found = await dagster.list_partitions("orders")
    assert [(item.partition_key, item.status) for item in found] == [
        ("p", "FAILED"),
        ("q", "UNKNOWN"),
    ]
    launcher.partitions = [{}]
    assert "partition_key" in (await dagster.list_partitions("orders"))["error"]


@pytest.mark.parametrize(
    ("payload", "keys"),
    [
        ({"partitions": ["b", "a"]}, ["b", "a"]),
        (
            {"partition_range": {"start": "2026-01-30", "end": "2026-02-01"}},
            ["2026-01-30", "2026-01-31", "2026-02-01"],
        ),
    ],
)
async def test_a_backfill_is_checked_and_then_started(launcher, payload, keys) -> None:
    checked = await dagster.backfill_asset("orders", dagster.BackfillAssetRequest(**payload))
    assert (checked.accepted, checked.status) == (True, "DRY_RUN")
    assert checked.details == {
        "partitions": keys,
        "partition_count": len(keys),
        "all_partitions": False,
    }
    live = dagster.BackfillAssetRequest(dry_run=False, **payload)
    unnamed = await dagster.backfill_asset("orders", live)
    assert (unnamed.accepted, unnamed.status) == (False, "MISSING_PARTITION_SET_NAME")
    assert launcher.asked == []

    live.partition_set_name = "set"
    assert (await dagster.backfill_asset("orders", live)).accepted
    [(name, asked)] = launcher.asked
    assert (name, asked["partition_keys"], asked["all_partitions"]) == (
        "launch_backfill",
        keys,
        False,
    )


async def test_a_backfill_of_everything_names_no_partitions(launcher) -> None:
    checked = await dagster.backfill_asset(
        "orders", dagster.BackfillAssetRequest(all_partitions=True)
    )
    assert checked.accepted
    assert (checked.details["partitions"], checked.details["partition_count"]) == ([], None)


@pytest.mark.parametrize(
    "partition_range",
    [
        None,
        {},
        {"start": "2026-01-01"},
        {"end": "2026-01-01"},
        {"start": "one", "end": "two"},
        {"start": "2026-01-02", "end": "2026-01-01"},
    ],
)
async def test_a_backfill_of_no_partitions_is_refused(launcher, partition_range) -> None:
    for dry_run in (True, False):
        said = await dagster.backfill_asset(
            "orders",
            dagster.BackfillAssetRequest(
                dry_run=dry_run, partition_range=partition_range, partition_set_name="set"
            ),
        )
        assert (said.accepted, said.dry_run, said.status) == (False, dry_run, "MISSING_PARTITIONS")
    assert launcher.asked == []


# -- runs -------------------------------------------------------------------------------------------


def _run_said(**run: Any) -> dict[str, Any]:
    return {"data": {"runOrError": run}}


async def test_the_state_of_a_run_is_read(says) -> None:
    tags = [{"key": "a", "value": "b"}, {"value": "x"}]
    says(_run_said(status="STARTED", pipelineName="job", startTime=1.0, tags=tags))
    assert (await dagster.get_run_status("r")).model_dump() == {
        "run_id": "r",
        "status": "STARTED",
        "pipeline_name": "job",
        "start_time": 1.0,
        "end_time": None,
        "tags": {"a": "b"},
    }


@pytest.mark.parametrize(("answer", "error"), [*_ERRORS, (_run_said(message="gone"), "gone")])
async def test_a_run_that_cannot_be_read_is_not_tried_again(says, launcher, answer, error) -> None:
    says(answer)
    request = dagster.RetryRunRequest(dry_run=False)
    assert await dagster.retry_run("r", request) == {"error": error}
    assert launcher.asked == []


@pytest.mark.parametrize(
    ("status", "again"),
    [("FAILURE", True), ("CANCELED", True), ("SUCCESS", False), ("STARTED", False), (None, False)],
)
async def test_only_a_run_that_did_not_finish_is_tried_again(says, launcher, status, again) -> None:
    says(_run_said(status=status))
    checked = await dagster.retry_run("r", dagster.RetryRunRequest())
    assert (checked.accepted, checked.status, checked.dry_run) == (again, "DRY_RUN", True)
    assert ("only FAILURE and CANCELED" in checked.message) is not again
    assert launcher.asked == []

    live = await dagster.retry_run("r", dagster.RetryRunRequest(dry_run=False, tags={"a": "b"}))
    assert live.accepted is again
    if again:
        [(name, asked)] = launcher.asked
        assert (name, asked["run_id"], asked["strategy"]) == ("launch_retry", "r", "FROM_FAILURE")
        assert asked["tags"] == {"a": "b"}
    else:
        assert (live.dry_run, live.status, launcher.asked) == (False, str(status), [])


async def test_a_cancel_passes_on_its_reason(launcher) -> None:
    request = dagster.CancelRunRequest(reason="wrong day", idempotency_key="k")
    assert (await dagster.cancel_run("r", request)).accepted
    [(name, asked)] = launcher.asked
    assert (name, asked["run_id"], asked["reason"]) == ("terminate", "r", "wrong day")


async def test_without_an_orchestrator_nothing_was_started(monkeypatch) -> None:
    def none(*_args: Any, **_kwargs: Any) -> Any:
        raise dagster.PhloConfigError("Install an orchestrator.")

    monkeypatch.setattr(dagster, "require_capability", none)
    with pytest.raises(MutationDeferred) as refused:
        await dagster.cancel_run("r", dagster.CancelRunRequest())
    assert refused.value.status_code == 503
    assert "Install an orchestrator" in (await dagster.list_partitions("orders"))["error"]
