"""Runs grouped by cause, over an orchestrator that declares a read model."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import test_orchestrator_read_model_api as model_api
from phlo.capabilities.orchestrator_reads import OrchestratorAsset, OrchestratorRunPage
from phlo.runs import journal

from phlo_api import activity
from phlo_api.api import v1_activity_logs
from phlo_api.kept import Kept
from phlo_api.run_history import RunHistory

client = model_api.client
airflowish = model_api.airflowish

NOW = datetime.now(UTC).replace(microsecond=0)
DOWN = "HTTPConnectionPool(host='shop-db', port=5432): Max retries exceeded with url: /{}"


def _stamp(at: datetime) -> str:
    return at.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _failure(run_id: str, asset: str, at: datetime, message: str) -> list[bytes]:
    """What the journal holds of a run that failed on one table, with a line it logged."""
    error = {"message": message, "exception_type": "ConnectionError"}

    def event(name: str, **more: Any) -> bytes:
        return json.dumps(
            {
                "event_id": f"{run_id}-{name}",
                "event": name,
                "outcome": "failure",
                "severity": "error",
                "started_at": _stamp(at),
                "observed_at": _stamp(at),
                "duration_ms": 900,
                "attributes": {},
                "error": error,
                "correlation": {"run_id": run_id, "span_id": name, "asset_key": asset},
                **more,
            }
        ).encode()

    return [
        event(
            "application.log",
            outcome="success",
            severity="info",
            duration_ms=None,
            error=None,
            attributes={"message": f"asking shop-db for {asset}", "level": "info"},
        ),
        event("pipeline.step"),
        event("pipeline.run"),
    ]


class Lakehouse:
    """Six tables in two teams. Every run is one the orchestrator placed in ``prod``."""

    def __init__(self, model: Any, root: Any) -> None:
        self.runs: list[Any] = []
        self.root = root
        model.list_assets = self.list_assets
        model.list_runs = self.list_runs
        model.get_run = self.get_run
        self.retried: list[str] = []
        model.retry = self.retry

    async def list_assets(self) -> list[OrchestratorAsset]:
        return [
            OrchestratorAsset(
                key=(f"{team}_{number}",),
                group=team,
                metadata={"phlo/relation": f"raw.{team}_{number}"},
                job_ids=("phlo_orders",),
            )
            for team in ("shop", "finance")
            for number in range(3)
        ]

    async def list_runs(self, *, limit, cursor=None, job_id=None, statuses=None):
        newest = sorted(self.runs, key=lambda run: run.created_at, reverse=True)
        return OrchestratorRunPage(runs=newest)

    async def get_run(self, run_id):
        return next((run for run in self.runs if run.run_id == run_id), None)

    async def retry(self, run_id, **_):
        self.retried.append(run_id)
        run = await self.get_run(run_id)
        again = replace(
            run, run_id=f"{run_id}-again", status="QUEUED", created_at=NOW, ended_at=None
        )
        self.runs.append(again)
        return again

    def ran(self, run_id: str, asset: str, minutes_ago: float, *, failed: str = "") -> None:
        at = NOW - timedelta(minutes=minutes_ago)
        self.runs.append(
            model_api._run(
                "FAILURE" if failed else "SUCCESS",
                run_id=run_id,
                created_at=at,
                started_at=at,
                ended_at=at + timedelta(seconds=1),
                assets=((asset,),),
            )
        )
        if failed:
            drain = journal.RunJournalDrain(self.root, session=run_id)
            drain.emit_raw(_failure(run_id, asset, at, failed))
            drain.close()


@pytest.fixture
def lakehouse(airflowish, tmp_path):
    http, model = airflowish
    (tmp_path / ".phlo").mkdir(exist_ok=True)
    activity.forget()
    v1_activity_logs._views.forget()
    yield http, Lakehouse(model, journal.journal_root(tmp_path))
    activity.forget()
    v1_activity_logs._views.forget()


def _get(http: Any, path: str) -> Any:
    response = http.get(f"/api/v1/{path}{'&' if '?' in path else '?'}env=prod")
    assert response.status_code == 200, response.text
    return response.json()


def test_one_source_that_is_down_is_one_reason(lakehouse) -> None:
    http, house = lakehouse
    for number in range(3):
        house.ran(f"s{number}", f"shop_{number}", 30, failed=DOWN.format(number))
    house.ran("f0", "finance_0", 25, failed=DOWN.format("finance"))
    house.ran("f1", "finance_1", 20, failed="column clicks is missing")
    house.ran("f2", "finance_2", 20)
    found = _get(http, "run-activity")
    assert found["runs"]["failed"] == 5
    assert found["runs"]["worked"] == 1
    assert [(r["title"], r["run_count"], r["stopped_count"]) for r in found["reasons"]] == [
        ("shop-db did not answer", 4, 4),
        ("The column clicks is missing", 1, 1),
    ]
    assert found["reasons"][0]["teams"] == [
        {"team": "shop", "count": 3},
        {"team": "finance", "count": 1},
    ]
    assert found["tables"]["stopped"] == 5
    assert found["complete"] is True


def test_a_table_that_loaded_since_is_not_held_up_any_more(lakehouse) -> None:
    http, house = lakehouse
    house.ran("s0", "shop_0", 30, failed=DOWN.format("0"))
    house.ran("s1", "shop_1", 30, failed=DOWN.format("1"))
    house.ran("s0-later", "shop_0", 10)
    [reason] = _get(http, "run-activity")["reasons"]
    assert (reason["stopped_count"], reason["recovered_count"]) == (1, 1)
    assert reason["never_loaded_count"] == 1
    detail = _get(http, f"run-activity/reasons/{reason['id']}")
    assert {table["asset_id"]: table["state"] for table in detail["tables"]} == {
        "shop_0": "recovered",
        "shop_1": "failed",
    }
    assert detail["retry_run_ids"] == ["s1"]


def test_running_them_all_again_says_what_happened_to_each(lakehouse) -> None:
    http, house = lakehouse
    house.ran("s0", "shop_0", 30, failed=DOWN.format("0"))
    house.ran("s1", "shop_1", 30, failed=DOWN.format("1"))
    [reason] = _get(http, "run-activity")["reasons"]
    url = f"/api/v1/run-activity/reasons/{reason['id']}/retry?env=prod"
    body = {"idempotency_key": "k" * 200, "run_ids": ["s0", "s1", "s0", "gone"]}
    assert http.post(url, json=body).status_code == 422
    done = http.post(url, json={**body, "confirmed": True})
    assert done.status_code == 200, done.text
    items = {item["run_id"]: item for item in done.json()["items"]}
    assert house.retried == ["s0", "s1"]
    assert items["s0"]["new_run_id"] == "s0-again"
    assert items["gone"]["new_run_id"] is None and items["gone"]["problem"]
    activity.forget()
    [after] = _get(http, "run-activity")["reasons"]
    assert (after["stopped_count"], after["retrying_count"]) == (2, 2)
    assert after["never_loaded_count"] == 2
    assert _get(http, f"run-activity/reasons/{reason['id']}")["retry_run_ids"] == []


def test_a_run_tells_its_story_and_its_lines(lakehouse) -> None:
    http, house = lakehouse
    house.ran("s0", "shop_0", 30, failed=DOWN.format("0"))
    story = _get(http, "runs/s0/story")
    assert story["reason"]["title"] == "shop-db did not answer"
    assert story["recorded"] is True
    lines = _get(http, "runs/s0/lines")
    assert lines["items"][0]["text"] == "asking shop-db for shop_0"
    assert lines["first_error"] == next(
        line["number"] for line in lines["items"] if line["level"] == "error"
    )
    problems = _get(http, "runs/s0/lines?level=problems")
    assert {line["level"] for line in problems["items"]} == {"error"}
    # Numbers are places in the whole log, whatever is left out.
    assert problems["items"][0]["number"] == lines["first_error"]
    assert _get(http, "runs/s0/lines?q=asking")["matching"] == 1


def test_lines_that_say_the_same_thing_are_counted(lakehouse) -> None:
    http, house = lakehouse
    for number in range(3):
        house.ran(f"s{number}", f"shop_{number}", 30, failed=DOWN.format(number))
    found = _get(http, "run-activity/logs?hours=6")
    [asking] = [entry for entry in found["entries"] if entry["text"].startswith("asking")]
    assert (asking["count"], asking["source_count"]) == (3, 3)
    assert [(item["subject"], item["count"]) for item in found["unusual"]][0] == (
        "shop-db did not answer",
        3,
    )
    assert _get(http, "run-activity/logs?hours=6&team=finance")["entries"] == []


def test_the_journal_of_another_environment_is_not_shown(lakehouse) -> None:
    """The journal holds every environment's runs; only the orchestrator says whose they are."""
    http, house = lakehouse
    house.ran("elsewhere", "shop_0", 30, failed=DOWN.format("0"))
    house.runs.clear()
    assert _get(http, "run-activity")["reasons"] == []
    assert _get(http, "run-activity/logs?hours=6")["entries"] == []
    for path in ("story", "lines"):
        assert http.get(f"/api/v1/runs/elsewhere/{path}?env=prod").status_code == 404


async def _read_twice(history: RunHistory, moment: datetime) -> list[str]:
    await history.since(moment)
    history._read_at = None
    runs, complete = await history.since(moment)
    assert complete
    return [run.run_id for run in runs]


@pytest.mark.anyio
async def test_the_history_reads_old_pages_once() -> None:
    runs = [
        model_api._run(run_id=f"r{number}", created_at=NOW - timedelta(minutes=number))
        for number in range(1200)
    ]
    asked: list[str | None] = []

    async def read_page(limit: int, cursor: str | None):
        asked.append(cursor)
        start = int(cursor or 0)
        page = runs[start : start + limit]
        return page, str(start + limit) if start + limit < len(runs) else None

    async def read_run(run_id: str):
        return None

    found = await _read_twice(RunHistory(read_page, read_run), NOW - timedelta(hours=48))
    assert len(found) == 1200
    assert asked == [None, "100", "600", "1100", None]


@pytest.mark.anyio
async def test_a_kept_answer_is_given_while_a_newer_one_is_worked_out() -> None:
    answers = iter(["first", "second"])

    async def work() -> str:
        return next(answers)

    kept: Kept[str] = Kept(fresh=0, kept=60)
    assert await kept.get("k", work) == "first"
    assert await kept.get("k", work) == "first"
    await kept._working["k"]
    assert kept._answers["k"][1] == "second"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
