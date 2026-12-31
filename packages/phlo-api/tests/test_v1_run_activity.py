"""Runs grouped by cause, over an orchestrator that declares a read model."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
import test_orchestrator_read_model_api as model_api
from phlo.capabilities.orchestrator_reads import OrchestratorAsset, OrchestratorRunPage
from phlo.runs import journal

from phlo_api import activity
from phlo_api.api import v1_activity, v1_activity_logs, v1_jobs, v1_run_story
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
    """Six tables in two domains. Every run is one the orchestrator placed in ``prod``."""

    def __init__(self, model: Any, root: Any) -> None:
        self.runs: list[Any] = []
        self.root = root
        self.model = model
        model.list_assets = self.list_assets
        model.list_runs = self.list_runs
        model.get_run = self.get_run
        self.retried: list[str] = []
        # How often it was asked for runs, which costs a load that writes to the same database.
        self.asked = 0
        model.retry = self.retry

    async def list_assets(self) -> list[OrchestratorAsset]:
        return [
            OrchestratorAsset(
                key=(f"{domain}_{number}",),
                group=domain,
                metadata={"phlo/relation": f"raw.{domain}_{number}"},
                job_ids=("phlo_orders",),
            )
            for domain in ("shop", "finance")
            for number in range(3)
        ]

    async def list_runs(self, *, limit, cursor=None, job_id=None, statuses=None):
        """A page of them. Those created together are in the order they were placed in."""
        self.asked += 1
        newest = sorted(self.runs, key=lambda run: run.created_at, reverse=True)
        start = int(cursor or 0)
        following = start + limit
        return OrchestratorRunPage(
            runs=newest[start:following],
            next_cursor=str(following) if following < len(newest) else None,
        )

    async def get_run(self, run_id):
        self.asked += 1
        return next((run for run in self.runs if run.run_id == run_id), None)

    async def retry(self, run_id, **_):
        self.retried.append(run_id)
        run = await self.get_run(run_id)
        again = replace(
            run, run_id=f"{run_id}-again", status="QUEUED", created_at=NOW, ended_at=None
        )
        self.runs.append(again)
        return again

    def ran(
        self,
        run_id: str,
        asset: str,
        minutes_ago: float,
        *,
        failed: str = "",
        assets: tuple[tuple[str, ...], ...] | None = None,
        day: str = "",
    ) -> None:
        """Place a run of ``asset``; ``assets`` is what the orchestrator says it is for."""
        at = NOW - timedelta(minutes=minutes_ago)
        self.runs.append(
            model_api._run(
                "FAILURE" if failed else "SUCCESS",
                run_id=run_id,
                created_at=at,
                started_at=at,
                ended_at=at + timedelta(seconds=1),
                assets=((asset,),) if assets is None else assets,
                tags={
                    "phlo/ref": "main",
                    "environment": "prod",
                    **({"phlo/partition": day} if day else {}),
                },
            )
        )
        if failed:
            drain = journal.RunJournalDrain(self.root, session=run_id)
            drain.emit_raw(_failure(run_id, asset, at, failed))
            drain.close()


@pytest.fixture(autouse=True)
def _each_test_starts_now(monkeypatch) -> None:
    """This file can be imported a quarter of an hour before its tests run."""
    monkeypatch.setattr(sys.modules[__name__], "NOW", datetime.now(UTC).replace(microsecond=0))


@pytest.fixture
def lakehouse(airflowish, tmp_path):
    http, model = airflowish
    (tmp_path / ".phlo").mkdir(exist_ok=True)
    activity.forget()
    v1_activity_logs._views.forget()
    yield http, Lakehouse(model, journal.journal_root(tmp_path))
    activity.forget()
    v1_activity_logs._views.forget()


def _log(house: Lakehouse, run_id: str, minutes_ago: float, said: list[tuple[str, str]]) -> None:
    """Write lines of a run that belong to none of its steps."""
    at = NOW - timedelta(minutes=minutes_ago)
    drain = journal.RunJournalDrain(house.root, session=f"{run_id}-log")
    drain.emit_raw(
        [
            json.dumps(
                {
                    "event_id": f"{run_id}-log-{number}",
                    "event": "application.log",
                    "outcome": "success",
                    "severity": level,
                    "started_at": _stamp(at + timedelta(milliseconds=number)),
                    "observed_at": _stamp(at + timedelta(milliseconds=number)),
                    "attributes": {"message": text, "level": level},
                    "correlation": {"run_id": run_id},
                }
            ).encode()
            for number, (level, text) in enumerate(said)
        ]
    )
    drain.close()


def _get(http: Any, path: str) -> Any:
    response = http.get(f"/api/v1/{path}{'&' if '?' in path else '?'}env=prod")
    assert response.status_code == 200, response.text
    return response.json()


def test_tables_that_nobody_described_are_counted_and_listed(lakehouse) -> None:
    http, house = lakehouse
    [wrote, made_up, *rest] = asyncio.run(house.list_assets())

    async def list_assets() -> list[OrchestratorAsset]:
        return [
            replace(wrote, description="Each order as it was placed."),
            replace(
                made_up,
                description="Made by the query in models/orders.sql.",
                tags={"phlo/description": "generated"},
            ),
            *rest,
        ]

    house.model.list_assets = list_assets

    assert _get(http, "run-activity")["tables"]["without_description"] == 5
    listed = _get(http, "run-activity/tables?described=false")["items"]
    assert made_up.key[0] in {item["asset_id"] for item in listed}
    assert [
        item["asset_id"] for item in _get(http, "run-activity/tables?described=true")["items"]
    ] == [wrote.key[0]]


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
    assert found["reasons"][0]["domains"] == [
        {"domain": "Shop", "count": 3, "files": 0, "names": ["shop_0", "shop_1", "shop_2"]},
        {"domain": "Finance", "count": 1, "files": 0, "names": ["finance_0"]},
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


def _by_day(house: Lakehouse) -> None:
    """Have every table load one day at a time."""
    listed = house.list_assets

    async def daily() -> list[OrchestratorAsset]:
        return [replace(asset, partition_kind="daily") for asset in await listed()]

    house.model.list_assets = daily


def test_another_day_does_not_make_up_for_a_failed_one(lakehouse) -> None:
    http, house = lakehouse
    _by_day(house)
    for number, day in enumerate(("2025-03-10", "2025-03-11", "2025-03-12")):
        house.ran(f"bad{number}", "shop_0", 50, failed=DOWN.format("0"), day=day)
    house.ran("other-day", "shop_0", 30, day="2025-03-09")
    house.ran("made-up-for", "shop_0", 20, day="2025-03-11")

    [reason] = _get(http, "run-activity")["reasons"]
    assert (reason["stopped_count"], reason["recovered_count"]) == (1, 0)
    assert (reason["missing"], reason["missing_count"]) == (["2025-03-10", "2025-03-12"], 2)
    detail = _get(http, f"run-activity/reasons/{reason['id']}")
    assert detail["retry_run_ids"] == ["bad0", "bad2"]
    assert detail["tables"][0]["missing"] == [
        {"partition": "2025-03-10", "run_id": "bad0"},
        {"partition": "2025-03-12", "run_id": "bad2"},
    ]

    house.ran("bad0-again", "shop_0", 10, day="2025-03-10")
    house.ran("bad2-again", "shop_0", 10, day="2025-03-12")
    activity.forget()
    [reason] = _get(http, "run-activity")["reasons"]
    assert (reason["stopped_count"], reason["recovered_count"]) == (0, 1)
    assert reason["missing"] == []


def test_failing_for_another_reason_is_not_working_again(lakehouse) -> None:
    http, house = lakehouse
    house.ran("down", "shop_0", 40, failed=DOWN.format("0"))
    house.ran("column", "shop_0", 30, failed="column clicks is missing")

    def counts() -> dict[str, tuple[int, int, int]]:
        return {
            reason["title"]: (
                reason["stopped_count"],
                reason["replaced_count"],
                reason["recovered_count"],
            )
            for reason in _get(http, "run-activity")["reasons"]
        }

    assert counts() == {
        "shop-db did not answer": (0, 1, 0),
        "The column clicks is missing": (1, 0, 0),
    }
    activity.forget()
    house.ran("good", "shop_0", 10)
    assert counts() == {
        "shop-db did not answer": (0, 0, 1),
        "The column clicks is missing": (0, 0, 1),
    }


def test_a_table_that_failed_again_is_not_being_loaded_while_its_run_goes_on(lakehouse) -> None:
    http, house = lakehouse
    house.ran("bad", "shop_0", 30, failed=DOWN.format("0"))
    house.ran("on", "shop_0", 5, failed=DOWN.format("0"), assets=(("shop_0",), ("shop_1",)))
    house.runs[-1] = replace(house.runs[-1], status="STARTED", ended_at=None)
    [reason] = _get(http, "run-activity")["reasons"]
    assert (reason["stopped_count"], reason["retrying_count"]) == (1, 0)


def test_what_is_no_longer_in_the_project_is_not_held_up(lakehouse) -> None:
    http, house = lakehouse
    house.ran("old", "renamed", 30, failed=DOWN.format("0"))
    [reason] = _get(http, "run-activity")["reasons"]
    assert (reason["stopped_count"], reason["recovered_count"], reason["gone_count"]) == (0, 0, 1)
    assert (reason["domains"], reason["affected"]) == ([], [])
    detail = _get(http, f"run-activity/reasons/{reason['id']}")
    assert (detail["tables"], detail["retry_run_ids"]) == ([], [])
    [table] = _get(http, "runs/old/story")["tables"]
    assert (table["asset_id"], table["state"], table["in_project"]) == ("renamed", "failed", False)

    house.ran("s0", "shop_0", 30, failed=DOWN.format("1"))
    activity.forget()
    [reason] = _get(http, "run-activity")["reasons"]
    assert (reason["stopped_count"], reason["gone_count"]) == (1, 1)
    assert _get(http, "runs/s0/story")["tables"][0]["in_project"] is True


def test_a_deleted_table_is_known_from_what_its_run_recorded(lakehouse) -> None:
    http, house = lakehouse
    # A job's run can name no table, and its table may have worked before it was deleted.
    house.ran("job", "renamed", 30, failed=DOWN.format("0"), assets=())
    house.ran("bad", "dropped", 30, failed=DOWN.format("1"))
    house.ran("good", "dropped", 20)

    [reason] = _get(http, "run-activity")["reasons"]

    assert (reason["stopped_count"], reason["recovered_count"], reason["gone_count"]) == (0, 0, 2)
    assert reason["jobs"] == []
    assert _get(http, "runs/job/story")["tables"][0]["in_project"] is False


def test_what_may_only_be_new_still_counts_as_held_up(lakehouse, monkeypatch) -> None:
    http, house = lakehouse
    house.ran("new", "just_added", 1, failed=DOWN.format("0"))
    assert _get(http, "run-activity")["reasons"][0]["stopped_count"] == 1
    assert _get(http, "runs/new/story")["tables"][0]["in_project"] is True

    # A project that did not load lists nothing, and must not hide what failed.
    async def nothing(*_: Any) -> dict[str, Any]:
        return {}

    house.ran("old", "shop_0", 30, failed=DOWN.format("0"))
    monkeypatch.setattr(activity, "_read_inventory", nothing)
    activity.forget()
    assert _get(http, "run-activity")["reasons"][0]["stopped_count"] == 2


def test_a_reason_says_when_it_failed_and_what_is_used_the_most(lakehouse, monkeypatch) -> None:
    http, house = lakehouse

    async def uses(*_: Any) -> Counter[str]:
        return Counter(shop_1=7)

    async def job_data(*_: Any) -> Any:
        return None, [], {("lake", "every_minute"): [["shop_1"]], ("lake", "off"): [["shop_0"]]}

    def schedule(job: str, cron: str, status: str = "RUNNING") -> Any:
        return SimpleNamespace(
            id=job, kind="schedule", job_id=job, cron=cron, timezone=None, status=status, assets=[]
        )

    schedules = [schedule("every_minute", "* * * * *"), schedule("off", "* * * * *", "STOPPED")]
    monkeypatch.setattr(v1_activity.lookup, "uses", uses)
    monkeypatch.setattr(v1_activity.v1_jobs, "_job_data", job_data)
    monkeypatch.setattr(v1_activity.v1_jobs, "_schedules", lambda _: schedules)
    house.ran("good", "shop_0", 10 * 60)
    house.ran("s0", "shop_0", 5 * 60, failed=DOWN.format("0"))
    house.ran("s1", "shop_1", 30, failed=DOWN.format("1"))
    house.ran("other", "finance_0", 30)
    found = _get(http, "run-activity")
    [reason] = found["reasons"]

    def total(buckets: list[dict[str, int]]) -> tuple[int, int]:
        return sum(b["runs"] for b in buckets), sum(b["failed"] for b in buckets)

    assert total(reason["buckets"]) == (3, 2)
    assert total(found["buckets"]) == (4, 2)
    assert len(reason["buckets"]) == len(found["buckets"])
    detail = _get(http, f"run-activity/reasons/{reason['id']}")
    assert [(table["asset_id"], table["uses"]) for table in detail["tables"]] == [
        ("shop_1", 7),
        ("shop_0", 0),
    ]
    assert detail["buckets_since"] == found["buckets_since"]
    assert datetime.fromisoformat(detail["next_at"]) - datetime.now(UTC) < timedelta(minutes=1)

    coming = _get(http, "run-activity/upcoming")
    assert (coming["count"], coming["paused"]) == (60, 1) or coming["count"] == 59
    assert len(coming["turns"]) == 10
    assert coming["turns"][0]["names"] == ["shop_1"]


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


def test_a_table_that_is_tried_again_is_not_failed_while_that_goes_on(lakehouse) -> None:
    http, house = lakehouse
    house.ran("s0", "shop_0", 2, failed=DOWN.format("0"))
    house.runs[-1] = replace(house.runs[-1], status="STARTED", ended_at=None)
    # Between two tries it says what went wrong.
    [table] = _get(http, "runs/s0/story")["tables"]
    assert (table["state"], table["finished_at"] is None) == ("failed", False)
    began = {
        "event_id": "s0-again",
        "event": "work.started",
        "outcome": "success",
        "severity": "info",
        "started_at": _stamp(NOW),
        "observed_at": _stamp(NOW),
        "attributes": {"kind": "step", "name": "shop_0"},
        "correlation": {"run_id": "s0", "span_id": "again", "asset_key": "shop_0"},
    }
    drain = journal.RunJournalDrain(house.root, session="s0-again")
    drain.emit_raw([json.dumps(began).encode()])
    drain.close()
    [table] = _get(http, "runs/s0/story")["tables"]
    assert (table["state"], table["finished_at"], table["reason"]) == ("running", None, None)


@pytest.mark.parametrize(
    ("tags", "by"),
    [
        ({"phlo/schedule_name": "0 6 * * *"}, "schedule 0 6 * * *"),
        ({"dagster/schedule_name": "daily"}, "schedule daily"),
        ({"phlo/sensor_name": "orders"}, "sensor orders"),
        ({"phlo/operation": "v1_job_launch"}, "someone in Observatory"),
        ({}, None),
    ],
)
def test_a_run_says_what_started_it(tags, by) -> None:
    assert v1_run_story.launched_by(SimpleNamespace(tags=tags)) == by


def test_a_line_keeps_its_number_when_debug_lines_are_shown(lakehouse) -> None:
    http, house = lakehouse
    house.ran("w0", "shop_0", 30)
    levels = ["debug", "info", "debug", "error", "debug", "info"]
    _log(house, "w0", 30, [(level, f"{level} {place}") for place, level in enumerate(levels, 1)])
    # A run that only logged has something to read, though no step was recorded.
    assert _get(http, "runs/w0/story")["recorded"] is True
    shown = _get(http, "runs/w0/lines")
    everything = _get(http, "runs/w0/lines?level=debug")
    assert [line["number"] for line in shown["items"]] == [2, 4, 6]
    assert [line["number"] for line in everything["items"]] == [1, 2, 3, 4, 5, 6]
    assert shown["first_error"] == everything["first_error"] == 4
    assert (shown["total"], everything["total"]) == (3, 6)
    # What is left on either side counts only lines that would be shown.
    middle = _get(http, "runs/w0/lines?after=2&limit=1")
    assert (middle["earlier"], middle["later"]) == (1, 1)
    end = _get(http, "runs/w0/lines?after=4")
    assert (end["earlier"], end["later"]) == (2, 0)


def test_a_job_without_tables_is_not_counted_as_a_table(lakehouse) -> None:
    http, house = lakehouse
    house.ran("j0", "", 30, failed=DOWN.format("0"), assets=())
    # The journal names the step it was in, which is not a table.
    house.runs[-1] = replace(house.runs[-1], job_id="nightly_export")
    found = _get(http, "run-activity")
    [reason] = found["reasons"]
    assert reason["title"] == "shop-db did not answer"
    assert found["tables"]["stopped"] == reason["stopped_count"] == 0
    assert [job["job_id"] for job in reason["jobs"]] == ["nightly_export"]
    assert _get(http, "runs/j0/story")["tables"] == []
    detail = _get(http, f"run-activity/reasons/{reason['id']}")
    assert detail["retry_run_ids"] == ["j0"]


def test_a_failed_job_is_fixed_once_it_works(lakehouse) -> None:
    http, house = lakehouse

    def job(run_id: str, minutes_ago: float, status: str) -> None:
        house.ran(run_id, "none", minutes_ago, assets=())
        house.runs[-1] = replace(house.runs[-1], job_id="export", status=status)

    job("j0", 30, "FAILURE")
    [reason] = _get(http, "run-activity")["reasons"]
    assert reason["jobs"] == [{"job_id": "export", "state": "failed", "run_id": "j0"}]
    assert (reason["stopped_count"], reason["affected"], reason["domains"]) == (0, [], [])
    [run] = _get(http, f"run-activity/runs?reason={reason['id']}")["items"]
    assert (run["tables"], run["reason"]) == ([], reason["title"])
    assert _get(http, f"run-activity/reasons/{reason['id']}")["retry_run_ids"] == ["j0"]
    job("j1", 5, "QUEUED")
    activity.forget()
    [reason] = _get(http, "run-activity")["reasons"]
    assert reason["jobs"][0]["state"] == "retrying"
    assert _get(http, f"run-activity/reasons/{reason['id']}")["retry_run_ids"] == []
    house.runs.pop()
    job("j2", 4, "SUCCESS")
    activity.forget()
    [reason] = _get(http, "run-activity")["reasons"]
    assert reason["jobs"][0]["state"] == "recovered"


def test_the_runs_of_exactly_one_table_or_job_are_found(lakehouse) -> None:
    http, house = lakehouse
    many = tuple((f"shop_{number}",) for number in range(12))
    house.ran("all", "", 30, assets=many)
    house.ran("w1", "shop_1", 20)
    house.ran("w11", "shop_11", 10)
    house.runs[-1] = replace(house.runs[-1], job_id="shop_nightly")

    def of(subject: str) -> list[str]:
        page = _get(http, f"run-activity/runs?subject={subject}")
        return [run["run_id"] for run in page["items"]]

    # A run names only a few of its tables, and this one is not among them.
    assert "shop_11" not in _get(http, "run-activity/runs?subject=shop_0")["items"][0]["tables"]
    assert of("shop_11") == ["w11", "all"]
    assert of("shop_1") == ["w1", "all"]
    assert of("shop_nightly") == ["w11"]
    assert of("shop") == []


def test_a_failure_outside_any_table_stops_every_table_of_the_run(lakehouse) -> None:
    http, house = lakehouse
    both = (("shop_0",), ("shop_1",))
    house.ran("s0", "", 30, failed=DOWN.format("0"), assets=both)
    [reason] = _get(http, "run-activity")["reasons"]
    assert (reason["affected"], reason["stopped_count"]) == (["shop_0", "shop_1"], 2)
    assert reason["title"] == "shop-db did not answer"
    assert reason["jobs"] == []


def test_runs_are_counted_in_the_hour_they_started(lakehouse) -> None:
    http, house = lakehouse
    # In the first, partial, clock hour of the day before now.
    house.ran("old", "shop_0", 24 * 60 - 1)
    house.ran("new", "shop_1", 0)
    found = _get(http, "run-activity")
    start = datetime.fromisoformat(found["buckets_since"])
    [domain] = found["domains"]
    counted = [
        start + timedelta(hours=place)
        for place, bucket in enumerate(domain["buckets"])
        if bucket["runs"]
    ]
    assert counted == [
        run.created_at.replace(minute=0, second=0, microsecond=0) for run in house.runs
    ]


@pytest.mark.anyio
async def test_what_the_orchestrator_said_is_kept_for_its_own_environment(monkeypatch) -> None:
    async def scoped(run_id, location, ref, *_):
        return None, ref

    def events(value, _limit):
        error = v1_jobs.RunError(message=f"{value} is broken", class_name="ValueError")
        return [SimpleNamespace(error=error, event_type="STEP_FAILURE", message="")], False, None

    monkeypatch.setattr(v1_jobs, "_scoped_run", scoped)
    monkeypatch.setattr(v1_jobs, "_events", events)
    activity.forget()
    run = SimpleNamespace(run_id="r", job_id="job", selected_assets=[["shop_0"]])
    said = [
        await activity.orchestrator_reason(
            run, SimpleNamespace(dagster_location="phlo", nessie_ref=ref)
        )
        for ref in ("main", "staging")
    ]
    assert [reason.title for reason in said] == ["main is broken", "staging is broken"]
    activity.forget()


def test_lines_that_say_the_same_thing_are_counted(lakehouse) -> None:
    http, house = lakehouse
    for number in range(3):
        house.ran(f"s{number}", f"shop_{number}", 30, failed=DOWN.format(number))
    found = _get(http, "run-activity/logs?hours=6")
    [asking] = [entry for entry in found["entries"] if entry["text"].startswith("asking")]
    assert (asking["count"], asking["source_count"]) == (3, 3)
    assert next((item["subject"], item["count"]) for item in found["unusual"]) == (
        "shop-db did not answer",
        3,
    )
    assert (found["unusual"][0]["table_count"], len(found["unusual"][0]["tables"])) == (3, 3)
    assert _get(http, "run-activity/logs?hours=6&domain=finance")["entries"] == []


def test_an_error_that_a_run_got_over_is_unusual_and_every_count_follows_the_filters(
    lakehouse,
) -> None:
    http, house = lakehouse
    house.ran("fine", "shop_0", 30)
    _log(house, "fine", 30, [("error", "could not tell the catalogue"), ("info", "all is well")])
    house.ran("broke", "shop_1", 20, failed=DOWN.format(1))
    _log(house, "broke", 20, [("error", "gave up")])
    found = _get(http, "run-activity/logs?hours=6")
    said = {(item["kind"], item["text"]) for item in found["unusual"] if item["kind"] == "error"}
    assert said == {("error", "could not tell the catalogue")}
    everything = found["lines"]
    one = _get(http, "run-activity/logs?hours=6&q=catalog")
    assert (one["lines"], everything > 1) == (1, True)
    assert sum(bucket["errors"] for bucket in one["buckets"]) == 1
    assert _get(http, "run-activity/logs?hours=6&q=nothing-says-this")["lines"] == 0


def test_a_search_counts_every_line_a_service_wrote() -> None:
    at = datetime(2026, 1, 1, tzinfo=UTC)
    entry = v1_activity_logs.LogEntry(
        at=at,
        first_at=at,
        level="error",
        origin="service",
        source="trino",
        source_count=1,
        text="Connection refused",
        count=40,
        run_id=None,
        domains=[],
    )
    said = v1_activity_logs._Said([], [entry], {"trino": Counter({at: 900})})

    found = v1_activity_logs._narrowed(
        said, None, needle="refused", domain=None, service=None, problems=False
    )

    assert found.written == {"trino": Counter({at: 40})}


def test_a_service_that_runs_as_a_process_shows_the_end_of_its_file(lakehouse) -> None:
    http, house = lakehouse
    phlo = house.root.parents[1]
    (phlo / "native-processes.json").write_text(json.dumps({"worker": {"pid": 1}}))
    (phlo / "native-logs").mkdir()
    (phlo / "native-logs" / "worker.log").write_text("ready\n\npassword=hunter2\nwaiting\n")
    (phlo / "native-logs" / "other.log").write_text("not started by phlo\n")
    found = _get(http, "run-activity/logs?service=worker")
    assert (found["file_lines"][0], found["file_lines"][-1]) == ("ready", "waiting")
    assert "hunter2" not in str(found)
    assert found["services"] == ["worker"]
    # The file says nothing about when, so nothing is drawn over time.
    assert (found["lines"], found["buckets"]) == (len(found["file_lines"]), [])
    assert _get(http, "run-activity/logs?service=worker&limit=1")["file_lines"] == ["waiting"]
    assert _get(http, "run-activity/logs?service=other")["file_lines"] == []


def test_a_warning_in_the_file_of_a_process_is_a_problem(lakehouse) -> None:
    http, house = lakehouse
    phlo = house.root.parents[1]
    (phlo / "native-processes.json").write_text(json.dumps({"worker": {"pid": 1}}))
    (phlo / "native-logs").mkdir()
    now = datetime.now(UTC)
    stamps = [f"{now - timedelta(minutes=ago):%Y-%m-%d %H:%M:%S} UTC" for ago in (3000, 9, 4)]
    (phlo / "native-logs" / "worker.log").write_text(
        "".join(f"{stamp} WARNING killed (signal 9)\n" for stamp in stamps)
        + f"{stamps[-1]} ready\nWARNING without a time\n"
        "ERROR no such table\n"
    )
    found = _get(http, "run-activity/logs?level=problems")
    unusual = [item for item in found["unusual"] if item["subject"] == "worker"]
    assert [(item["text"], item["dated"]) for item in unusual] == [("ERROR no such table", False)]
    entries = [entry for entry in found["entries"] if entry["level"] == "warning"]
    [seen] = [entry for entry in entries if entry["dated"]]
    assert (seen["source"], seen["level"], seen["count"]) == ("worker", "warning", 2)
    assert seen["text"].endswith("WARNING killed (signal 9)")
    # One without a date is about as old as the line above it.
    [guessed] = [entry for entry in entries if not entry["dated"]]
    assert (guessed["text"], guessed["at"]) == ("WARNING without a time", seen["at"])
    assert len(_get(http, "run-activity/logs?service=worker")["file_lines"]) == 6


def test_a_line_without_a_date_is_as_old_as_those_around_it(lakehouse) -> None:
    _, house = lakehouse
    phlo = house.root.parents[1]
    (phlo / "native-logs").mkdir()
    file = phlo / "native-logs" / "worker.log"
    now = datetime.now(UTC).replace(microsecond=0)
    old, new = now - timedelta(days=3), now - timedelta(minutes=5)
    file.write_text(
        "WARNING first\n"
        f"{old:%Y-%m-%d %H:%M:%S} UTC ready\n"
        "WARNING second\n"
        f"{new:%Y-%m-%d %H:%M:%S} UTC ready\n"
        "Traceback (most recent call last):\n"
        '  File "worker.py", line 1, in <module>\n'
        "ValueError: no such table\n"
    )

    def found(since: datetime) -> dict[str, datetime]:
        problems = v1_activity_logs._file_problems(phlo.parent, "worker", since)
        assert not any(problem.dated for problem in problems)
        return {problem.text: problem.at for problem in problems}

    # The second can be from any moment between the lines around it.
    assert found(now - timedelta(days=1)) == {
        "WARNING second": new,
        "ERROR ValueError: no such table": new,
    }
    assert found(now - timedelta(days=4))["WARNING second"] == old
    # A traceback after a date shows its error too.
    file.write_text(
        f"{new:%Y-%m-%d %H:%M:%S} UTC Traceback (most recent call last):\n  x\nKeyError: 1\n"
    )
    [dated] = v1_activity_logs._file_problems(phlo.parent, "worker", old)
    assert (dated.text, dated.at, dated.dated) == ("ERROR KeyError: 1", new, True)
    # With no date in it at all, the file's own is what is known.
    file.write_text("WARNING third\n")
    os.utime(file, (old.timestamp(), old.timestamp()))
    assert found(now - timedelta(days=1)) == {}
    assert found(now - timedelta(days=4)) == {"WARNING third": old}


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
async def test_the_history_keeps_up_with_a_load_of_hundreds_of_days() -> None:
    """All runs of such a load exist from the start, and the first days are on the last page."""
    asked_for = NOW - timedelta(minutes=5)
    before = [
        model_api._run(run_id=f"old{number}", created_at=NOW - timedelta(hours=1 + number))
        for number in range(1000)
    ]
    done = 0
    pages = 0

    async def read_page(limit: int, cursor: str | None):
        nonlocal pages
        pages += 1
        days = [
            model_api._run(
                "SUCCESS" if day < done else "STARTED" if day == done else "QUEUED",
                run_id=f"day{day}",
                created_at=asked_for,
            )
            for day in reversed(range(729))
        ]
        runs, start = [*days, *before], int(cursor or 0)
        return runs[start : start + limit], str(start + limit)

    async def read_run(run_id: str):
        raise AssertionError("one page holds hundreds of runs")

    history = RunHistory(read_page, read_run)
    await history.since(NOW - timedelta(hours=48))
    for done in (3, 400):  # reason: read_page reads it
        pages = 0
        history.stale()
        runs, _ = await history.since(NOW - timedelta(hours=48))
        assert sum(run.run_id.startswith("day") and run.status == "SUCCESS" for run in runs) == done
        assert [run.run_id for run in runs if run.status == "STARTED"] == [f"day{done}"]
        assert pages <= 3


@pytest.mark.anyio
async def test_a_few_old_runs_that_go_on_are_read_one_by_one() -> None:
    runs = [
        model_api._run(
            "STARTED" if number == 1100 else "SUCCESS",
            run_id=f"r{number}",
            created_at=NOW - timedelta(minutes=number),
        )
        for number in range(1200)
    ]
    pages, alone = [], []

    async def read_page(limit: int, cursor: str | None):
        pages.append(cursor)
        start = int(cursor or 0)
        page = runs[start : start + limit]
        return page, str(start + limit) if start + limit < len(runs) else None

    async def read_run(run_id: str):
        alone.append(run_id)
        return runs[1100]

    history = RunHistory(read_page, read_run)
    await _read_twice(history, NOW - timedelta(hours=48))
    assert pages == [None, "100", "600", "1100", None]
    assert alone == ["r1100"]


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


@pytest.mark.anyio
async def test_an_answer_asked_for_before_a_change_is_not_kept() -> None:
    changed = asyncio.Event()

    async def before() -> str:
        await changed.wait()
        return "before"

    async def after() -> str:
        return "after"

    kept: Kept[str] = Kept(fresh=60, kept=60)
    asked = asyncio.create_task(kept.get("k", before))
    await asyncio.sleep(0)
    kept.forget()
    assert await kept.get("k", after) == "after"
    changed.set()
    assert await asked == "before"
    assert await kept.get("k", before) == "after"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def test_the_days_of_one_backfill_are_listed_in_order(lakehouse) -> None:
    http, house = lakehouse
    for run_id, day in (("b", "2025-03-01"), ("c", "2025-03-03"), ("a", "2025-03-02")):
        house.ran(run_id, "shop_0", 30, day=day)
    days = ["2025-03-03", "2025-03-02", "2025-03-01"]

    whole = _get(http, "run-activity/runs")
    assert [run["partition"] for run in whole["items"]] == days

    seen, cursor = [], ""
    for _ in days:
        page = _get(http, f"run-activity/runs?limit=1{cursor}")
        seen += [run["partition"] for run in page["items"]]
        cursor = f"&cursor={page['next_cursor']}"
    assert seen == days
    assert page["next_cursor"] is None


def test_a_table_turned_off_by_hand_is_no_longer_stopped(lakehouse, tmp_path) -> None:
    http, house = lakehouse
    house.ran("r1", "shop_0", 30, failed=DOWN.format("0"))
    assert _get(http, "run-activity")["tables"]["stopped"] == 1
    # The list of tables that was just read is kept, and must not outlive this file.
    said = tmp_path / "descriptions/shop_0.yml"
    said.parent.mkdir()
    said.write_text("table: shop_0\nturned_off: true\n")
    tables = _get(http, "run-activity")["tables"]
    assert (tables["stopped"], tables["off"]) == (0, 1)
    said.unlink()
    tables = _get(http, "run-activity")["tables"]
    assert (tables["stopped"], tables["off"]) == (1, 0)
