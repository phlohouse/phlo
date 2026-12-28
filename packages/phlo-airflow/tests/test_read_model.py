"""The Airflow read model against a fake Airflow REST API v2."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from phlo.capabilities.orchestrator_reads import (
    ALL_FEATURES,
    OrchestratorActionRefused,
    OrchestratorInvalid,
    OrchestratorUnavailable,
)

from phlo_airflow import naming, read_model
from phlo_airflow.read_model import (
    AirflowClient,
    AirflowReadModel,
    _log_text,
    daily_partition_keys,
    phlo_run_id,
    split_run_id,
)

DAG = "phlo_orders"
RUN = "manual__2026-12-17T04:13:01+00:00"


def _asset(**descriptor: Any) -> dict[str, Any]:
    declared = {
        "version": 1,
        "key": "orders",
        "description": "Orders",
        "group": "sales",
        "kinds": ["dlt"],
        "deps": ["raw.customers"],
        "tags": {"source": "dlt"},
        "metadata": {"phlo/relation": "raw.orders"},
        "checks": [
            {"name": "contract", "description": "Contract", "blocking": True, "task": None},
            {
                "name": "row_count",
                "description": None,
                "blocking": False,
                "task": "check__row_count",
            },
        ],
        "partitions": {"kind": "daily", "start_date": "2026-12-10", "timezone": "UTC"},
        "freshness_fail_seconds": 86400,
        "dag_id": DAG,
        "cron": "0 3 * * *",
        **descriptor,
    }
    return {
        "id": 1,
        "name": "orders",
        "uri": "phlo://asset/orders",
        "extra": {"phlo": declared},
        "producing_tasks": [{"dag_id": DAG, "task_id": "materialize"}],
    }


def _run(state: str = "success", **row: Any) -> dict[str, Any]:
    return {
        "dag_id": DAG,
        "dag_run_id": RUN,
        "state": state,
        "queued_at": "2026-12-17T04:13:01Z",
        "start_date": "2026-12-17T04:13:02Z",
        "end_date": "2026-12-17T04:13:18Z" if state in {"success", "failed"} else None,
        "run_type": "manual",
        "conf": {"tags": {"phlo/trigger": "cli"}, "partition": "2026-12-15"},
        "note": None,
        **row,
    }


class FakeAirflow:
    """Answers the Airflow API calls the read model makes, recording each one."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, Any], Any]] = []
        self.assets = [_asset()]
        self.runs = [_run()]
        self.dags = [
            {
                "dag_id": DAG,
                "description": "Loads orders",
                "is_paused": False,
                "timetable_summary": "0 3 * * *",
                "owners": ["airflow", "data-team"],
                "tags": [{"name": "phlo-asset"}, {"name": "sales"}],
            }
        ]
        self.task_instances: dict[str, list[dict[str, Any]]] = {}
        self.xcoms: dict[tuple[str, str], Any] = {}
        self.events: list[dict[str, Any]] = []
        self.require_token = False
        self.log: Any = None

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        params = dict(request.url.params.multi_items())
        body = json.loads(request.content) if request.content else None
        self.calls.append((request.method, path, params, body))
        if path == "/auth/token":
            return httpx.Response(201, json={"access_token": "token"})
        if self.require_token and request.headers.get("Authorization") != "Bearer token":
            return httpx.Response(401, json={"detail": "Not authenticated"})
        path = path.removeprefix("/api/v2")
        if path == "/monitor/health":
            return httpx.Response(200, json={"metadatabase": {"status": "healthy"}})
        if path == "/assets":
            return httpx.Response(200, json={"assets": self.assets, "total_entries": 1})
        if path == "/assets/events":
            return httpx.Response(
                200, json={"asset_events": self.events, "total_entries": len(self.events)}
            )
        if path == "/dags" and request.method == "GET":
            return httpx.Response(200, json={"dags": self.dags, "total_entries": len(self.dags)})
        if path == f"/dags/{DAG}" and request.method == "GET":
            return httpx.Response(200, json=self.dags[0])
        if path == f"/dags/{DAG}" and request.method == "PATCH":
            self.dags[0] = {**self.dags[0], **body}
            return httpx.Response(200, json=self.dags[0])
        if path.endswith("/dagRuns") and request.method == "GET":
            return httpx.Response(
                200, json={"dag_runs": self.runs, "total_entries": len(self.runs)}
            )
        if path == f"/dags/{DAG}/dagRuns" and request.method == "POST":
            row = _run("queued", dag_run_id="manual__new", conf=body["conf"], note=body["note"])
            return httpx.Response(200, json=row)
        if path == f"/dags/{DAG}/dagRuns/{RUN}" and request.method == "GET":
            return httpx.Response(200, json=self.runs[0])
        if path == f"/dags/{DAG}/dagRuns/{RUN}" and request.method == "PATCH":
            self.runs[0] = {**self.runs[0], **body}
            return httpx.Response(200, json=self.runs[0])
        if path == f"/dags/{DAG}/dagRuns/{RUN}/clear":
            self.runs[0] = {**self.runs[0], "state": "queued"}
            return httpx.Response(200, json={"task_instances": []})
        if path.endswith("/taskInstances") and "/dagRuns/~/" in path:
            tasks = self.task_instances.get(params.get("task_id", ""), [])
            return httpx.Response(200, json={"task_instances": tasks, "total_entries": len(tasks)})
        if path == f"/dags/{DAG}/dagRuns/{RUN}/taskInstances":
            tasks = [task for group in self.task_instances.values() for task in group]
            return httpx.Response(200, json={"task_instances": tasks, "total_entries": len(tasks)})
        if "/xcomEntries/" in path:
            run_id = path.split("/dagRuns/")[1].split("/")[0]
            key = path.rsplit("/", 1)[1]
            value = self.xcoms.get((run_id, key))
            if value is None:
                return httpx.Response(404, json={"detail": "not found"})
            return httpx.Response(200, json={"key": key, "value": value})
        if "/logs/" in path:
            return httpx.Response(200, json=self.log)
        return httpx.Response(404, json={"detail": f"unknown {path}"})


@pytest.fixture
def airflow(monkeypatch: pytest.MonkeyPatch) -> FakeAirflow:
    monkeypatch.setattr(read_model, "default_ref", lambda: "main")
    return FakeAirflow()


def _model(fake: FakeAirflow) -> AirflowReadModel:
    return AirflowReadModel(AirflowClient("http://airflow:8080", transport=fake.transport()))


def run(coroutine: Any) -> Any:
    return asyncio.run(coroutine)


def test_run_ids_round_trip() -> None:
    assert split_run_id(phlo_run_id(DAG, RUN)) == (DAG, RUN)
    with pytest.raises(ValueError):
        split_run_id("not-an-airflow-run")


def test_assets_come_from_the_descriptor_airflow_stores(airflow: FakeAirflow) -> None:
    model = _model(airflow)
    assert model.features == ALL_FEATURES
    [asset] = run(model.list_assets())
    assert asset.key == ("orders",)
    assert asset.deps == (("raw", "customers"),)
    assert asset.job_ids == (DAG,)
    assert [check.name for check in asset.checks] == ["contract", "row_count"]
    assert asset.partition_kind == "daily"
    assert asset.freshness_fail_seconds == 86400
    assert asset.metadata == {"phlo/relation": "raw.orders"}
    assert run(model.locations()) == {"airflow"}


def test_runs_carry_tags_default_ref_and_the_dag_assets(airflow: FakeAirflow) -> None:
    page = run(_model(airflow).list_runs(limit=10))
    [only] = page.runs
    assert only.run_id == phlo_run_id(DAG, RUN)
    assert only.status == "SUCCESS"
    assert only.assets == (("orders",),)
    assert only.tags["phlo/ref"] == "main"
    assert only.tags["phlo/partition"] == "2026-12-15"
    assert only.tags["phlo/trigger"] == "cli"
    assert page.next_cursor is None
    _, _, params, _ = next(call for call in airflow.calls if call[1].endswith("/dagRuns"))
    assert params["tags"] == "phlo-asset"


def test_a_cancel_note_turns_a_failed_run_into_a_cancelled_one(airflow: FakeAirflow) -> None:
    airflow.runs = [_run("running")]
    cancelled = run(_model(airflow).cancel(phlo_run_id(DAG, RUN), reason="wrong input"))
    assert cancelled.status == "CANCELED"
    patches = [call[3] for call in airflow.calls if call[0] == "PATCH"]
    assert patches == [{"state": "failed"}, {"note": "Cancelled by phlo: wrong input"}]


def test_retry_clears_only_failed_tasks(airflow: FakeAirflow) -> None:
    airflow.runs = [_run("failed")]
    retried = run(_model(airflow).retry(phlo_run_id(DAG, RUN)))
    assert retried.status == "QUEUED"
    [clear] = [call for call in airflow.calls if call[1].endswith("/clear")]
    assert clear[3] == {"dry_run": False, "only_failed": True}


def test_a_cancelled_run_starts_again_whole_and_without_its_note(airflow: FakeAirflow) -> None:
    airflow.runs = [_run("running")]
    model = _model(airflow)
    run(model.cancel(phlo_run_id(DAG, RUN)))
    run(model.retry(phlo_run_id(DAG, RUN)))
    [clear] = [call for call in airflow.calls if call[1].endswith("/clear")]
    assert clear[3] == {"dry_run": False, "only_failed": False}
    assert [call[3] for call in airflow.calls if call[0] == "PATCH"][-1] == {"note": ""}


def test_retry_refuses_successful_and_wap_runs(airflow: FakeAirflow) -> None:
    model = _model(airflow)
    with pytest.raises(OrchestratorActionRefused, match="Only failed or cancelled runs"):
        run(model.retry(phlo_run_id(DAG, RUN)))
    airflow.runs = [_run("failed", conf={"tags": {"phlo/wap_branch": "wap-1"}})]
    with pytest.raises(OrchestratorActionRefused, match="Write-Audit-Publish"):
        run(model.retry(phlo_run_id(DAG, RUN)))


def test_launch_sends_partition_and_tags(airflow: FakeAirflow) -> None:
    launched = run(
        _model(airflow).launch(
            DAG, assets=[("orders",)], partition="2026-12-15", tags={"phlo/ref": "dev"}
        )
    )
    assert launched.run_id == phlo_run_id(DAG, "manual__new")
    assert launched.status == "QUEUED"
    [post] = [call for call in airflow.calls if call[0] == "POST" and call[1].endswith("/dagRuns")]
    assert post[3]["logical_date"] is None
    assert post[3]["conf"] == {
        "tags": {"phlo/trigger": "observatory", "phlo/ref": "dev"},
        "partition": "2026-12-15",
    }


def test_launch_may_leave_out_only_what_is_turned_off(airflow: FakeAirflow, turn_off) -> None:
    more = _asset(key="refunds", metadata={"phlo/relation": "raw.refunds"}) | {
        "id": 2,
        "name": "refunds",
        "uri": "phlo://asset/refunds",
    }
    airflow.assets.append(more)
    model = _model(airflow)
    with pytest.raises(OrchestratorActionRefused, match="cannot run part"):
        run(model.launch(DAG, assets=[("orders",)]))
    turn_off("raw.refunds")
    assert run(model.launch(DAG, assets=[("orders",)])).status == "QUEUED"


def test_launch_refuses_paused_dags_and_part_of_a_dag(airflow: FakeAirflow) -> None:
    model = _model(airflow)
    with pytest.raises(OrchestratorActionRefused, match="cannot run part"):
        run(model.launch(DAG, assets=[("other",)]))
    airflow.dags[0]["is_paused"] = True
    with pytest.raises(OrchestratorActionRefused, match="paused"):
        run(model.launch(DAG))
    assert not [call for call in airflow.calls if call[0] == "POST"]


def test_jobs_and_schedules_come_from_asset_dags(airflow: FakeAirflow) -> None:
    model = _model(airflow)
    [job] = run(model.list_jobs())
    assert job.job_id == DAG
    assert job.assets == (("orders",),)
    assert job.owners == ("data-team",)
    assert job.name == "orders"
    [schedule] = run(model.list_schedules())
    assert schedule.running is True
    stopped = run(model.set_schedule_running(DAG, False))
    assert stopped.running is False
    assert airflow.dags[0]["is_paused"] is True


def test_materializations_carry_write_metadata(airflow: FakeAirflow) -> None:
    airflow.events = [
        {
            "name": "orders",
            "source_dag_id": DAG,
            "source_run_id": RUN,
            "timestamp": "2026-12-17T04:13:18Z",
            "extra": {
                "phlo": {"metadata": {"rows_inserted": 2}, "partition": "2026-12-15", "ref": None}
            },
        },
        # Created through the API, not by a phlo run: ignored.
        {"name": "orders", "timestamp": "2026-12-17T04:14:00Z", "extra": {}},
    ]
    [found] = run(_model(airflow).list_materializations([("orders",)], limit_per_asset=5))
    assert found.partition == "2026-12-15"
    assert found.metadata == {"rows_inserted": 2}
    assert found.run is not None and found.run.status == "SUCCESS"
    assert run(_model(airflow).list_materializations(None, limit_per_asset=0)) == []


def test_check_history_reads_check_tasks_and_in_band_results(airflow: FakeAirflow) -> None:
    airflow.task_instances = {
        "check__row_count": [
            {
                "task_id": "check__row_count",
                "dag_run_id": RUN,
                "state": "failed",
                "start_date": "2026-12-17T04:13:20Z",
                "end_date": "2026-12-17T04:13:21Z",
            }
        ],
        "materialize": [
            {
                "task_id": "materialize",
                "dag_run_id": RUN,
                "state": "success",
                "map_index": -1,
                "start_date": "2026-12-17T04:13:02Z",
                "end_date": "2026-12-17T04:13:18Z",
            }
        ],
    }
    airflow.xcoms[(RUN, "phlo_checks__orders")] = [
        {"check": "contract", "passed": True, "severity": "info"}
    ]
    executions = run(_model(airflow).list_check_executions(("orders",), limit=10))
    by_name = {item.check_name: item for item in executions}
    assert by_name["row_count"].status == "FAILED"
    assert by_name["row_count"].severity == "WARN"
    assert by_name["contract"].status == "SUCCEEDED"
    assert by_name["contract"].passed is True
    assert by_name["contract"].severity == "ERROR"


def test_daily_partitions_are_listed_newest_first(airflow: FakeAirflow) -> None:
    now = datetime(2026, 12, 13, 12, tzinfo=UTC)
    spec = {"kind": "daily", "start_date": "2026-12-10", "timezone": "UTC"}
    assert daily_partition_keys(spec, now) == ["2026-12-12", "2026-12-11", "2026-12-10"]
    keys = run(_model(airflow).list_partitions(("orders",)))
    assert keys[-1] == "2026-12-10"
    assert keys == sorted(keys, reverse=True)


def test_run_events_and_logs_come_from_task_instances(airflow: FakeAirflow) -> None:
    airflow.runs = [_run("failed")]
    airflow.task_instances = {
        "materialize": [
            {
                "task_id": "materialize",
                "dag_run_id": RUN,
                "state": "failed",
                "try_number": 1,
                "map_index": -1,
                "start_date": "2026-12-17T04:13:02Z",
                "end_date": "2026-12-17T04:13:18Z",
            }
        ]
    }
    airflow.log = {
        "content": [
            {"timestamp": "2026-12-17T04:13:03Z", "level": "info", "event": "loading", "rows": 2},
            {
                "timestamp": "2026-12-17T04:13:04Z",
                "level": "error",
                "event": "failed",
                "dag_id": DAG,
                "error_detail": "Traceback: boom",
            },
        ]
    }
    model = _model(airflow)
    events = run(model.run_events(phlo_run_id(DAG, RUN)))
    types = [event.event_type for event in events]
    assert types[0] == "RUN_ENQUEUED"
    assert "STEP_FAILURE" in types and types[-1] == "RUN_FAILURE"
    [log] = run(model.run_logs(phlo_run_id(DAG, RUN)))
    assert log.step_key == "materialize"
    assert log.text is not None
    assert "loading rows=2" in log.text
    assert "dag_id" not in log.text
    assert "Traceback: boom" in log.text


def test_log_text_keeps_plain_text() -> None:
    assert _log_text({"content": "plain"}) == "plain"
    assert _log_text(None) is None


def test_the_client_signs_in_when_airflow_asks(airflow: FakeAirflow) -> None:
    airflow.require_token = True
    assert run(_model(airflow).locations()) == {"airflow"}
    assert any(call[1] == "/auth/token" for call in airflow.calls)


def test_client_errors_map_to_read_model_errors() -> None:
    def answer(status: int, payload: Any = None) -> AirflowClient:
        return AirflowClient(
            "http://airflow:8080",
            transport=httpx.MockTransport(
                lambda request: httpx.Response(status, json=payload or {"detail": "no"})
            ),
        )

    assert run(answer(404).request("GET", "/dags/x")) is None
    with pytest.raises(OrchestratorActionRefused, match="no"):
        run(answer(409).request("POST", "/dags/x/dagRuns"))
    with pytest.raises(OrchestratorUnavailable):
        run(answer(500).request("GET", "/dags"))
    with pytest.raises(OrchestratorInvalid):
        run(_model_with(answer(200, {"dags": "nope"})).list_jobs())


def _model_with(client: AirflowClient) -> AirflowReadModel:
    return AirflowReadModel(client)


def test_unreachable_airflow_is_unavailable() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    client = AirflowClient("http://airflow:8080", transport=httpx.MockTransport(refuse))
    with pytest.raises(OrchestratorUnavailable):
        run(AirflowReadModel(client).locations())


def test_a_queued_wap_launch_is_started_once_by_the_requests_dag(airflow: FakeAirflow) -> None:

    requests_dag = {"dag_id": naming.REQUESTS_DAG_ID, "is_paused": False}
    started: dict[str, Any] = {}
    original = airflow.handle

    def handle(request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api/v2")
        base = f"/dags/{naming.REQUESTS_DAG_ID}"
        if path == base and request.method == "GET":
            airflow.calls.append(("GET", path, {}, None))
            return httpx.Response(200, json=requests_dag)
        if path.startswith(f"{base}/dagRuns/") and request.method == "GET":
            run_id = path.rsplit("/", 1)[1]
            if run_id in started:
                return httpx.Response(200, json=started[run_id])
            return httpx.Response(404, json={"detail": "not found"})
        if path == f"{base}/dagRuns" and request.method == "POST":
            body = json.loads(request.content)
            started[body["dag_run_id"]] = body
            return httpx.Response(200, json=body)
        return original(request)

    model = AirflowReadModel(
        AirflowClient("http://airflow:8080", transport=httpx.MockTransport(handle))
    )
    assert "wap_queue" in model.features
    run(model.start_queued_launch("request-abc"))
    run(model.start_queued_launch("request-abc"))
    assert list(started) == [naming.request_dag_run_id("request-abc")]
    assert started[naming.request_dag_run_id("request-abc")]["conf"] == {
        "logical_run_id": "request-abc"
    }
    requests_dag["is_paused"] = True
    with pytest.raises(OrchestratorActionRefused, match="paused"):
        run(model.start_queued_launch("request-def"))
    started[naming.request_dag_run_id("request-abc")]["state"] = "failed"
    with pytest.raises(OrchestratorActionRefused, match="failed"):
        run(model.start_queued_launch("request-abc"))


def test_a_request_started_meanwhile_by_the_sweep_is_no_refusal(airflow: FakeAirflow) -> None:
    """The run appears between the check and the POST: Airflow answers 409."""

    run_id = naming.request_dag_run_id("request-race")
    base = f"/dags/{naming.REQUESTS_DAG_ID}"
    created: dict[str, Any] = {}
    original = airflow.handle

    def handle(request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api/v2")
        if path == base and request.method == "GET":
            return httpx.Response(200, json={"dag_id": base, "is_paused": False})
        if path == f"{base}/dagRuns/{run_id}" and request.method == "GET":
            if created:
                return httpx.Response(200, json=created)
            return httpx.Response(404, json={"detail": "not found"})
        if path == f"{base}/dagRuns" and request.method == "POST":
            created.update(dag_run_id=run_id, state="queued")  # the sweep won the race
            return httpx.Response(409, json={"detail": "already exists"})
        return original(request)

    model = AirflowReadModel(
        AirflowClient("http://airflow:8080", transport=httpx.MockTransport(handle))
    )
    run(model.start_queued_launch("request-race"))
    assert created["dag_run_id"] == run_id
