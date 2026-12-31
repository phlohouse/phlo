"""Loads of many days, shown and stopped as the one job they are."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
import test_v1_run_activity as shop
from phlo.orchestrators.backfill_stops import FOLDER, read_note
from phlo.orchestrators.backfills import backfill_tags

from phlo_api import activity
from phlo_api.api import v1_backfills

client = shop.client
airflowish = shop.airflowish
lakehouse = shop.lakehouse
_each_test_starts_now = shop._each_test_starts_now
_get = shop._get

DAYS = [f"2025-01-{number:02}" for number in range(1, 11)]


def _place(
    house: Any,
    day: str | None,
    status: str,
    *,
    run_id: str = "",
    asset: str = "shop_0",
    ended: float | None = None,
    asked: float = 60,
    tags: dict[str, str] | None = None,
) -> None:
    """Place one run of a backfill that was asked for ``asked`` minutes ago."""
    at = shop.NOW - timedelta(minutes=asked)
    end = shop.NOW - timedelta(minutes=ended) if ended is not None else None
    whole = tags if tags is not None else backfill_tags(DAYS, backfill_id="whole", started_at=at)
    house.runs.append(
        shop.model_api._run(
            status,
            run_id=run_id or f"day-{day}",
            created_at=at,
            started_at=None
            if status == "QUEUED"
            else (end or shop.NOW - timedelta(minutes=1)) - timedelta(seconds=30),
            ended_at=end,
            assets=((asset,),),
            tags={
                "phlo/ref": "main",
                "environment": "prod",
                **({"phlo/partition": day} if day else {}),
                **whole,
            },
        )
    )


def _half_done(house: Any) -> None:
    for number, day in enumerate(DAYS[:4]):
        _place(house, day, "SUCCESS", ended=10 - 2 * number)
    _place(house, DAYS[4], "STARTED")
    for day in DAYS[5:]:
        _place(house, day, "QUEUED")
    _place(house, None, "QUEUED", run_id="after", asset="finance_0")


def test_a_backfill_is_one_line_that_says_how_far_it_is(lakehouse) -> None:
    http, house = lakehouse
    house.ran("alone", "shop_1", 30)
    _half_done(house)

    listed = _get(http, "run-activity/runs")
    assert listed["total"] == 2
    [alone, whole] = listed["items"]
    assert (alone["run_id"], alone["backfill"]) == ("alone", None)
    assert (whole["state"], whole["tables"], whole["run_id"]) == (
        "running",
        ["shop_0"],
        f"day-{DAYS[4]}",
    )
    # A day takes two minutes. Six are left, and the last one was done four minutes ago.
    left = whole["backfill"].pop("left_seconds")
    assert left == pytest.approx(6 * 120 - 240, abs=5)
    assert whole["backfill"] == {
        "id": "whole",
        "first": DAYS[0],
        "last": DAYS[-1],
        "total": 10,
        "worked": 4,
        "failed": 0,
        "running": 1,
        "waiting": 5,
        "cancelled": 0,
        "current": DAYS[4],
    }

    found = _get(http, "run-activity")
    assert (found["runs"]["running"], found["runs"]["waiting"], found["runs"]["worked"]) == (
        1,
        0,
        1,
    )
    assert sum(bucket["runs"] for bucket in found["buckets"]) == 2
    [running] = found["running"]
    assert (running["backfill"]["worked"], running["slow"]) == (4, False)
    assert _get(http, "run-activity/runs?state=waiting")["total"] == 0


def test_a_load_of_two_years_is_followed_without_slowing_it(lakehouse) -> None:
    """Every page of Observatory asks for this again and again, while the load goes on."""
    http, house = lakehouse
    days = [(date(2025, 1, 1) + timedelta(days=number)).isoformat() for number in range(729)]
    whole = backfill_tags(days, backfill_id="whole", started_at=shop.NOW - timedelta(hours=1))
    # DBOS makes all the runs at once and lists the last day first.
    for day in reversed(days):
        _place(house, day, "QUEUED", tags=whole)
    _get(http, "run-activity/backfills/whole")

    for done in (3, 162, 500):
        # Three seconds a day, and the last one ended a second ago.
        for number in range(done + 1):
            ended = shop.NOW - timedelta(seconds=1 + 3 * (done - 1 - number))
            house.runs[-1 - number] = replace(
                house.runs[-1 - number],
                status="SUCCESS" if number < done else "STARTED",
                started_at=ended - timedelta(seconds=3),
                ended_at=ended if number < done else None,
            )
        for kept in activity._histories.values():
            kept.stale()
        house.asked = 0
        load = _get(http, "run-activity/backfills/whole")
        asked = house.asked
        assert (load["progress"]["worked"], load["progress"]["current"]) == (done, days[done])
        # What the page shows the log of.
        assert load["run"]["run_id"] == f"day-{days[done]}"
        assert load["progress"]["left_seconds"] == pytest.approx(3 * (729 - done), abs=30)
        assert asked <= 3


def test_a_backfill_says_how_each_day_went(lakehouse) -> None:
    http, house = lakehouse
    _half_done(house)
    detail = _get(http, "run-activity/backfills/whole")
    assert [part["state"] for part in detail["parts"]] == [
        *["worked"] * 4,
        "running",
        *["waiting"] * 5,
    ]
    assert detail["rest"] == [{"asset_id": "finance_0", "state": "waiting", "run_id": "after"}]
    assert (detail["stopping"], detail["retry_run_ids"]) == (False, [])
    assert detail["stopping"] is False
    story = _get(http, f"runs/day-{DAYS[4]}/story")
    assert story["part_of"] == {"backfill_id": "whole", "total": 10, "ends_together": False}


def test_a_failed_day_counts_until_it_worked(lakehouse) -> None:
    http, house = lakehouse
    for day in DAYS[1:]:
        _place(house, day, "SUCCESS", ended=20)
    tags = backfill_tags(DAYS, backfill_id="whole", started_at=shop.NOW - timedelta(minutes=60))
    house.ran("bad", "shop_0", 60, failed=shop.DOWN.format("0"), day=DAYS[0])
    house.runs[-1] = replace(house.runs[-1], tags={**house.runs[-1].tags, **tags})

    detail = _get(http, "run-activity/backfills/whole")
    assert (detail["run"]["state"], detail["retry_run_ids"]) == ("failed", ["bad"])
    assert (detail["run"]["run_id"], detail["run"]["reason"]) == ("bad", "shop-db did not answer")
    assert detail["parts"][0]["reason"] == "shop-db did not answer"
    assert [(reason["title"], reason["count"]) for reason in detail["reasons"]] == [
        ("shop-db did not answer", 1)
    ]

    _place(house, DAYS[0], "SUCCESS", run_id="again", ended=1, asked=2, tags=tags)
    activity.forget()
    detail = _get(http, "run-activity/backfills/whole")
    assert (detail["run"]["state"], detail["reasons"]) == ("worked", [])
    assert detail["run"]["backfill"]["worked"] == 10
    assert detail["run"]["reason"] is None


def test_days_that_nothing_started_yet_still_count(lakehouse) -> None:
    http, house = lakehouse
    _place(house, DAYS[0], "SUCCESS", ended=1, asked=3)
    [whole] = _get(http, "run-activity/runs")["items"]
    assert (whole["state"], whole["backfill"]["waiting"]) == ("running", 9)
    detail = _get(http, "run-activity/backfills/whole")
    assert len(detail["parts"]) == 10
    assert detail["parts"][-1] == {
        "partition": DAYS[-1],
        "state": "waiting",
        "run_id": None,
        "reason": None,
    }


def _stop(http: Any) -> dict[str, Any]:
    answer = http.post(
        "/api/v1/run-activity/backfills/whole/cancel?env=prod",
        json={"idempotency_key": "stop", "confirmed": True},
    )
    assert answer.status_code == 200, answer.text
    return answer.json()


def test_a_command_that_starts_the_days_is_told_to_stop(lakehouse, tmp_path) -> None:
    http, house = lakehouse
    _place(house, DAYS[0], "SUCCESS", ended=1, asked=3)
    _place(house, DAYS[1], "STARTED", asked=3)
    assert _stop(http)["left"] == 0
    assert read_note(tmp_path, "whole").stopped_at is not None

    detail = _get(http, "run-activity/backfills/whole")
    assert (detail["stopping"], detail["run"]["state"]) == (True, "running")
    # The command cancels the run that it was on, and starts no other.
    house.runs[-1] = replace(house.runs[-1], status="CANCELED", ended_at=shop.NOW)
    activity.forget()
    detail = _get(http, "run-activity/backfills/whole")
    assert (detail["stopping"], detail["run"]["state"]) == (False, "cancelled")
    assert (detail["progress"]["worked"], detail["progress"]["cancelled"]) == (1, 9)
    assert detail["goes_on_regardless"] is False


def test_a_command_that_heard_of_no_stop_is_said_to_go_on(lakehouse, tmp_path) -> None:
    http, house = lakehouse
    _place(house, DAYS[0], "SUCCESS", ended=5, asked=20)
    _place(house, DAYS[1], "STARTED", asked=3)
    folder = tmp_path / FOLDER
    folder.mkdir(parents=True)
    stopped = (shop.NOW - timedelta(minutes=10)).isoformat()
    (folder / "whole.json").write_text(json.dumps({"stopped_at": stopped}))

    detail = _get(http, "run-activity/backfills/whole")
    assert (detail["goes_on_regardless"], detail["stopping"]) == (True, False)
    assert (detail["run"]["state"], detail["progress"]["waiting"]) == ("running", 8)


def test_a_run_that_the_orchestrator_does_not_stop_is_not_counted_as_stopped(lakehouse) -> None:
    http, house = lakehouse
    _half_done(house)

    async def act(*_args: Any, **_options: Any) -> Any:
        return SimpleNamespace(status="rejected", result={"accepted": False})

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(v1_backfills.v1_jobs, "_act_on_run", act)
        answer = _stop(http)
    assert (answer["stopped"], answer["problem"]) == (0, "The orchestrator did not stop it.")


def test_a_domain_has_one_run_for_a_whole_backfill(lakehouse) -> None:
    http, house = lakehouse
    _half_done(house)
    domains = {domain["domain"]: domain for domain in _get(http, "run-activity")["domains"]}
    assert {domain["runs"] for domain in domains.values()} == {1}
    assert sum(bucket["runs"] for bucket in domains["Shop"]["buckets"]) == 1


def test_a_backfill_whose_command_ended_is_not_running_for_ever(lakehouse) -> None:
    http, house = lakehouse
    _place(house, DAYS[0], "SUCCESS", ended=30)
    [whole] = _get(http, "run-activity/runs")["items"]
    assert (whole["state"], whole["backfill"]["cancelled"]) == ("cancelled", 9)


def test_days_from_before_the_chosen_time_count_too(lakehouse) -> None:
    http, house = lakehouse
    tags = backfill_tags(DAYS, backfill_id="whole", started_at=shop.NOW - timedelta(hours=30))
    for day in DAYS[:3]:
        _place(house, day, "SUCCESS", asked=60 * 30, ended=60 * 29, tags=tags)
    _place(house, DAYS[3], "STARTED", asked=5, tags=tags)
    [whole] = _get(http, "run-activity/runs?hours=24")["items"]
    assert (whole["backfill"]["worked"], whole["backfill"]["running"]) == (3, 1)


def test_runs_that_an_orchestrator_groups_itself_are_one(lakehouse) -> None:
    http, house = lakehouse
    for day in DAYS:
        _place(house, day, "QUEUED", tags={"dagster/backfill": "abc"})
    [whole] = _get(http, "run-activity/runs")["items"]
    assert (whole["state"], whole["backfill"]["total"]) == ("waiting", 10)
    assert (whole["backfill"]["first"], whole["backfill"]["last"]) == (DAYS[0], DAYS[-1])


def test_stopping_a_backfill_stops_what_waits_before_what_runs(lakehouse) -> None:
    http, house = lakehouse
    _half_done(house)
    stopped: list[str] = []

    async def cancel(run_id: str, *, reason: str | None = None) -> Any:
        stopped.append(run_id)
        [at] = [number for number, run in enumerate(house.runs) if run.run_id == run_id]
        house.runs[at] = replace(house.runs[at], status="CANCELED", ended_at=shop.NOW)
        return house.runs[at]

    house.model.cancel = cancel
    answer = http.post(
        "/api/v1/run-activity/backfills/whole/cancel?env=prod",
        json={"idempotency_key": "stop", "confirmed": True},
    )
    assert answer.status_code == 200, answer.text
    assert (answer.json()["stopped"], answer.json()["left"], answer.json()["problem"]) == (
        7,
        0,
        None,
    )
    assert stopped[-1] == f"day-{DAYS[4]}"
    activity.forget()
    [whole] = _get(http, "run-activity/runs")["items"]
    assert (whole["state"], whole["backfill"]["cancelled"]) == ("cancelled", 6)
    assert whole["run_id"] == f"day-{DAYS[4]}"


def test_stopping_a_backfill_whose_runs_go_together_asks_once(lakehouse) -> None:
    http, house = lakehouse
    _half_done(house)
    asked: list[str] = []

    async def cancel(run_id: str, *, reason: str | None = None) -> Any:
        asked.append(run_id)
        house.runs = [
            replace(run, status="CANCELING") if run.status in {"QUEUED", "STARTED"} else run
            for run in house.runs
        ]
        return await house.get_run(run_id)

    house.model.cancel = cancel
    answer = http.post(
        "/api/v1/run-activity/backfills/whole/cancel?env=prod",
        json={"idempotency_key": "stop", "confirmed": True},
    )
    assert (answer.json()["stopped"], answer.json()["left"], answer.json()["problem"]) == (
        1,
        0,
        None,
    )
    assert len(asked) == 1
    assert _get(http, "run-activity/backfills/whole")["stopping"] is True
