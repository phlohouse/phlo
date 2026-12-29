"""What people started, for the bar at the bottom of every page."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import test_v1_run_activity as shop
from fastapi import HTTPException
from phlo.hostjobs import store
from phlo.orchestrators.backfills import backfill_tags
from phlo.runs import journal

from phlo_api.api import operation_controls, v1_work

client = shop.client
airflowish = shop.airflowish
lakehouse = shop.lakehouse
_each_test_starts_now = shop._each_test_starts_now
ME = "development:anonymous"


def _ran(house: Any, run_id: str, minutes_ago: float, going: bool = False, **tags: str) -> None:
    house.ran(run_id, "shop_0", minutes_ago)
    run = house.runs[-1]
    named = {name.replace("__", "/"): value for name, value in tags.items()}
    changed = {"tags": {**run.tags, **named}}
    if going:
        changed |= {"status": "STARTED", "ended_at": None}
    house.runs[-1] = replace(run, **changed)


def _job(kind: str, state: store.State, minutes_ago: float, by: str = "dana") -> store.Job:
    root = operation_controls.project_root()
    details = {"change": "abc"} if kind.startswith("changes.") else {}
    begun = datetime.now(UTC) - timedelta(minutes=minutes_ago)
    job = store.Job(
        id=f"{abs(hash((kind, minutes_ago))):032x}"[:32],
        kind=kind,
        details=details,
        asked_by=by,
        asked_at=begun,
        state=state,
        started_at=begun,
        finished_at=begun + timedelta(minutes=2) if state in store.OVER else None,
    )
    store.keep(root, job)
    return job


def _items(http: Any) -> dict[str, dict[str, Any]]:
    return {item["id"]: item for item in shop._get(http, "work")["items"]}


def test_only_what_a_person_started_is_there(lakehouse) -> None:
    http, house = lakehouse
    _ran(house, "scheduled", 30, dagster__schedule_name="hourly")
    _ran(house, "unknown", 30)
    _ran(house, "check", 30, phlo__operation="v1_branch_check")
    _ran(house, "page", 1, going=True, phlo__actor=ME)
    _ran(house, "typed", 20, phlo__launched_by="ada")
    # Started by a schedule at first, and again by a person.
    _ran(house, "again", 10, dagster__schedule_name="hourly", phlo__retried_by="ada")
    items = _items(http)
    assert list(items) == ["page", "again", "typed"]
    assert (items["page"]["over"], items["page"]["what"]) == (False, "run")
    assert items["page"]["run"]["tables"] == ["shop_0"]
    assert (items["typed"]["over"], items["typed"]["asked_by"]) == (True, "ada")


def test_how_long_it_usually_takes_comes_with_a_run(lakehouse) -> None:
    http, house = lakehouse
    for number in range(3):
        _ran(house, f"before{number}", 60 + number)
    _ran(house, "page", 0.1, going=True, phlo__actor=ME)
    assert _items(http)["page"]["usual_seconds"] == 1


def test_a_run_comes_with_what_it_wrote(lakehouse) -> None:
    http, house = lakehouse
    _ran(house, "page", 1, phlo__actor=ME)
    at = shop._stamp(shop.NOW - timedelta(minutes=1))

    def noted(event: str, **attributes: Any) -> bytes:
        return json.dumps(
            {
                "event_id": f"page-{len(attributes)}-{event}-{attributes.get('check_name')}",
                "event": event,
                "outcome": "success",
                "severity": "info",
                "started_at": at,
                "observed_at": at,
                "duration_ms": 900,
                "attributes": attributes,
                "correlation": {"run_id": "page", "span_id": event, "asset_key": "shop_0"},
            }
        ).encode()

    drain = journal.RunJournalDrain(house.root, session="page")
    drain.emit_raw(
        [
            noted("asset.materialize", rows_out=12),
            noted("quality.check", check_name="no_gaps", passed=True),
            noted("quality.check", check_name="no_doubles", passed=False),
            noted("pipeline.step"),
        ]
    )
    drain.close()
    counts = {"rows": 12, "checks_passed": 1, "checks_failed": 1}
    item = _items(http)["page"]
    assert item["tables_done"] == 1
    assert counts.items() <= item.items()
    [table] = shop._get(http, "runs/page/story")["tables"]
    assert counts.items() <= table.items()


def test_a_load_of_many_days_is_one_item(lakehouse) -> None:
    http, house = lakehouse
    days = ["2025-01-01", "2025-01-02", "2025-01-03"]
    at = shop.NOW - timedelta(minutes=5)
    tags = backfill_tags(days, backfill_id="whole", started_at=at)
    for number, day in enumerate(days[:2]):
        _ran(
            house,
            day,
            4 - number,
            going=number == 1,
            **{**tags, "phlo__actor": ME},
            phlo__partition=day,
        )
    [item] = _items(http).values()
    assert (item["id"], item["what"], item["over"]) == ("whole", "backfill", False)
    assert (item["run"]["backfill"]["worked"], item["run"]["backfill"]["total"]) == (1, 3)


def test_requests_to_the_computer_are_there_and_questions_are_not(lakehouse) -> None:
    http, _house = lakehouse
    going = _job("backups.create", "running", 1)
    over = _job("services.restart", "failed", 30)
    _job("upgrades.plan", "done", 5)
    _job("backups.look", "done", 5)
    _job("backups.create", "done", 60 * 30)
    items = _items(http)
    assert list(items) == [going.id, over.id]
    assert items[going.id]["job"]["going"]["can_stop"] in {True, False}
    assert items[over.id]["job"]["going"] is None


def test_a_run_and_the_command_that_started_it_are_one_item(lakehouse) -> None:
    http, house = lakehouse
    _job("runs.again", "running", 3, by="dana@shop")
    live = _job("changes.live", "done", 60)
    _ran(house, "again", 2, going=True, phlo__launched_by="root")
    _ran(house, "on-the-way", 59, phlo__launched_by="root")
    _ran(house, "meanwhile", 59, phlo__actor=ME)
    items = _items(http)
    assert set(items) == {"again", live.id, "meanwhile"}
    assert items["again"]["asked_by"] == "dana@shop"


def test_a_load_of_many_days_and_the_command_that_started_it_are_one_item(lakehouse) -> None:
    http, house = lakehouse
    job = _job("runs.many", "running", 3, by="dana@shop")
    # Its tag has no fractions of a second, so it seems to have begun before the command.
    tags = backfill_tags(["2025-01-01", "2025-01-02"], backfill_id="all", started_at=job.started_at)
    _ran(house, "day", 2, going=True, phlo__launched_by="root", **tags)
    items = _items(http)
    assert list(items) == ["all"]
    assert items["all"]["asked_by"] == "dana@shop"


def test_without_the_orchestrator_the_upgrade_is_still_there(lakehouse, monkeypatch) -> None:
    http, _house = lakehouse

    async def away(*_: Any) -> None:
        raise HTTPException(status_code=502, detail="The orchestrator is away.")

    monkeypatch.setattr(v1_work, "read_scene", away)
    job = _job("upgrades.packages", "running", 1)
    found = shop._get(http, "work")
    assert (found["runs_known"], [item["id"] for item in found["items"]]) == (False, [job.id])


def test_someone_who_is_no_administrator_sees_only_runs(lakehouse, monkeypatch) -> None:
    http, house = lakehouse

    def scope(_request: Any, wanted: str) -> dict[str, Any]:
        if wanted == "admin":
            raise HTTPException(status_code=403)
        return {"subject": "3f1c", "name": "ada@shop", "scopes": ["lakehouse:read"]}

    monkeypatch.setattr(v1_work, "require_scope", scope)
    _job("backups.create", "running", 1)
    _ran(house, "mine", 2, phlo__actor="3f1c")
    _ran(house, "theirs", 2, phlo__actor="77aa")
    found = shop._get(http, "work")
    assert found["helper"] is None
    assert {item["id"]: item["mine"] for item in found["items"]} == {"mine": True, "theirs": False}


@pytest.mark.parametrize(
    ("kind", "state", "code"),
    [
        ("backups.create", "running", 202),
        ("backups.create", "done", 409),
        ("services.restart", "running", 409),
    ],
)
def test_only_what_can_put_itself_right_is_stopped(lakehouse, kind, state, code) -> None:
    http, _house = lakehouse
    job = _job(kind, state, 1)
    answer = http.post(f"/api/v1/host-jobs/{job.id}/stop")
    assert answer.status_code == code, answer.text
    root = operation_controls.project_root()
    assert store.asked_to_stop(root, job.id) is (code == 202)
    if code == 202:
        assert answer.json()["going"]["stopping"] is True
    assert http.post(f"/api/v1/host-jobs/{'0' * 32}/stop").status_code == 404
