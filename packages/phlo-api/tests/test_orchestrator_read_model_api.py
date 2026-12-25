"""Observatory routes on an orchestrator that declares a read model (no Dagster GraphQL)."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
import test_v1_api
from phlo.capabilities.orchestrator_reads import (
    ALL_FEATURES,
    OrchestratorActionRefused,
    OrchestratorAsset,
    OrchestratorCheck,
    OrchestratorCheckExecution,
    OrchestratorJob,
    OrchestratorMaterialization,
    OrchestratorRun,
    OrchestratorRunEvent,
    OrchestratorRunPage,
    OrchestratorSchedule,
    OrchestratorStepLog,
    RunStatus,
)

from phlo_api import orchestrator_reads
from phlo_api.api import (
    operation_controls,
    v1_asset_insights,
    v1_assets,
    v1_branch_workflows,
    v1_jobs,
)
from phlo_api.observatory_api import run_action_contract

client = test_v1_api.client

LOCATION = "production_jobs"
WHEN = datetime(2026, 12, 17, 4, 13, tzinfo=UTC)
RUN_ID = "phlo_orders~manual__1"


def _run(status: RunStatus = "SUCCESS", **changes: Any) -> OrchestratorRun:
    run = OrchestratorRun(
        run_id=RUN_ID,
        job_id="phlo_orders",
        status=status,
        created_at=WHEN,
        location=LOCATION,
        started_at=WHEN,
        ended_at=WHEN if status in {"SUCCESS", "FAILURE", "CANCELED"} else None,
        assets=(("orders",),),
        tags={"phlo/ref": "main", "environment": "prod"},
    )
    return replace(run, **changes)


class FakeReadModel:
    """An orchestrator that serves one partitioned asset, one job and one schedule."""

    features = ALL_FEATURES

    def __init__(self) -> None:
        self.run = _run()
        self.schedule_running = True
        self.launched: list[dict[str, Any]] = []
        self.refuse_launch = False

    async def locations(self) -> set[str]:
        return {LOCATION}

    async def list_assets(self) -> list[OrchestratorAsset]:
        return [
            OrchestratorAsset(
                key=("orders",),
                description="Orders",
                group="sales",
                kinds=("dlt",),
                metadata={"phlo/relation": "raw.orders"},
                job_ids=("phlo_orders",),
                checks=(OrchestratorCheck(name="contract", description="Contract"),),
                partition_kind="daily",
                freshness_fail_seconds=86400,
            )
        ]

    async def list_materializations(self, asset_keys, *, limit_per_asset):
        if limit_per_asset < 1:
            return []
        return [
            OrchestratorMaterialization(
                asset_key=("orders",),
                run_id=RUN_ID,
                timestamp=WHEN,
                run=self.run,
                partition="2026-12-16",
                metadata={"rows_inserted": 2},
            )
        ]

    async def list_runs(self, *, limit, cursor=None, job_id=None, statuses=None):
        return OrchestratorRunPage(runs=[self.run])

    async def get_run(self, run_id):
        return self.run if run_id == RUN_ID else None

    async def run_events(self, run_id):
        return [
            OrchestratorRunEvent(event_type="RUN_START", message="Run started.", timestamp=WHEN),
            OrchestratorRunEvent(
                event_type="STEP_SUCCESS",
                message="materialize succeeded.",
                timestamp=WHEN,
                step_key="materialize",
                level="INFO",
            ),
        ]

    async def run_logs(self, run_id):
        return [OrchestratorStepLog(step_key="materialize", text="loaded 2 rows")]

    async def list_jobs(self):
        return [OrchestratorJob(job_id="phlo_orders", assets=(("orders",),), description="Orders")]

    async def list_schedules(self):
        return [
            OrchestratorSchedule(
                schedule_id="phlo_orders", job_id="phlo_orders", running=self.schedule_running
            )
        ]

    async def list_check_executions(self, asset_key, *, limit):
        return [
            OrchestratorCheckExecution(
                asset_key=asset_key,
                check_name="contract",
                run_id=RUN_ID,
                timestamp=WHEN,
                status="SUCCEEDED",
                run=self.run,
                passed=True,
                severity="ERROR",
            )
        ]

    async def list_partitions(self, asset_key):
        return ["2026-12-16", "2026-12-15", "2026-12-14"]

    async def launch(self, job_id, *, assets=(), partition=None, tags=None):
        if self.refuse_launch:
            raise OrchestratorActionRefused("phlo_orders is paused.")
        self.launched.append({"job_id": job_id, "partition": partition, "tags": dict(tags or {})})
        return _run("QUEUED", run_id="phlo_orders~manual__2")

    async def retry(self, run_id, *, tags=None):
        self.run = replace(self.run, status="QUEUED")
        return self.run

    async def cancel(self, run_id, *, reason=None):
        self.run = replace(self.run, status="CANCELED")
        return self.run

    async def set_schedule_running(self, schedule_id, running):
        self.schedule_running = running
        return (await self.list_schedules())[0]


@pytest.fixture
def airflowish(client, monkeypatch, tmp_path):
    http, *_ = client
    model = FakeReadModel()
    for module in (v1_assets, v1_jobs, v1_asset_insights, v1_branch_workflows):
        monkeypatch.setattr(module, "active_read_model", lambda: model)

    async def no_graphql(*args, **kwargs):
        raise AssertionError("a read-model orchestrator must not be asked for Dagster GraphQL")

    monkeypatch.setattr(v1_assets, "_graphql", no_graphql)
    monkeypatch.setattr(v1_jobs, "_graphql", no_graphql)
    for name in ("SINGLE_REPLICA", "SINGLE_PROCESS", "REF_TAG_CONTRACT"):
        monkeypatch.setenv(f"PHLO_V1_ACTIONS_{name}", "1")
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv("PHLO_OPERATIONS_JOURNAL_DIR", str(tmp_path / "journal"))
    monkeypatch.setattr(
        operation_controls,
        "require_scope",
        lambda *_: {"subject": "alice", "scopes": ["lakehouse:operate"]},
    )
    monkeypatch.setattr(operation_controls, "enforce_rate_limit", lambda *_: None)
    monkeypatch.setattr(run_action_contract, "require_idempotency_key", lambda key: key)
    return http, model


def test_jobs_runs_and_schedules_read_through_the_model(airflowish):
    http, _ = airflowish
    jobs = http.get("/api/v1/jobs?env=prod")
    assert jobs.status_code == 200, jobs.text
    assert [item["id"] for item in jobs.json()["items"]] == ["phlo_orders"]
    runs = http.get("/api/v1/runs?env=prod")
    assert runs.status_code == 200, runs.text
    [row] = runs.json()["items"]
    assert row["run_id"] == RUN_ID
    assert row["selected_assets"] == [["orders"]]
    detail = http.get(f"/api/v1/runs/{RUN_ID}?env=prod")
    assert detail.status_code == 200, detail.text
    logs = http.get(f"/api/v1/runs/{RUN_ID}/logs?env=prod")
    assert logs.status_code == 200, logs.text
    body = logs.json()
    assert [item["event_type"] for item in body["items"]] == ["RUN_START", "STEP_SUCCESS"]
    assert body["captured_logs"][0]["stdout"] == "loaded 2 rows"
    schedules = http.get("/api/v1/schedules?env=prod")
    assert schedules.status_code == 200, schedules.text
    assert schedules.json()["items"][0]["status"] == "RUNNING"


def test_assets_partitions_and_checks_read_through_the_model(airflowish):
    http, _ = airflowish
    partitions = http.get("/api/v1/assets/orders/partitions?env=prod&limit=2")
    assert partitions.status_code == 200, partitions.text
    page = partitions.json()
    assert [item["partition_key"] for item in page["items"]] == ["2026-12-16", "2026-12-15"]
    assert page["next_cursor"]
    following = http.get(
        f"/api/v1/assets/orders/partitions?env=prod&limit=2&cursor={page['next_cursor']}"
    )
    assert [item["partition_key"] for item in following.json()["items"]] == ["2026-12-14"]
    checks = http.get("/api/v1/assets/orders/checks?env=prod")
    assert checks.status_code == 200, checks.text
    assert checks.json()["executions"][0]["check_name"] == "contract"
    runs = http.get("/api/v1/assets/orders/runs?env=prod")
    assert runs.status_code == 200, runs.text
    assert runs.json()["items"][0]["run_id"] == RUN_ID


def test_actions_go_to_the_model(airflowish):
    http, model = airflowish
    launched = http.post(
        "/api/v1/jobs/phlo_orders/launch?env=prod",
        json={"idempotency_key": "launch-1", "dry_run": False, "confirmed": True},
    )
    assert launched.status_code == 200, launched.text
    assert launched.json()["result"]["run_id"] == "phlo_orders~manual__2"
    assert model.launched[0]["tags"]["phlo/ref"] == "main"
    paused = http.post(
        "/api/v1/schedules/phlo_orders/pause?env=prod",
        json={"idempotency_key": "pause-1", "expected_status": "RUNNING", "confirmed": True},
    )
    assert paused.status_code == 200, paused.text
    assert model.schedule_running is False
    for status in ("QUEUED", "STARTED"):
        model.run = _run(status)
        cancelled = http.post(
            f"/api/v1/runs/{RUN_ID}/cancel?env=prod",
            json={
                "idempotency_key": f"cancel-{status}",
                "expected_status": status,
                "dry_run": False,
                "confirmed": True,
            },
        )
        assert cancelled.status_code == 200, cancelled.text
        assert model.run.status == "CANCELED"
    model.run = _run("FAILURE")
    retried = http.post(
        f"/api/v1/runs/{RUN_ID}/retry?env=prod",
        json={
            "idempotency_key": "retry-1",
            "expected_status": "FAILURE",
            "dry_run": False,
            "confirmed": True,
        },
    )
    assert retried.status_code == 200, retried.text
    assert model.run.status == "QUEUED"


def test_a_job_says_which_days_it_can_run_for(airflowish, monkeypatch):
    http, model = airflowish
    path = "/api/v1/jobs/phlo_orders/partitions?env=prod"
    listed = http.get(path).json()
    assert (listed["keys"][-1], listed["default_key"]) == ("2026-12-14", "2026-12-16")
    launch = {"idempotency_key": "day", "dry_run": False, "confirmed": True}
    refused = http.post(
        "/api/v1/jobs/phlo_orders/launch?env=prod", json={**launch, "partition_key": "yesterday"}
    )
    assert (refused.status_code, model.launched) == (422, [])
    started = http.post(
        "/api/v1/jobs/phlo_orders/launch?env=prod", json={**launch, "idempotency_key": "newest"}
    )
    assert started.status_code == 200, started.text

    async def not_listed(asset_key):
        raise OrchestratorActionRefused("Partitions of kind 'static' are not listed.")

    monkeypatch.setattr(model, "list_partitions", not_listed)
    assert http.get(path).json()["keys"] is None


def test_an_asset_several_jobs_can_run_uses_the_first_of_them(airflowish, monkeypatch):
    http, model = airflowish
    [orders] = asyncio.run(model.list_assets())
    [job] = asyncio.run(model.list_jobs())

    async def assets():
        return [replace(orders, job_ids=("phlo_orders", "nightly"))]

    async def jobs():
        return [replace(job, job_id="nightly"), job]

    async def main_branch(name):
        return {"name": name, "type": "BRANCH", "hash": "h1"}

    monkeypatch.setattr(v1_branch_workflows, "_reference", main_branch)
    monkeypatch.setattr(model, "list_assets", assets)
    monkeypatch.setattr(model, "list_jobs", jobs)
    estimate = http.get("/api/v1/assets/orders/materialization-estimate?env=prod&mode=latest")
    assert estimate.status_code == 200, estimate.text
    assert estimate.json()["job_name"] == "phlo_orders"


def test_a_table_store_without_branches_launches_on_its_live_tables(airflowish, monkeypatch):
    http, model = airflowish

    async def no_nessie(*_args, **_kwargs):
        raise AssertionError("a project without branches has no Nessie to ask")

    monkeypatch.setattr(v1_branch_workflows, "_nessie", no_nessie)
    monkeypatch.setattr(
        v1_branch_workflows,
        "resolve_capability",
        lambda _kind: SimpleNamespace(support=SimpleNamespace(supports_refs=False)),
    )
    assert http.get("/api/v1/branches/refs?env=prod").json()["items"] == []
    path = "/api/v1/assets/orders/materialization-estimate?env=prod&mode="
    estimate = http.get(f"{path}latest")
    assert estimate.status_code == 200, estimate.text
    assert (estimate.json()["nessie_ref"], estimate.json()["ref_hash"]) == ("main", None)
    launched = http.post(
        "/api/v1/assets/orders/materialize?env=prod",
        json={
            "idempotency_key": "no-branches",
            "mode": "latest",
            "plan_hash": estimate.json()["plan_hash"],
            "dry_run": False,
            "confirmed": True,
        },
    )
    assert launched.status_code == 200, launched.text
    assert "phlo/ref_hash" not in model.launched[0]["tags"]
    # Nothing isolates these writes, so they are refused rather than sent to the live tables.
    assert http.get(f"{path}latest&write_ref=prod-work").status_code == 422
    assert http.get(f"{path}full").status_code == 403


def test_refusals_leave_the_action_free_to_retry(airflowish):
    """A refusal starts nothing, so it must not block later actions on the same target."""
    http, model = airflowish
    model.refuse_launch = True
    request = {"dry_run": False, "confirmed": True}
    refused = http.post(
        "/api/v1/jobs/phlo_orders/launch?env=prod", json={"idempotency_key": "a", **request}
    )
    assert refused.status_code == 409, refused.text
    assert "paused" in refused.text
    model.refuse_launch = False
    accepted = http.post(
        "/api/v1/jobs/phlo_orders/launch?env=prod", json={"idempotency_key": "b", **request}
    )
    assert accepted.status_code == 200, accepted.text
    # A run whose state does not allow the action is refused the same way.
    wrong_state = {
        "expected_status": "SUCCESS",
        "dry_run": False,
        "confirmed": True,
    }
    first = http.post(
        f"/api/v1/runs/{RUN_ID}/retry?env=prod", json={"idempotency_key": "r1", **wrong_state}
    )
    assert first.status_code == 409, first.text
    model.run = _run("FAILURE")
    second = http.post(
        f"/api/v1/runs/{RUN_ID}/retry?env=prod",
        json={**wrong_state, "idempotency_key": "r2", "expected_status": "FAILURE"},
    )
    assert second.status_code == 200, second.text


def test_a_source_loaded_day_by_day_says_when_and_how_many_rows(airflowish, monkeypatch):
    monkeypatch.setattr(
        v1_assets,
        "_iceberg_asset_metadata",
        lambda *_: {"row_count": 2, "size_bytes": 10, "freshness_observed_at": WHEN},
    )
    http, model = airflowish

    async def loads():
        [orders] = await FakeReadModel.list_assets(model)
        return [replace(orders, tags={"asset_type": "ingestion"})]

    model.list_assets = loads
    answer = http.get("/api/v1/sources?env=prod")
    assert answer.status_code == 200, answer.text
    [orders] = answer.json()["items"]
    # One day of a table is not the whole of it, so the table itself says when it changed.
    assert orders["last_materialization_at"] is None
    assert datetime.fromisoformat(orders["freshness_observed_at"]) == WHEN
    assert orders["freshness_status"] in {"fresh", "stale"}
    rows = v1_assets._asset_write_counts(
        orchestrator_reads.asset_node(
            asyncio.run(FakeReadModel.list_assets(model))[0],
            asyncio.run(model.list_materializations(None, limit_per_asset=5)),
            LOCATION,
        ),
        "main",
    )
    assert [(row.run_id, row.rows_inserted) for row in rows] == [(RUN_ID, 2)]


def test_a_partition_that_is_not_there_is_refused(airflowish):
    http, model = airflowish

    def check(day: str, dry_run: bool = True):
        return http.post(
            "/api/v1/assets/orders/materialize?env=prod",
            json={
                "idempotency_key": f"check-{day}-{dry_run}",
                "job_name": "phlo_orders",
                "dry_run": dry_run,
                "partition_key": day,
            },
        )

    assert check("2026-12-16").status_code == 200
    for dry_run in (True, False):
        refused = check("1999-01-01", dry_run)
        assert refused.status_code == 422, refused.text
        assert "no partition 1999-01-01" in refused.text
    assert model.launched == []
