"""Runs, jobs and branches are shown only when the service behind them made sense."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi import HTTPException

from phlo_api.api import v1_branch_workflows as branches
from phlo_api.api import v1_jobs as jobs
from phlo_api.api.operation_controls import NothingChanged
from phlo_api.errors import BackendUnavailableError, BadGatewayError, NotFoundError

LOCATION, REF = "shop", "main"


def _row(**changes: Any) -> dict[str, Any]:
    return {
        "runId": "r1",
        "pipelineName": "daily",
        "status": "SUCCESS",
        "repositoryOrigin": {"repositoryLocationName": LOCATION, "repositoryName": "one"},
        "tags": [{"key": "phlo/ref", "value": REF}],
        "assetSelection": [{"path": ["raw", "orders"]}],
        "creationTime": 100,
        "startTime": 110,
        "endTime": 130,
        **changes,
    }


# -- runs ------------------------------------------------------------------------------------


def test_a_run_with_its_times() -> None:
    run = jobs._run(_row(), LOCATION, REF)
    assert run is not None
    assert (run.run_id, run.job_id, run.status, run.duration_seconds) == (
        "r1",
        "daily",
        "SUCCESS",
        20,
    )
    assert run.created_at == datetime(1970, 1, 1, 0, 1, 40, tzinfo=UTC)
    assert (
        jobs._run(_row(repositoryOrigin={"repositoryLocationName": "two"}), LOCATION, REF) is None
    )
    assert jobs._run(_row(tags=[{"key": "phlo/ref", "value": "other"}]), LOCATION, REF) is None


@pytest.mark.parametrize(
    "row",
    [
        "nonsense",
        _row(runId=""),
        _row(pipelineName=None),
        _row(status="DONE"),
        _row(creationTime=None),
        _row(startTime=200),
        _row(startTime=-1),
        _row(startTime=True),
        _row(repositoryOrigin=None),
        _row(tags=None),
        _row(tags=[{"key": "phlo/ref"}]),
        _row(assetSelection="raw"),
        _row(assetSelection=[{"path": []}]),
        _row(assetSelection=[{"path": ["raw", 1]}]),
    ],
)
def test_a_run_that_makes_no_sense_is_refused(row) -> None:
    with pytest.raises(BadGatewayError):
        jobs._run(row, LOCATION, REF)


@pytest.mark.parametrize("values", [[], ["main", "main"]])
def test_a_run_names_one_environment(values) -> None:
    tags = [{"key": "phlo/ref", "value": value} for value in values]
    with pytest.raises(BackendUnavailableError):
        jobs._run(_row(tags=tags), LOCATION, REF)


def test_what_a_run_loads() -> None:
    assert jobs._assets(None) == []
    assert jobs._assets([{"path": ["a"]}, {"assetKey": {"path": ["b", "c"]}}]) == [
        ["a"],
        ["b", "c"],
    ]


# -- answers of the orchestrator -------------------------------------------------------------


def test_an_answer_of_the_wrong_kind_is_refused() -> None:
    good = {"data": {"runs": {"__typename": "Runs", "results": []}}}
    assert jobs._field(good, "runs", "Runs")["results"] == []
    for wrong in ({}, {"data": None}, {"data": {"runs": []}}, {"data": {"runs": {}}}):
        with pytest.raises(BadGatewayError):
            jobs._field(wrong, "runs", "Runs")


@pytest.mark.parametrize(
    ("kind", "error", "status"),
    [
        ("PythonError", BackendUnavailableError, None),
        ("RunNotFoundError", NotFoundError, None),
        ("UnauthorizedError", HTTPException, 403),
        ("InvalidStepError", HTTPException, 422),
        (None, BadGatewayError, None),
    ],
)
def test_what_a_refused_action_becomes(kind, error, status) -> None:
    done = {"data": {"launch": {"__typename": "LaunchRunSuccess", "id": 1}}}
    ask = {"name": "launch", "success_type": "LaunchRunSuccess", "target_type": "Run"}
    assert jobs._mutation_field(done, **ask)["id"] == 1
    with pytest.raises((error, NothingChanged)) as refused:
        jobs._mutation_field({"data": {"launch": {"__typename": kind}}}, **ask)
    reason = refused.value.error if isinstance(refused.value, NothingChanged) else refused.value
    assert isinstance(reason, error)
    # Only a typed refusal proves that nothing was started, so that it may be asked again.
    assert isinstance(refused.value, NothingChanged) is (kind not in {"PythonError", None})
    if status is not None:
        assert isinstance(reason, HTTPException) and reason.status_code == status


# -- jobs ------------------------------------------------------------------------------------


def test_what_a_definition_says_about_itself() -> None:
    node = {
        "metadataEntries": [
            {"label": "owner", "text": "ann"},
            {"label": "none", "jsonString": "null"},
            {"label": "word", "text": "null"},
            {"label": "empty", "text": ""},
            {"label": "source_name", "text": "shop"},
            {"label": 1, "text": "x"},
            "nonsense",
        ],
        "tags": [{"key": "domain", "value": "sales"}, {"key": "half"}, "nonsense"],
        "groupName": "raw",
        "owners": [{"email": "bob@x.org"}, {"team": "data"}, {}, "nonsense"],
    }
    assert jobs._definition_metadata(node) == {
        "owner": "ann",
        "word": "null",
        "source_name": "shop",
        "domain": "sales",
        "group": "raw",
        "source": "shop",
    }
    assert jobs._definition_owners(node) == ["ann", "bob@x.org", "data"]
    grouped = {"tags": [{"key": "group", "value": "mine"}], "groupName": "raw"}
    assert jobs._definition_metadata(grouped)["group"] == "mine"


@pytest.mark.parametrize(
    ("consumers", "expected"),
    [
        (None, False),
        (["batch_release"], True),
        ([{"name": "Batch release"}], True),
        ([1, "someone", {"name": "else"}, {}], False),
    ],
)
def test_whether_a_batch_release_waits_for_it(consumers, expected) -> None:
    metadata = {} if consumers is None else {"consumers": json.dumps(consumers)}
    assert jobs._feeds_release(metadata) is expected
    for wrong in ("{", "{}"):
        with pytest.raises(BadGatewayError):
            jobs._feeds_release({"consumers": wrong})


def _repository(**changes: Any) -> dict[str, Any]:
    return {
        "name": "one",
        "location": {"name": LOCATION},
        "pipelines": [{"name": "weekly"}, {"name": "daily"}],
        **changes,
    }


def test_the_repositories_and_jobs_of_one_place() -> None:
    def ask(*nodes: Any) -> dict[str, Any]:
        found = {"__typename": "RepositoryConnection", "nodes": list(nodes)}
        return {"data": {"repositoriesOrError": found}}

    here, other = _repository(), _repository(location={"name": "two"})
    assert jobs._repositories(ask(here, other), LOCATION) == [here]
    for wrong in ("nonsense", _repository(location=None), _repository(location={})):
        with pytest.raises(BadGatewayError):
            jobs._repositories(ask(wrong), LOCATION)
    with pytest.raises(BadGatewayError):
        jobs._repositories(ask(*[here] * (jobs._INVENTORY_LIMIT + 1)), LOCATION)

    found = jobs._jobs([here], "dev", {("one", "daily"): [["raw", "orders"]]})
    assert [job.id for job in found] == ["daily", "weekly"]
    assert found[0].selected_assets == [["raw", "orders"]] and found[1].selected_assets == []
    assert found[0].resource_id == "dagster-job:shop:one:daily"
    for repository in (
        _repository(name=None),
        _repository(pipelines=None),
        _repository(pipelines=["nonsense"]),
        _repository(pipelines=[{}]),
        _repository(pipelines=[{"name": f"j{at}"} for at in range(jobs._INVENTORY_LIMIT + 1)]),
    ):
        with pytest.raises(BadGatewayError):
            jobs._jobs([repository], "dev", {})


def test_the_schedules_of_a_repository_are_a_list_of_things_with_a_state() -> None:
    assert jobs._state_status({"state": {"status": "RUNNING"}}, "state") == "RUNNING"
    for wrong in (None, {}, {"state": None}, {"state": {"status": 1}}):
        with pytest.raises(BadGatewayError):
            jobs._state_status(wrong, "state")
    assert jobs._inventory({"schedules": [{}]}, "schedules") == [{}]
    for wrong in (None, {}, [1]):
        with pytest.raises(BadGatewayError):
            jobs._inventory({"schedules": wrong}, "schedules")


# -- branches --------------------------------------------------------------------------------


@pytest.fixture
def nessie(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Ask Nessie something and choose what it answers."""
    monkeypatch.setattr(branches, "project_env_value", lambda _: "http://nessie/api/v2/")

    def ask(answer: Any, **options: Any) -> Any:
        def respond(request: httpx.Request) -> httpx.Response:
            assert str(request.url) == "http://nessie/api/v2/trees"
            if isinstance(answer, Exception):
                raise answer
            return answer

        def client() -> httpx.AsyncClient:
            return httpx.AsyncClient(transport=httpx.MockTransport(respond))

        monkeypatch.setattr(branches, "backend_client", client)
        return asyncio.run(branches._nessie("GET", "/api/v2/trees", **options))

    return ask


def test_what_nessie_answers(nessie) -> None:
    assert nessie(httpx.Response(200, json={"a": 1})) == {"a": 1}
    assert nessie(httpx.Response(200, json=[1])) == [1]
    assert nessie(httpx.Response(204)) == {}
    assert nessie(httpx.Response(200)) == {}
    assert nessie(httpx.Response(404), allow_not_found=True) is None


@pytest.mark.parametrize(
    ("answer", "error", "status"),
    [
        (httpx.ConnectError("gone"), BackendUnavailableError, None),
        (httpx.Response(500), BackendUnavailableError, None),
        (httpx.Response(404), NotFoundError, None),
        (httpx.Response(409), HTTPException, 409),
        (httpx.Response(412), HTTPException, 409),
        (httpx.Response(400), HTTPException, 422),
        (httpx.Response(200, text="{"), BadGatewayError, None),
        (httpx.Response(200, json=3), BadGatewayError, None),
    ],
)
def test_what_a_refusal_of_nessie_becomes(nessie, answer, error, status) -> None:
    with pytest.raises(error) as refused:
        nessie(answer)
    if status is not None:
        assert refused.value.status_code == status


@pytest.mark.parametrize(
    "configured", ["http://n", "http://n/", "http://n/api/v1", "http://n/api/v2/"]
)
def test_the_address_of_nessie(monkeypatch, configured) -> None:
    monkeypatch.setattr(branches, "project_env_value", lambda _: configured)
    assert branches._base_url() == "http://n"
    monkeypatch.setattr(branches, "project_env_value", lambda _: None)
    with pytest.raises(BackendUnavailableError):
        branches._base_url()


def test_the_names_that_an_environment_may_use() -> None:
    target: Any = SimpleNamespace(nessie_ref="main")
    assert branches._validate_name("dev-orders", "dev") == "dev-orders"
    for name in ("orders", "prod-orders", "dev-a b", "dev-a/../b"):
        with pytest.raises(HTTPException, match="422"):
            branches._validate_name(name, "dev")
    assert [branches._scope_ref(name, "dev", target) for name in ("main", "dev-a", "prod-a")] == [
        True,
        True,
        False,
    ]


def test_a_merge_needs_all_three_checks_to_pass() -> None:
    def check(status: str, matches: bool = True) -> branches.BranchCheck:
        return branches._check_verdict(
            check_name="tests", run_id="r1", status=status, evidence_matches=matches
        )

    good = check("SUCCESS")
    assert (good.status, good.message) == ("passed", None)
    bad = check("FAILURE")
    assert (bad.status, bad.message) == ("failed", "Check run ended with FAILURE.")
    assert check("SUCCESS", matches=False).status == "failed"
    assert branches._check_result([good] * 3)["status"] == "succeeded"
    for checks in ([good, good], [good, good, bad], []):
        result = branches._check_result(checks)
        assert (result["passed"], result["status"]) == (False, "rejected")


def test_the_key_that_makes_an_action_happen_once() -> None:
    assert branches._require_action_key("k" * 200) == "k" * 200
    for key in (None, "", " ", "k" * 201):
        with pytest.raises(HTTPException, match="422"):
            branches._require_action_key(key)


def test_the_tables_that_two_branches_both_changed() -> None:
    def details(*keys: Any) -> dict[str, Any]:
        return {"details": [{"conflict": {"key": {"elements": key}}} for key in keys]}

    keys = branches._merge_conflict_keys
    assert keys(details(["raw", "b"], ["raw", "a"], ["raw", "b"])) == ["raw.a", "raw.b"]
    assert keys({"details": [{"key": {"elements": ["raw", "c"]}, "conflict": {}}]}) == ["raw.c"]
    assert keys({"details": [{"key": {"elements": ["raw", "d"]}}, "nonsense"]}) == []
    assert keys({}) == []
    for wrong in (None, [], [""], [1]):
        with pytest.raises(BadGatewayError):
            keys(details(wrong))


def test_a_merge_notes_who_signed_and_reviewed_it() -> None:
    def noted(**given: Any) -> dict[str, str]:
        blank = {"signature_id": "s1", "reviewer_subject": None, "incident_id": None}
        return branches._merge_properties(SimpleNamespace(**blank | given))

    assert noted() == {"phlo.signature_id": "s1"}
    assert noted(reviewer_subject="bob", incident_id="i1") == {
        "phlo.signature_id": "s1",
        "phlo.reviewed_by": "bob",
        "phlo.incident_id": "i1",
    }


def test_what_a_merge_sends(monkeypatch) -> None:
    sent: list[Any] = []

    async def ask(method: str, path: str, *, body: dict[str, Any]) -> Any:
        sent.append((method, path, body))
        return {"wasApplied": True}

    monkeypatch.setattr(branches, "_nessie", ask)
    source: Any = SimpleNamespace(name="dev-a", hash="aa")
    target: Any = SimpleNamespace(name="release/1", hash="bb")
    merge: Any = {"source": source, "target": target, "message": "m"}
    asyncio.run(branches._merge_payload(**merge, dry_run=True))
    asyncio.run(
        branches._merge_payload(
            **merge, dry_run=False, authors=("ann",), key_merge_modes=({"key": 1},)
        )
    )
    [(method, path, trial), (_, _, real)] = sent
    assert (method, path) == ("POST", "/api/v2/trees/release%2F1@bb/history/merge")
    assert (trial["fromRefName"], trial["fromHash"], trial["isDryRun"]) == ("dev-a", "aa", True)
    assert "commitMeta" not in trial and "keyMergeModes" not in trial
    assert real["isDryRun"] is False and real["keyMergeModes"] == [{"key": 1}]
    assert real["commitMeta"] == {"message": "m", "authors": ["ann"], "properties": {}}
