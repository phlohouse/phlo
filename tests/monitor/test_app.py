"""The monitor app, driven with Textual's pilot against fake sources."""

from __future__ import annotations

import asyncio
import io
import subprocess
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from rich.console import Console
from textual.widgets import DataTable, RichLog, Static

from phlo.monitor.app import ConfirmScreen, MonitorApp, MonitorSources, TextScreen
from phlo.monitor.lakehouse import ApiError
from phlo.monitor.runs import RunsSnapshot, RunsSource
from phlo.monitor.services import ServiceMonitor
from phlo.runs.journal import RunSummary
from phlo.runs.now import Running, Unusual
from tests.monitor.fakes import FakeRuntime, detail

ASSETS = [
    {
        "id": "dlt_events",
        "key": ["dlt_events"],
        "description": "Raw events",
        "group_name": "ingest",
        "layer": "bronze",
        "compute_kind": "dlt",
        "last_materialization_at": "2026-12-17T14:50:00Z",
        "last_run_id": "abcdef1234",
        "freshness_status": "fresh",
        "freshness_sla_seconds": 3600,
        "row_count": 12345,
        "size_bytes": 4096,
        "dependencies": [],
        "owner": "data",
    },
    {
        "id": "events_daily",
        "key": ["events_daily"],
        "group_name": "marts",
        "freshness_status": "stale",
        "freshness_reason": "no_observation",
        "dependencies": [["dlt_events"]],
    },
]


class FakeApi:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []
        self.fail: str | None = None
        self.assets_now = [dict(asset) for asset in ASSETS]

    def _check(self) -> None:
        if self.fail:
            raise ApiError(self.fail)

    def assets(self) -> list[dict[str, Any]]:
        self._check()
        return self.assets_now

    def jobs(self) -> list[dict[str, Any]]:
        return [
            {"id": "daily", "description": "Every day", "owners": ["data"], "selected_assets": [["dlt_events"], ["events_daily"]]},
            {"id": "adhoc", "selected_assets": []},
        ]

    def schedules(self) -> list[dict[str, Any]]:
        return [{"id": "daily_schedule", "job_id": "daily", "status": "RUNNING"}]

    def runs(self) -> list[dict[str, Any]]:
        return [
            {"run_id": "run-ok", "job_id": "daily", "status": "SUCCESS", "created_at": "2026-12-17T14:50:00Z", "duration_seconds": 42},
            {"run_id": "run-bad", "job_id": "daily", "status": "FAILURE", "created_at": "2026-12-17T13:50:00Z", "duration_seconds": None},
        ]

    def materialize_plan(self, asset_id: str) -> dict[str, Any]:
        self.calls.append(("plan", asset_id))
        return {
            "plan_hash": "h",
            "job_name": "daily",
            "selected_assets": [asset_id],
            "partition_keys": ["2026-12-17"],
            "nessie_ref": "main",
            "estimated_rows": 10,
            "estimated_duration_seconds": 30,
        }

    def materialize(self, asset_id: str, plan: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(("materialize", asset_id, plan["plan_hash"]))
        return {"result": {"run_ids": ["newrun123456"]}}

    def launch_plan(self, job_id: str) -> dict[str, Any]:
        self.calls.append(("launch_plan", job_id))
        return {}

    def launch(self, job_id: str) -> dict[str, Any]:
        self.calls.append(("launch", job_id))
        return {"result": {"run_id": "launched1234"}}

    def set_schedule(self, schedule_id: str, *, running: bool) -> dict[str, Any]:
        self.calls.append(("schedule", schedule_id, running))
        return {}

    def run_action_plan(self, run_id: str, action: str, status: str) -> dict[str, Any]:
        self.calls.append(("run_plan", run_id, action, status))
        return {"result": {"message": "validated"}}

    def run_action(self, run_id: str, action: str, status: str) -> dict[str, Any]:
        self.calls.append(("run", run_id, action, status))
        return {}

    def close(self) -> None:
        pass


def _minutes_ago(minutes: float) -> str:
    moment = datetime.now(UTC) - timedelta(minutes=minutes)
    return moment.isoformat(timespec="seconds").replace("+00:00", "Z")


class FakeRuns(RunsSource):
    def __init__(self) -> None:
        super().__init__(None)
        self.runs = [
            RunSummary(run_id="run-live", started_at=_minutes_ago(1), assets=["dlt_events"]),
            RunSummary(run_id="run-bad", started_at=_minutes_ago(2), ended_at=_minutes_ago(1.5), assets=["events_daily"], failed=True, finished=True),
            RunSummary(run_id="run-ok", started_at=_minutes_ago(10), ended_at=_minutes_ago(9), assets=["dlt_events"], finished=True),
        ]

    def sample(self, now=None, *, with_view: bool = True) -> RunsSnapshot:
        return RunsSnapshot(
            runs=list(self.runs),
            now={"run-live": Running("run-live", "dlt_events", None, "extract", 5000.0, "usually 2s", True)},
            unusual=[Unusual("2026-12-17T14:58:30Z", "overdue", "events_daily", "did not run at 14:00")],
        )

    def tree_lines(self, run_id: str, *, verbose: bool = False) -> list[str]:
        return [f"\x1b[1mrun {run_id}\x1b[0m", "└─ dlt_events ok"]

    def why_lines(self, run_id: str) -> list[str]:
        return [f"why {run_id}"]


def _sources(runtime: FakeRuntime | None = None, api: FakeApi | None = None) -> MonitorSources:
    runtime = runtime or FakeRuntime([detail("trino"), detail("postgres", health="healthy", ports=("5432->5432/tcp",)), detail("minio-setup", status="exited")])
    restarted: list[str] = []

    def restart(service: str) -> subprocess.CompletedProcess[str]:
        restarted.append(service)
        return subprocess.CompletedProcess([], 0 if service != "postgres" else 1, stdout="", stderr="boom")

    sources = MonitorSources(
        project="fresh",
        services=ServiceMonitor(runtime, "fresh", capacity=runtime.runtime_capacity),
        runs=FakeRuns(),
        api=api or FakeApi(),  # type: ignore[arg-type]
        restart=restart,
        service_output=lambda container: [f"{container} says hi"],
    )
    sources.restarted = restarted  # type: ignore[attr-defined]
    return sources


def _text(app: MonitorApp, selector: str) -> str:
    console = Console(width=200, record=True, file=io.StringIO())
    console.print(app.query_one(selector, Static).content)
    return console.export_text()


def _events(app: MonitorApp) -> str:
    return "\n".join(str(line.text) for line in app.query_one("#events", RichLog).lines)


async def _settle(pilot, app: MonitorApp) -> None:
    for _ in range(20):
        await pilot.pause(0.05)
        if not app._busy and not any(w.is_running for w in app.workers):
            return


def _run(test) -> None:
    asyncio.run(test())


def test_services_tab_ranks_services_and_shows_the_selected_one() -> None:
    async def test() -> None:
        sources = _sources()
        app = MonitorApp(sources, env="dev")
        async with app.run_test(size=(160, 45)) as pilot:
            await _settle(pilot, app)
            app.refresh_services()
            await _settle(pilot, app)
            table = app.query_one("#table-services", DataTable)
            assert table.row_count == 3
            assert "CPU" in _text(app, "#tile-cpu") and "MEMORY" in _text(app, "#tile-memory")
            assert "NETWORK" in _text(app, "#tile-network") and "DISK" in _text(app, "#tile-disk")
            assert "CPU · BY SERVICE" in _text(app, "#bars")
            header = _text(app, "#header")
            assert "fresh" in header and "env dev" in header and "1 services 3" in header
            assert "1 RUN FAILED" in header
            detail_text = _text(app, "#detail-services")
            assert "CPU" in detail_text and "now" in detail_text
            await pilot.press("s")
            assert app.sort_key == "memory"
            # Equal usage keeps names in order, with finished services last.
            assert "5432->5432/tcp" in _text(app, "#detail-services")
            await pilot.press("l")
            await _settle(pilot, app)
            assert isinstance(app.screen, TextScreen)
            await pilot.press("escape")
            await pilot.press("r")
            assert isinstance(app.screen, ConfirmScreen)
            await pilot.press("y")
            await _settle(pilot, app)
            assert sources.restarted == ["postgres"]  # type: ignore[attr-defined]
            assert "restart of postgres failed: boom" in _events(app)
            await pilot.press("slash")
            await pilot.press(*"trino", "enter")
            assert table.row_count == 1
            await pilot.press("question_mark")
            assert isinstance(app.screen, TextScreen)
            await pilot.press("escape")

    _run(test)


def test_service_changes_are_events_and_trouble_is_the_title() -> None:
    async def test() -> None:
        runtime = FakeRuntime([detail("trino"), detail("nessie")])
        app = MonitorApp(_sources(runtime), env="dev")
        async with app.run_test(size=(160, 45)) as pilot:
            await _settle(pilot, app)
            runtime.details = [detail("trino", status="exited", exit_code=137), detail("nessie")]
            app.refresh_services()
            await _settle(pilot, app)
            assert "trino went down (exit 137)" in _events(app)
            assert "1 SERVICE DOWN" in _text(app, "#header")

    _run(test)


def test_assets_tab_materializes_the_shown_plan() -> None:
    async def test() -> None:
        api = FakeApi()
        app = MonitorApp(_sources(api=api), env="dev")
        async with app.run_test(size=(160, 45)) as pilot:
            await _settle(pilot, app)
            await pilot.press("2")
            assert app.tab == "assets"
            assert app.query_one("#table-assets", DataTable).row_count == 2
            detail_text = _text(app, "#detail-assets")
            assert "Raw events" in detail_text and "read by" in detail_text and "12,345" in detail_text
            await pilot.press("m")
            await _settle(pilot, app)
            assert isinstance(app.screen, ConfirmScreen)
            await pilot.press("n")
            assert api.calls == [("plan", "dlt_events")]
            await pilot.press("m")
            await _settle(pilot, app)
            await pilot.press("y")
            await _settle(pilot, app)
            assert ("materialize", "dlt_events", "h") in api.calls
            assert "materialize dlt_events started: run newrun12" in _events(app)
            await pilot.press("down")
            assert "no observation" in _text(app, "#detail-assets")
            api.assets_now[0]["freshness_status"] = "stale"
            app.refresh_lakehouse()
            await _settle(pilot, app)
            assert "dlt_events went stale" in _events(app)
            api.fail = "phlo-api did not answer"
            app.refresh_lakehouse()
            await _settle(pilot, app)
            assert "phlo-api did not answer" in _text(app, "#detail-assets")
            assert "2 assets -" in _text(app, "#header")
            api.fail = None
            app.refresh_lakehouse()
            await _settle(pilot, app)
            assert "phlo-api is answering again" in _events(app)

    _run(test)


def test_pipelines_tab_launches_and_pauses() -> None:
    async def test() -> None:
        api = FakeApi()
        app = MonitorApp(_sources(api=api), env="dev")
        async with app.run_test(size=(160, 45)) as pilot:
            await _settle(pilot, app)
            await pilot.press("3")
            table = app.query_one("#table-pipelines", DataTable)
            assert table.row_count == 2
            await pilot.press("down")
            detail_text = _text(app, "#detail-pipelines")
            assert "daily_schedule" in detail_text and "RECENT RUNS" in detail_text
            await pilot.press("L")
            await _settle(pilot, app)
            await pilot.press("y")
            await _settle(pilot, app)
            assert ("launch", "daily") in api.calls
            assert "launched daily: run launched" in _events(app)
            await pilot.press("p")
            await pilot.press("y")
            await _settle(pilot, app)
            assert ("schedule", "daily_schedule", False) in api.calls
            await pilot.press("up")
            await pilot.press("p")
            assert not isinstance(app.screen, ConfirmScreen)

    _run(test)


def test_runs_tab_shows_trees_why_and_orchestrator_actions() -> None:
    async def test() -> None:
        api = FakeApi()
        app = MonitorApp(_sources(api=api), env="dev")
        async with app.run_test(size=(160, 45)) as pilot:
            await _settle(pilot, app)
            assert "events_daily: did not run at 14:00" in _events(app)
            await pilot.press("4")
            await _settle(pilot, app)
            table = app.query_one("#table-runs", DataTable)
            assert table.row_count == 3
            assert "RUNS" in _text(app, "#tile-runs") and "1 working" in _text(app, "#tile-runs")
            assert "run run-live" in _text(app, "#detail-runs")
            await pilot.press("enter")
            await _settle(pilot, app)
            assert isinstance(app.screen, TextScreen)
            await pilot.press("escape")
            await pilot.press("down")
            await _settle(pilot, app)
            await pilot.press("w")
            await _settle(pilot, app)
            assert isinstance(app.screen, TextScreen)
            await pilot.press("escape")
            await pilot.press("R")
            await _settle(pilot, app)
            await pilot.press("y")
            await _settle(pilot, app)
            assert ("run", "run-bad", "retry", "FAILURE") in api.calls
            await pilot.press("up")
            await pilot.press("c")
            await _settle(pilot, app)
            assert not isinstance(app.screen, ConfirmScreen)
            runs = app.sources.runs
            runs.runs[0] = RunSummary(run_id="run-live", started_at=_minutes_ago(1), assets=["dlt_events"], failed=True, finished=True)  # type: ignore[attr-defined]
            app.refresh_runs()
            await _settle(pilot, app)
            assert "run run-live failed: dlt_events" in _events(app)

    _run(test)


def test_missing_sources_are_named_not_guessed() -> None:
    async def test() -> None:
        sources = MonitorSources(
            project="fresh",
            services=None,
            runs=RunsSource(None),
            api=None,
            api_note="This stack has no phlo-api, so assets and pipelines cannot be read.",
            services_note="No container runtime, so services are not shown.",
        )
        app = MonitorApp(sources, env=None)
        async with app.run_test(size=(160, 45)) as pilot:
            await _settle(pilot, app)
            events = _events(app)
            assert "no phlo-api" in events and "No container runtime" in events
            assert "This is not a phlo project." in _text(app, "#detail-runs")
            await pilot.press("2")
            assert "no phlo-api" in _text(app, "#detail-assets")
            await pilot.press("4", "c")
            assert not isinstance(app.screen, ConfirmScreen)

    _run(test)


@pytest.mark.parametrize("width", [80, 200])
def test_layout_fits_narrow_and_wide_terminals(width: int) -> None:
    async def test() -> None:
        app = MonitorApp(_sources(), env="dev")
        async with app.run_test(size=(width, 30)) as pilot:
            await _settle(pilot, app)
            assert "SERVICES" in _text(app, "#header")

    _run(test)
