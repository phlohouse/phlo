"""Jobs and runs: an answer that Dagster should not give is an error, never a wrong page."""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest
from test_v1_jobs_read import _run
from test_v1_jobs_read import api as jobs_api

from phlo_api.api import operation_controls, v1_jobs

if TYPE_CHECKING:
    from collections.abc import Callable

api = jobs_api
BAD_ANSWER, DOWN = 502, 503


class Jobs:
    """The jobs API over a Dagster whose answers a test may change."""

    def __init__(self, api: Any) -> None:
        self.client, self.state, monkeypatch = api
        self.changes: dict[str, Callable[[Any], Any]] = {}
        self.replies: dict[str, Callable[[], Any]] = {}
        self.asked: list[str] = []
        dagster = v1_jobs.graphql_request

        async def answer(url: str, query: str, variables: Any = None) -> Any:
            name = query.split("(")[0].split()[1]
            self.asked.append(name)
            if name in self.replies:
                return {"data": self.replies[name]()}
            said = await dagster(url, query, variables)
            if name in self.changes:
                self.changes[name](said["data"])
            return said

        monkeypatch.setattr(v1_jobs, "graphql_request", answer)

    def says(self, name: str, data: Any) -> None:
        """Answer the query of this name with ``data``."""
        self.replies[name] = lambda: data

    def repository(self, **changes: Any) -> None:
        self.changes["V1Jobs"] = lambda said: [
            node.update(changes) for node in said["repositoriesOrError"]["nodes"]
        ]

    def asset(self, **changes: Any) -> None:
        self.changes["V1AssetJobs"] = lambda said: [
            node.update(changes) for node in said["repositoryOrError"]["assetNodes"]
        ]

    def run(self, **changes: Any) -> None:
        self.state["runs"] = [_run("r", "prod_loc", "main") | changes]

    def events(self, *events: Any, **changes: Any) -> None:
        def change(said: Any) -> None:
            said["runOrError"]["eventConnection"].update({"events": list(events)} | changes)

        self.changes["V1Run"] = change

    def get(self, path: str) -> Any:
        return self.client.get(f"/api/v1{path}{'&' if '?' in path else '?'}env=prod")

    def post(self, path: str, **body: Any) -> Any:
        said = {"idempotency_key": "key", "confirmed": True} | body
        return self.client.post(f"/api/v1{path}?env=prod", json=said)


@pytest.fixture
def jobs(api: Any) -> Jobs:
    return Jobs(api)


@pytest.fixture
def acting(jobs: Jobs, monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> Jobs:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    for name in ("SINGLE_REPLICA", "SINGLE_PROCESS", "REF_TAG_CONTRACT"):
        monkeypatch.setenv(f"PHLO_V1_ACTIONS_{name}", "1")
    monkeypatch.setattr(
        operation_controls,
        "require_scope",
        lambda _request, required_scope: {"subject": "operator", "scopes": [required_scope]},
    )
    return jobs


# -- the inventory ------------------------------------------------------------------------


_SCHEDULE = {"id": "s", "name": "daily", "pipelineName": "orders"}


@pytest.mark.parametrize(
    "changes",
    [
        {"name": None},
        {"pipelines": None},
        {"pipelines": ["orders"]},
        {"pipelines": [{"name": 3}]},
        {"location": None},
        {"location": {"name": 1}},
    ],
)
def test_a_broken_repository_fails_every_page_of_jobs(jobs, changes) -> None:
    jobs.repository(**changes)
    for path in ("", "/orders", "/orders/partitions", "/orders/schedules", "/orders/summary"):
        assert jobs.get(f"/jobs{path}").status_code == BAD_ANSWER, path


@pytest.mark.parametrize(
    "changes",
    [
        {"schedules": None},
        {"schedules": ["daily"]},
        {"schedules": [_SCHEDULE | {"name": None}]},
        {"schedules": [_SCHEDULE | {"pipelineName": 1}]},
        {"schedules": [_SCHEDULE]},
        {"schedules": [_SCHEDULE | {"scheduleState": {"status": None}}]},
        {"sensors": {}},
        {"sensors": [{"sensorType": "AUTOMATION", "name": None}]},
        {"sensors": [{"sensorType": "AUTOMATION", "name": "auto"}]},
    ],
)
def test_a_broken_schedule_fails_the_schedules_and_not_the_jobs(jobs, changes) -> None:
    jobs.repository(**changes)
    assert jobs.get("/jobs/orders/schedules").status_code == BAD_ANSWER
    assert jobs.get("/jobs").status_code == 200


@pytest.mark.parametrize(
    "changes",
    [
        {"repository": None},
        {"repository": {"name": "other", "location": {"name": "prod_loc"}}},
        {"repository": {"name": "repo", "location": {"name": "stage_loc"}}},
        {"repository": {"name": "repo"}},
        {"jobNames": None},
        {"assetKey": None},
        {"assetKey": {"path": []}},
        {"assetKey": {"path": ["a", 1]}},
        {"metadataEntries": [{"label": "consumers", "text": "{"}]},
        {"metadataEntries": [{"label": "consumers", "text": "{}"}]},
    ],
)
def test_an_asset_that_is_not_of_the_job_is_an_error(jobs, changes) -> None:
    jobs.asset(**changes)
    assert jobs.get("/jobs").status_code == BAD_ANSWER


def test_assets_that_are_not_listed_are_an_error(jobs) -> None:
    jobs.says("V1AssetJobs", {"repositoryOrError": {"__typename": "PythonError"}})
    assert jobs.get("/jobs").status_code == BAD_ANSWER


@pytest.mark.parametrize(
    ("consumers", "feeds"),
    [
        (["batch_release"], True),
        ([{"name": "Batch release"}], True),
        ([{"name": "finance"}, 3, "report"], False),
    ],
)
def test_a_job_feeds_a_release_when_one_of_its_assets_does(jobs, consumers, feeds) -> None:
    jobs.asset(metadataEntries=[{"label": "consumers", "jsonString": json.dumps(consumers)}])
    assert jobs.get("/jobs/orders").json()["feeds_batch_release"] is feeds


def test_one_job_is_described_like_in_the_list(jobs) -> None:
    found = jobs.get("/jobs/orders")
    assert found.status_code == 200
    assert [found.json()] == jobs.get("/jobs").json()["items"]
    assert found.json()["selected_assets"] == [["prod_loc", "orders"]]


@pytest.mark.parametrize("page", ["", "/partitions", "/schedules", "/patterns", "/summary"])
def test_no_page_of_a_job_that_is_not_there_is_found(jobs, page) -> None:
    assert jobs.get(f"/jobs/orders{page}").status_code == 200
    assert jobs.get(f"/jobs/nobody{page}").status_code == 404


@pytest.mark.parametrize(
    "found", [None, {}, {"partitionKeysOrError": None}, {"partitionKeysOrError": {}}]
)
def test_partitions_that_dagster_cannot_list_are_an_error(jobs, found) -> None:
    jobs.says("V1JobPartitions", {"pipelineOrError": found})
    assert jobs.get("/jobs/orders/partitions").status_code == BAD_ANSWER


# -- runs -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "changes",
    [
        {"runId": ""},
        {"runId": None},
        {"pipelineName": ""},
        {"pipelineName": 4},
        {"status": "DONE"},
        {"creationTime": None},
        {"creationTime": True},
        {"creationTime": -1},
        {"creationTime": 1e300},
        {"startTime": "10"},
        {"startTime": 30, "endTime": 20},
        {"assetSelection": {}},
        {"assetSelection": [{"path": []}]},
        {"assetSelection": ["orders"]},
        {"repositoryOrigin": None},
        {"repositoryOrigin": {}},
    ],
)
def test_a_broken_run_is_an_error_in_the_list(jobs, changes) -> None:
    jobs.run(**changes)
    assert jobs.get("/runs").status_code == BAD_ANSWER


@pytest.mark.parametrize("tags", [[], [{"key": "phlo/ref", "value": "main"}] * 2])
def test_a_run_that_does_not_say_its_branch_is_not_shown(jobs, tags) -> None:
    jobs.run(tags=tags)
    assert jobs.get("/runs/r").status_code == DOWN


def test_a_run_shows_only_the_tags_that_phlo_and_dagster_set(jobs) -> None:
    ref = {"key": "phlo/ref", "value": "main"}
    jobs.run(
        endTime=None,
        assetSelection=None,
        tags=[ref, {"key": "secret", "value": "x"}, {"key": "phlo/partition", "value": "p"}],
    )
    assert jobs.get("/runs/r").json() == {
        "run_id": "r",
        "job_id": "orders",
        "status": "SUCCESS",
        "created_at": "1970-01-01T00:00:01Z",
        "started_at": "1970-01-01T00:00:10Z",
        "ended_at": None,
        "duration_seconds": None,
        "selected_assets": [],
        "tags": {"phlo/partition": "p"},
        "logs_url": "/api/v1/runs/r/logs",
        "resource_id": "dagster-run:prod_loc:r",
    }


@pytest.mark.parametrize(
    ("said", "status"),
    [
        ({"__typename": "RunNotFoundError"}, 404),
        ({"__typename": "PythonError"}, BAD_ANSWER),
        (None, BAD_ANSWER),
    ],
)
def test_a_run_that_dagster_does_not_give_is_not_shown(jobs, said, status) -> None:
    jobs.changes["V1Run"] = lambda data: data.update(runOrError=said)
    jobs.run()
    for page in ("", "/timeline", "/logs"):
        assert jobs.get(f"/runs/r{page}").status_code == status


def _cursor(payload: Any) -> str:
    return base64.urlsafe_b64encode(json.dumps(payload).encode()).decode()


def test_only_a_cursor_that_the_api_gave_is_accepted(jobs) -> None:
    jobs.state["runs"] = [_run(name, "prod_loc", "main") for name in "abc"]
    first = jobs.get("/runs?limit=2").json()
    given = json.loads(base64.urlsafe_b64decode(first["next_cursor"]))
    assert given["after"] == "b"
    assert [
        run["run_id"]
        for run in jobs.get(f"/runs?limit=2&cursor={first['next_cursor']}").json()["items"]
    ] == ["c"]
    for changed in ([], {"after": "b"}, given | {"after": ""}, given | {"after": 1}):
        assert jobs.get(f"/runs?limit=2&cursor={_cursor(changed)}").status_code == 422
    for text in ("x", "%C3%A9", base64.urlsafe_b64encode(b"\xff").decode()):
        assert jobs.get(f"/runs?limit=2&cursor={text}").status_code == 422


# -- what happened in a run --------------------------------------------------------------------


_EVENT = {"__typename": "RunStartEvent", "message": "started", "timestamp": "1000"}


@pytest.mark.parametrize(
    "event",
    [
        "started",
        _EVENT | {"__typename": None},
        _EVENT | {"message": None},
        _EVENT | {"timestamp": None},
        _EVENT | {"timestamp": "yesterday"},
        _EVENT | {"timestamp": "inf"},
        _EVENT | {"timestamp": "1e300"},
        _EVENT | {"stepKey": 1},
        _EVENT | {"level": 1},
        _EVENT | {"fileKey": 1},
        _EVENT | {"stepKeys": "orders"},
        _EVENT | {"stepKeys": [1]},
        _EVENT | {"error": "failed"},
        _EVENT | {"error": {"message": None}},
        _EVENT | {"error": {"message": "x", "stack": "line"}},
        _EVENT | {"error": {"message": "x", "stack": [1]}},
        _EVENT | {"error": {"message": "x", "causes": {}}},
        _EVENT | {"error": {"message": "x", "className": 1}},
        _EVENT | {"error": {"message": "x", "causes": [{"message": 1}]}},
    ],
)
def test_a_broken_event_is_an_error(jobs, event) -> None:
    jobs.run()
    jobs.events(event)
    assert jobs.get("/runs/r/timeline").status_code == BAD_ANSWER


@pytest.mark.parametrize("changes", [{"events": None}, {"cursor": None}, {"hasMore": None}])
def test_events_without_their_page_are_an_error(jobs, changes) -> None:
    jobs.run()
    jobs.changes["V1Run"] = lambda said: said["runOrError"]["eventConnection"].update(changes)
    assert jobs.get("/runs/r/timeline").status_code == BAD_ANSWER


def test_an_event_keeps_its_cause_and_its_time(jobs) -> None:
    cause = {"message": "inner", "className": "ValueError", "stack": ["line"], "causes": []}
    jobs.run()
    jobs.events(_EVENT | {"error": {"message": "outer", "causes": [cause]}, "stepKeys": None})
    [event] = jobs.get("/runs/r/timeline").json()["items"]
    assert (event["event_type"], event["timestamp"]) == ("RunStartEvent", "1970-01-01T00:00:01Z")
    assert event["error"]["message"] == "outer"
    assert event["error"]["causes"][0]["class_name"] == "ValueError"


_CAPTURED = {"eventType": "LOGS_CAPTURED", "fileKey": "file", "stepKeys": ["orders"]}


@pytest.mark.parametrize(
    ("said", "status", "available"),
    [
        ({"runOrError": None}, 200, False),
        ({"runOrError": {"capturedLogs": None}}, 200, False),
        ({"runOrError": {"capturedLogs": {"stdout": None, "stderr": None}}}, 200, False),
        ({"runOrError": {"capturedLogs": {"stdout": "", "stderr": None}}}, 200, True),
        ({"runOrError": {"capturedLogs": {"stdout": 1}}}, BAD_ANSWER, None),
    ],
)
def test_output_that_is_gone_does_not_take_the_events_with_it(
    jobs, said, status, available
) -> None:
    jobs.run()
    jobs.events(_EVENT | _CAPTURED)
    jobs.says("V1RunCapturedLogs", said)
    found = jobs.get("/runs/r/logs")
    assert found.status_code == status
    if status == 200:
        assert len(found.json()["items"]) == 1
        [captured] = found.json()["captured_logs"]
        assert (captured["step_keys"], captured["available"]) == (["orders"], available)
        assert found.json()["captured_logs_available"] is available


def test_an_outage_while_reading_output_leaves_it_out(jobs) -> None:
    def down() -> Any:
        raise OSError("gone")

    jobs.run()
    jobs.events(_EVENT | _CAPTURED)
    jobs.replies["V1RunCapturedLogs"] = down
    found = jobs.get("/runs/r/logs").json()
    assert (found["captured_logs"][0]["available"], found["is_terminal"]) == (False, True)


@pytest.mark.parametrize("status", ["STARTED", "QUEUED", "CANCELING"])
def test_a_run_that_goes_on_is_not_terminal(jobs, status) -> None:
    jobs.run(status=status)
    assert jobs.get("/runs/r/logs").json()["is_terminal"] is False


def test_runs_are_counted_by_how_long_they_took(jobs) -> None:
    lengths = (0, 59, 60, 299, 300, 899, 900)
    jobs.state["runs"] = [
        _run(str(length), "prod_loc", "main", start=10, end=10 + length) for length in lengths
    ]
    found = jobs.get("/jobs/orders/summary").json()
    assert sorted(found["duration_histogram_seconds"].values(), reverse=True)[:4] == [2, 2, 2, 1]
    assert found["duration_histogram_seconds"]["300-899"] == 2
    assert found["duration_histogram_seconds"][">=900"] == 1
    assert found["counts_by_status"] == {"SUCCESS": 7}


# -- maintenance windows -----------------------------------------------------------------------


_WINDOW = {
    "id": "w",
    "starts_at": "2026-10-02T01:00:00Z",
    "ends_at": "2026-10-02T02:00:00Z",
    "description": None,
}


@pytest.fixture
def windows(api: Any, monkeypatch: pytest.MonkeyPatch):
    from phlo_api.observatory_api import settings

    client, _, _ = api

    def windows(configured: Any, operational: Any = None) -> Any:
        text = configured if isinstance(configured, str) else json.dumps({"prod": configured})
        monkeypatch.setenv("PHLO_V1_MAINTENANCE_WINDOWS", text)
        monkeypatch.setattr(
            settings, "get_operational_maintenance_windows", lambda _env: operational
        )
        return client.get("/api/v1/maintenance-windows?env=prod")

    return windows


@pytest.mark.parametrize(
    "configured",
    [
        "{",
        "{}",
        "[]",
        json.dumps({"prod": []}) + " " * 65_536,
        {},
        ["w"],
        [_WINDOW | {"id": str(number)} for number in range(101)],
        [_WINDOW, _WINDOW],
        [_WINDOW | {"ends_at": _WINDOW["starts_at"]}],
        [_WINDOW | {"starts_at": "2026-10-02T01:00:00"}],
        [{"id": "w"}],
    ],
)
def test_one_wrong_maintenance_window_makes_them_unavailable(windows, configured) -> None:
    assert windows(configured).status_code == DOWN


@pytest.mark.parametrize("operational", [{}, [_WINDOW] * 101, [{}]])
def test_wrong_windows_of_the_settings_page_make_them_unavailable(windows, operational) -> None:
    assert windows([], operational).status_code == DOWN


def test_a_hundred_windows_are_allowed(windows) -> None:
    found = windows([_WINDOW | {"id": str(number)} for number in range(100)])
    assert (found.status_code, len(found.json()["items"])) == (200, 100)


# -- actions -------------------------------------------------------------------------------------


@pytest.mark.parametrize("missing", ["SINGLE_REPLICA", "SINGLE_PROCESS", "REF_TAG_CONTRACT"])
def test_no_action_runs_without_each_of_its_settings(acting, monkeypatch, missing) -> None:
    monkeypatch.setenv(f"PHLO_V1_ACTIONS_{missing}", "0")
    for path, body in (
        ("/jobs/orders/launch", {}),
        ("/schedules/daily/pause", {"expected_status": "RUNNING"}),
        ("/runs/prod-run/retry", {"expected_status": "SUCCESS"}),
    ):
        assert acting.post(path, **body).status_code == DOWN
    assert acting.asked == []


def test_a_real_launch_and_retry_have_to_be_confirmed(acting) -> None:
    launch = acting.post("/jobs/orders/launch", dry_run=False, confirmed=False)
    retry = acting.post(
        "/runs/prod-run/retry", dry_run=False, confirmed=False, expected_status="SUCCESS"
    )
    assert (launch.status_code, retry.status_code) == (422, 422)
    assert acting.asked == []


def test_a_dry_run_checks_the_job_and_starts_nothing(acting) -> None:
    acting.state["partitions"] = []
    said = acting.post("/jobs/orders/launch", confirmed=False)
    assert said.status_code == 200
    assert (said.json()["status"], said.json()["result"]["status"]) == ("skipped", "skipped")
    assert "V1LaunchJob" not in acting.asked


@pytest.mark.parametrize("dry_run", [True, False])
def test_a_job_that_is_not_there_is_not_launched(acting, dry_run) -> None:
    assert acting.post("/jobs/nobody/launch", dry_run=dry_run).status_code == 404
    assert "V1LaunchJob" not in acting.asked


@pytest.mark.parametrize(
    ("said", "status"),
    [
        ({"__typename": "LaunchRunSuccess", "run": None}, BAD_ANSWER),
        ({"__typename": "LaunchRunSuccess", "run": {"runId": None}}, BAD_ANSWER),
        ({"__typename": "PipelineNotFoundError"}, 404),
        ({"__typename": "RunConfigValidationInvalid"}, 422),
        ({"__typename": "UnauthorizedError"}, 403),
        ({"__typename": "PythonError"}, DOWN),
        ({}, BAD_ANSWER),
        (None, BAD_ANSWER),
    ],
)
def test_a_launch_that_dagster_refuses_is_not_accepted(acting, said, status) -> None:
    acting.state["partitions"] = []
    acting.says("V1LaunchJob", {"launchPipelineExecution": said})
    assert acting.post("/jobs/orders/launch", dry_run=False).status_code == status


def test_a_schedule_that_is_not_there_is_not_changed(acting) -> None:
    said = acting.post("/schedules/nightly/pause", expected_status="RUNNING")
    assert said.status_code == 404
    assert "V1ScheduleStop" not in acting.asked


@pytest.mark.parametrize(("action", "status"), [("pause", "STOPPED"), ("resume", "RUNNING")])
def test_a_schedule_that_is_so_already_is_left_alone(acting, action, status) -> None:
    acting.state["schedule_status"]["prod_loc"] = status
    said = acting.post(f"/schedules/daily/{action}", expected_status=status)
    assert said.status_code == 200
    assert said.json()["result"] == {
        "status": "accepted",
        "schedule_status": status,
        "changed": False,
    }
    assert not {"V1ScheduleStop", "V1ScheduleStart"} & set(acting.asked)


@pytest.mark.parametrize("state", [None, {}, {"status": 1}])
def test_a_pause_that_does_not_say_how_it_went_is_an_error(acting, state) -> None:
    acting.says(
        "V1ScheduleStop",
        {"stopRunningSchedule": {"__typename": "ScheduleStateResult", "scheduleState": state}},
    )
    said = acting.post("/schedules/daily/pause", expected_status="RUNNING")
    assert said.status_code == BAD_ANSWER


def test_a_dry_retry_calls_no_orchestrator(acting, monkeypatch) -> None:
    from phlo_api.observatory_api import orchestrator_operations

    monkeypatch.setattr(orchestrator_operations, "resolve_orchestrator_operations", lambda: None)
    acting.run(status="FAILURE")
    said = acting.post("/runs/r/retry", expected_status="FAILURE")
    assert (said.status_code, said.json()["status"]) == (200, "skipped")
    wrong = acting.post("/runs/r/retry", expected_status="SUCCESS", idempotency_key="other")
    assert wrong.status_code == 409


# -- an orchestrator with a read model ---------------------------------------------------------


@pytest.mark.anyio
@pytest.mark.parametrize("anyio_backend", ["asyncio"])
async def test_the_events_of_a_read_model_come_in_pages() -> None:
    at = datetime(2026, 1, 1, tzinfo=UTC)

    async def events(_run_id: str) -> list[Any]:
        return [
            SimpleNamespace(
                event_type="LOG",
                message=str(n),
                timestamp=at,
                step_key=None,
                level=None,
                error=None,
            )
            for n in range(5)
        ]

    async def run(_run_id: str) -> Any:
        return None if _run_id == "gone" else SimpleNamespace()

    model = SimpleNamespace(get_run=run, run_events=events)
    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(v1_jobs, "run_row", lambda _run: {"runId": "r"})

        async def page(cursor: str | None) -> tuple[list[str], str, bool]:
            said = await v1_jobs._read_model_run(model, "r", 2, cursor)
            found = said["data"]["runOrError"]["eventConnection"]
            return [e["message"] for e in found["events"]], found["cursor"], found["hasMore"]

        assert await page(None) == (["0", "1"], "2", True)
        assert await page("2") == (["2", "3"], "4", True)
        assert await page("4") == (["4"], "", False)
        assert await page("9") == ([], "", False)
        for wrong in ("x", "-2"):
            with pytest.raises(v1_jobs.HTTPException) as refused:
                await page(wrong)
            assert refused.value.status_code == 422
        gone = await v1_jobs._read_model_run(model, "gone", 2, None)
        assert gone["data"]["runOrError"]["__typename"] == "RunNotFoundError"
