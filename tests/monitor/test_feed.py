"""The feed the monitor screen reads: message shapes, requests and two-step actions."""

from __future__ import annotations

import io
import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from phlo.monitor.feed import Feed, MonitorSources, job_label
from phlo.monitor.lakehouse import ApiError
from phlo.monitor.runs import RunsSnapshot, RunsSource
from phlo.monitor.services import ServiceMonitor
from phlo.runs import journal
from phlo.runs.now import Unusual
from tests.monitor.fakes import FakeRuntime, detail

NIGHTLY = {"id": "nightly", "name": "Orders, every day at 02:00"}


class FakeApi:
    """phlo-api as the feed uses it, recording every call."""

    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []
        self.fail: ApiError | None = None
        self.partitions: list[str] = []
        self.freshness: dict[str, str] = {}
        self.run_status = "FAILURE"
        self.plan_hash = "plan-1"

    def _read(self, name: str, value: list[dict[str, Any]]) -> list[dict[str, Any]]:
        self.calls.append((name,))
        if self.fail is not None:
            raise self.fail
        return value

    def assets(self) -> list[dict[str, Any]]:
        assets = self._read(
            "assets",
            [
                {
                    "id": "dlt_events",
                    "group_name": "csv",
                    "freshness_status": "fresh",
                    "last_materialization_at": "2026-12-17T10:00:00Z",
                    "last_run_id": "abcdef0123456789",
                    "relation": "raw.events",
                    "row_count": 20,
                },
                {"id": "daily", "freshness_status": "stale", "dependencies": [["dlt_events"]]},
            ],
        )
        return [
            {
                **asset,
                "freshness_status": self.freshness.get(asset["id"], asset["freshness_status"]),
            }
            for asset in assets
        ]

    def jobs(self) -> list[dict[str, Any]]:
        return self._read(
            "jobs", [{"id": "__ASSET_JOB", "selected_assets": [["dlt_events"]]}, NIGHTLY]
        )

    def schedules(self) -> list[dict[str, Any]]:
        return self._read(
            "schedules", [{"id": "nightly_at_2", "job_id": "nightly", "status": "RUNNING"}]
        )

    def runs(self) -> list[dict[str, Any]]:
        return self._read(
            "runs",
            [
                {
                    "run_id": "run-1",
                    "job_id": "__ASSET_JOB",
                    "status": self.run_status,
                    "duration_seconds": 1.5,
                }
            ],
        )

    def materialize_plan(self, asset_id: str) -> dict[str, Any]:
        self.calls.append(("materialize_plan", asset_id))
        return {
            "job_name": "__ASSET_JOB",
            "selected_assets": [asset_id],
            "partition_keys": self.partitions,
            "estimated_rows": 1200,
            "plan_hash": self.plan_hash,
        }

    def materialize(self, asset_id: str, plan: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(("materialize", asset_id))
        return {"result": {"run_id": "0123456789abcdef"}}

    def launch_plan(self, job_id: str) -> dict[str, Any]:
        self.calls.append(("launch_plan", job_id))
        return {}

    def launch(self, job_id: str, partition: str | None = None) -> dict[str, Any]:
        self.calls.append(("launch", job_id, partition))
        return {"result": {"run_id": "fedcba9876543210"}}

    def run_action_plan(self, run_id: str, action: str, status: str) -> dict[str, Any]:
        self.calls.append(("run_action_plan", run_id, action, status))
        return {"message": "validated; no action was sent"}

    def run_action(self, run_id: str, action: str, status: str) -> dict[str, Any]:
        self.calls.append(("run_action", run_id, action, status))
        return {}

    def set_schedule(self, schedule_id: str, *, running: bool) -> dict[str, Any]:
        self.calls.append(("set_schedule", schedule_id, running))
        return {}


def _feed(tmp_path: Path, **changes: Any) -> tuple[Feed, io.StringIO]:
    sources = MonitorSources(
        project="fresh", services=None, runs=RunsSource(tmp_path), api=None, env="dev"
    )
    for name, value in changes.items():
        setattr(sources, name, value)
    out = io.StringIO()
    return Feed(sources, out), out


def _messages(out: io.StringIO) -> list[dict[str, Any]]:
    return [json.loads(line) for line in out.getvalue().splitlines()]


def _kinds(out: io.StringIO, kind: str) -> list[dict[str, Any]]:
    return [message["data"] for message in _messages(out) if message["type"] == kind]


def test_hello_names_the_project_and_what_is_missing(tmp_path: Path) -> None:
    feed, out = _feed(tmp_path, api_note="phlo-api is not running.")
    feed.hello()
    assert _kinds(out, "hello") == [
        {
            "project": "fresh",
            "env": "dev",
            "api_note": "phlo-api is not running.",
            "services_note": "",
            "services_seconds": 1.0,
        }
    ]


def test_services_are_sent_with_their_usage(tmp_path: Path) -> None:
    runtime = FakeRuntime([detail("trino"), detail("minio")], cpu=12.5)
    monitor = ServiceMonitor(runtime, "fresh", capacity=runtime.runtime_capacity)
    feed, out = _feed(tmp_path, services=monitor)
    feed.services()
    (message,) = _kinds(out, "services")
    assert message["available"] is True
    assert message["cpus"] == 4
    assert message["memory"] == 16 * 1024**3
    trino = next(row for row in message["rows"] if row["service"] == "trino")
    assert trino["cpu"] == 12.5
    assert trino["has_usage"] is True
    assert trino["state"] == "running"


def test_a_runtime_that_fails_is_reported_not_raised(tmp_path: Path) -> None:
    class Broken:
        capacity = None

        def sample(self) -> None:
            raise RuntimeError("docker is gone")

    feed, out = _feed(tmp_path, services=Broken())
    feed.services()
    (message,) = _kinds(out, "services")
    assert message["available"] is False
    assert message["note"] == "docker is gone"


def test_lakehouse_message_carries_assets_and_pipelines(tmp_path: Path) -> None:
    feed, out = _feed(tmp_path, api=FakeApi())
    feed.lakehouse()
    (message,) = _kinds(out, "lakehouse")
    assert message["error"] == ""
    events = {asset["id"]: asset for asset in message["assets"]}
    assert events["dlt_events"]["written_by"] == "run abcdef01"
    assert {"label": "read by", "value": "daily"} in events["dlt_events"]["facts"]
    assert {"label": "table", "value": "raw.events"} in events["dlt_events"]["facts"]
    pipelines = {pipeline["id"]: pipeline for pipeline in message["pipelines"]}
    assert pipelines["__ASSET_JOB"]["name"] == "Selected tables"
    assert pipelines["__ASSET_JOB"]["runs"][0]["seconds"] == 1.5
    assert pipelines["nightly"]["schedules"] == [{"id": "nightly_at_2", "status": "RUNNING"}]


def test_phlo_api_trouble_is_an_event_once_and_its_return_another(tmp_path: Path) -> None:
    api = FakeApi()
    feed, out = _feed(tmp_path, api=api)
    feed.lakehouse()
    api.fail = ApiError("phlo-api refused the request (503)")
    feed.lakehouse()
    feed.lakehouse()
    api.fail = None
    feed.lakehouse()
    texts = [event["text"] for event in _kinds(out, "event")]
    assert texts == ["phlo-api refused the request (503)", "is answering again"]
    assert _kinds(out, "lakehouse")[1] == {
        "error": "phlo-api refused the request (503)",
        "assets": [],
        "pipelines": [],
    }


def test_an_asset_going_stale_is_an_event(tmp_path: Path) -> None:
    api = FakeApi()
    feed, out = _feed(tmp_path, api=api)
    feed.lakehouse()
    api.freshness["dlt_events"] = "stale"
    feed.lakehouse()
    assert [(e["who"], e["text"]) for e in _kinds(out, "event")] == [("dlt_events", "went stale")]


def test_materialize_is_shown_before_it_runs(tmp_path: Path) -> None:
    api = FakeApi()
    feed, _ = _feed(tmp_path, api=api)
    reply = feed.answer({"id": 7, "op": "plan", "action": "materialize", "target": "dlt_events"})
    confirm = reply["confirm"]
    assert reply["id"] == 7
    assert confirm["title"] == "Materialize dlt_events"
    assert "pipeline    Selected tables" in confirm["lines"]
    assert "about       1,200 rows" in confirm["lines"]
    assert not any(call[0] == "materialize" for call in api.calls)
    done = feed.answer({"id": 8, "op": "do", "token": confirm["token"]})
    assert done["toast"] == "materializing dlt_events · run 01234567"
    assert ("materialize", "dlt_events") in api.calls


def test_a_token_is_used_once(tmp_path: Path) -> None:
    feed, _ = _feed(tmp_path, api=FakeApi())
    token = feed.answer({"op": "plan", "action": "materialize", "target": "dlt_events"})["confirm"][
        "token"
    ]
    feed.answer({"op": "do", "token": token})
    assert feed.answer({"op": "do", "token": token})["error"] == (
        "That question has expired. Ask again."
    )


def test_launch_runs_the_latest_partition(tmp_path: Path) -> None:
    api = FakeApi()
    api.partitions = ["2026-12-15", "2026-12-16"]
    feed, _ = _feed(tmp_path, api=api)
    feed.lakehouse()
    confirm = feed.answer({"op": "plan", "action": "launch", "target": "__ASSET_JOB"})["confirm"]
    assert "partition 2026-12-16 (the latest)" in confirm["lines"]
    feed.answer({"op": "do", "token": confirm["token"]})
    assert ("launch", "__ASSET_JOB", "2026-12-16") in api.calls


def test_a_pipeline_without_a_schedule_says_so(tmp_path: Path) -> None:
    feed, _ = _feed(tmp_path, api=FakeApi())
    feed.lakehouse()
    reply = feed.answer({"op": "plan", "action": "schedule", "target": "__ASSET_JOB"})
    assert reply["toast"] == "Selected tables has no schedule."


def test_pausing_a_running_schedule_is_marked_dangerous(tmp_path: Path) -> None:
    api = FakeApi()
    feed, _ = _feed(tmp_path, api=api)
    feed.lakehouse()
    confirm = feed.answer({"op": "plan", "action": "schedule", "target": "nightly"})["confirm"]
    assert confirm["title"] == "Pause Orders, every day at 02:00"
    assert confirm["danger"] is True
    done = feed.answer({"op": "do", "token": confirm["token"]})
    assert done["toast"] == "Orders, every day at 02:00 paused"
    assert ("set_schedule", "nightly_at_2", False) in api.calls


def test_retry_needs_the_orchestrator_to_know_the_run(tmp_path: Path) -> None:
    api = FakeApi()
    feed, _ = _feed(tmp_path, api=api)
    early = feed.answer({"op": "plan", "action": "retry", "target": "run-1"})
    assert "Still reading" in early["error"]
    feed.lakehouse()
    missing = feed.answer({"op": "plan", "action": "retry", "target": "run-9"})
    assert "has no run" in missing["error"]
    confirm = feed.answer({"op": "plan", "action": "retry", "target": "run-1"})["confirm"]
    assert confirm["title"] == "Retry run run-1 (failed)"
    assert confirm["lines"] == ["Runs the run's failed steps again, as a new run."]
    feed.answer({"op": "do", "token": confirm["token"]})
    assert ("run_action", "run-1", "retry", "FAILURE") in api.calls


def test_restart_reports_a_failed_restart(tmp_path: Path) -> None:
    def restart(service: str) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess([service], 1, "", "no such service\n")

    feed, out = _feed(tmp_path, restart=restart)
    confirm = feed.answer({"op": "plan", "action": "restart", "target": "minio"})["confirm"]
    assert confirm["danger"] is True
    reply = feed.answer({"op": "do", "token": confirm["token"]})
    assert reply["error"] == "restart of minio failed: no such service"
    assert [e["text"] for e in _kinds(out, "event")] == [
        "restarting…",
        "restart failed: no such service",
    ]


@pytest.mark.parametrize(
    ("request_", "error"),
    [
        ({"op": "plan", "action": "materialize", "target": "x"}, "phlo-api is not available."),
        ({"op": "plan", "action": "restart", "target": "x"}, "No container runtime."),
        ({"op": "output", "target": "x"}, "No container runtime."),
        ({"op": "nope"}, "Unknown request 'nope'."),
    ],
)
def test_requests_without_a_source_are_refused_with_a_reason(
    tmp_path: Path, request_: dict[str, Any], error: str
) -> None:
    feed, _ = _feed(tmp_path)
    assert feed.answer(request_)["error"] == error


def test_service_output_has_a_title(tmp_path: Path) -> None:
    feed, _ = _feed(tmp_path, service_output=lambda container: ["10:00:00  hello"])
    reply = feed.answer({"op": "output", "target": "fresh-trino-1"})
    assert reply == {"id": 0, "lines": ["10:00:00  hello"], "title": "fresh-trino-1 · last 1 lines"}


def test_serve_answers_requests_until_stdin_closes(tmp_path: Path) -> None:
    feed, out = _feed(tmp_path)
    feed.serve(io.StringIO('not json\n{"id": 3, "op": "nope"}\n'))
    feed._stop.wait(0)
    kinds = [message["type"] for message in _messages(out)]
    assert kinds[0] == "hello"


def test_job_label_names_the_implicit_job() -> None:
    assert job_label("__ASSET_JOB_0") == "Selected tables"
    assert job_label("nightly") == "nightly"


def test_a_run_being_cancelled_says_so(tmp_path: Path) -> None:
    root = tmp_path / ".phlo" / "runs" / "journal"
    drain = journal.RunJournalDrain(root, session="cli1")
    drain.emit_raw(
        [
            json.dumps(
                {
                    "event_id": "e1",
                    "event": "work.started",
                    "outcome": "success",
                    "severity": "info",
                    "observed_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
                    "correlation": {"run_id": "run-1", "asset_key": "dlt_events"},
                }
            ).encode()
        ]
    )
    drain.close()
    api = FakeApi()
    api.run_status = "CANCELING"
    feed, out = _feed(tmp_path, api=api, runs=RunsSource(root))
    feed.lakehouse()

    feed.runs()

    [run] = _kinds(out, "runs")[-1]["runs"]
    assert (run["status"], run["doing"]) == ("running", "cancelling")


class _QuietLineRuns:
    """A runs source whose service line has gone quiet a minute longer at every look."""

    def __init__(self) -> None:
        self.looks = 0

    def sample(self) -> RunsSnapshot:
        self.looks += 1
        notice = Unusual(
            at="2026-12-17T17:00:00Z",
            kind="stopped",
            subject="trino",
            text=f"WARN memory · last seen {12 + self.looks}m ago (usually every 1s)",
            same="WARN memory 2026-12-17T17:00:00Z",
        )
        return RunsSnapshot(runs=[], unusual=[notice])


def test_a_line_that_went_quiet_is_one_event_however_long_it_stays_quiet(tmp_path: Path) -> None:
    feed, out = _feed(tmp_path, runs=_QuietLineRuns())

    for _ in range(3):
        feed.runs()

    quiet = [e for e in _kinds(out, "event") if "WARN memory" in e["text"]]
    assert len(quiet) == 1


class _FailedRuns:
    """A runs source with one failed run, counting how often its reason is asked."""

    def __init__(self, failures: int = 0) -> None:
        self.asked = 0
        self.failures = failures  # how many reads fail before one answers

    def sample(self) -> RunsSnapshot:
        from phlo.runs.journal import RunSummary

        failed = RunSummary(run_id="run-9", assets=["dlt_events"], failed=True, finished=True)
        return RunsSnapshot(runs=[failed])

    def reason(self, run_id: str) -> str:
        self.asked += 1
        if self.failures:
            self.failures -= 1
            raise OSError("the journal is busy")
        return "ConnectionError: the API timed out"


def test_a_failed_run_carries_why_it_failed_read_once(tmp_path: Path) -> None:
    runs = _FailedRuns()
    feed, out = _feed(tmp_path, runs=runs)

    feed.runs()
    feed.runs()

    [run] = _kinds(out, "runs")[-1]["runs"]
    assert run["reason"] == "ConnectionError: the API timed out"
    assert runs.asked == 1


class _MovedOnApi(FakeApi):
    """phlo-api whose branch moved on between the plan and its confirmation, once."""

    def __init__(self, *, moved: bool = True) -> None:
        super().__init__()
        self.conflicts = 1
        self.moved = moved

    def materialize(self, asset_id: str, plan: dict[str, Any]) -> dict[str, Any]:
        if self.conflicts:
            self.conflicts -= 1
            if self.moved:
                self.plan_hash = "moved-on"
                raise ApiError("The ref changed. Refresh the estimate.", status=409)
            raise ApiError("operation_in_progress", status=409)
        return super().materialize(asset_id, plan)


def test_a_plan_that_went_out_of_date_is_shown_again_not_run(tmp_path: Path) -> None:
    api = _MovedOnApi()
    feed, _ = _feed(tmp_path, api=api)
    token = feed.answer({"op": "plan", "action": "materialize", "target": "dlt_events"})["confirm"][
        "token"
    ]

    again = feed.answer({"op": "do", "token": token})

    assert "toast" not in again and "changed since" in again["note"]
    assert again["confirm"]["title"] == "Materialize dlt_events"
    done = feed.answer({"op": "do", "token": again["confirm"]["token"]})
    assert done["toast"].startswith("materializing dlt_events")


def test_a_refusal_with_the_same_plan_is_shown_as_it_is(tmp_path: Path) -> None:
    api = _MovedOnApi(moved=False)
    feed, _ = _feed(tmp_path, api=api)
    token = feed.answer({"op": "plan", "action": "materialize", "target": "dlt_events"})["confirm"][
        "token"
    ]

    refused = feed.answer({"op": "do", "token": token})

    assert refused["error"] == "operation_in_progress"
    assert "confirm" not in refused and "note" not in refused


def test_a_reason_that_could_not_be_read_is_read_again(tmp_path: Path) -> None:
    runs = _FailedRuns(failures=1)
    feed, out = _feed(tmp_path, runs=runs)

    feed.runs()
    assert _kinds(out, "runs")[-1]["runs"][0]["reason"] == ""
    feed.runs()

    assert _kinds(out, "runs")[-1]["runs"][0]["reason"] == "ConnectionError: the API timed out"
    assert runs.asked == 2


def test_a_reason_is_one_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    import phlo.runs.why as why

    monkeypatch.setattr(journal, "resolve_run", lambda root, run_id: object())
    monkeypatch.setattr(
        why,
        "explain",
        lambda root, summary, _: SimpleNamespace(
            cause=["ValueError: bad row\n  at line 3\n\tin orders"], headline="failed"
        ),
    )

    assert RunsSource(tmp_path).reason("run-9") == "ValueError: bad row at line 3 in orders"


def test_an_asset_with_several_neighbours_lists_them_on_one_line() -> None:
    from phlo.monitor.feed import _asset

    row = _asset(
        {"key": ["orders"], "dependencies": [["raw", "orders"], ["raw", "items"]]},
        {"orders": ["daily", "weekly"]},
    )

    assert {"label": "reads", "value": "raw/orders, raw/items"} in row["facts"]
    assert {"label": "read by", "value": "daily, weekly"} in row["facts"]
