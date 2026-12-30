"""What the Runs page counts, finds, pages through and expects next."""

from __future__ import annotations

import asyncio
import base64
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest
import test_v1_run_activity as shared

from phlo_api import activity
from phlo_api.api import v1_activity, v1_jobs
from phlo_api.errors import BackendUnavailableError

if TYPE_CHECKING:
    from collections.abc import Callable, Collection

client = shared.client
airflowish = shared.airflowish
lakehouse = shared.lakehouse
starts_now = shared._each_test_starts_now
get = shared._get

NOBODY: Any = None  # Who asks matters to the orchestrator alone, which only pretends here.


def _ids(http: Any, asked: str) -> list[str]:
    activity.forget()
    page = get(http, f"run-activity/runs?{asked}")
    assert page["total"] == len(page["items"])
    return [run["run_id"] for run in page["items"]]


@pytest.fixture
def runs(lakehouse) -> Any:
    """Four runs: two of the shop, one of finance that failed, and one that goes on."""
    http, house = lakehouse
    house.ran("aaa", "shop_0", 40)
    house.ran("bbb", "shop_1", 30)
    house.ran("ccc", "finance_0", 20, failed=shared.DOWN.format("0"))
    house.ran("ddd", "shop_2", 10)
    house.runs[-1] = replace(house.runs[-1], status="STARTED", ended_at=None)
    return http, house


@pytest.mark.parametrize(
    ("asked", "found"),
    [
        ("", ["ddd", "ccc", "bbb", "aaa"]),
        ("domain=shop", ["ddd", "bbb", "aaa"]),
        ("domain=finance", ["ccc"]),
        ("domain=nobody", []),
        ("state=failed", ["ccc"]),
        ("state=running", ["ddd"]),
        ("state=worked", ["bbb", "aaa"]),
        ("state=worked&domain=finance", []),
        ("q=BB", ["bbb"]),
        ("q=%20finance_%20", ["ccc"]),
        ("q=%20", ["ddd", "ccc", "bbb", "aaa"]),
        ("q=phlo_orders", ["ddd", "ccc", "bbb", "aaa"]),
        ("q=nothing", []),
        ("reason=other", []),
    ],
)
def test_runs_are_found_by_what_is_asked(runs, asked: str, found: list[str]) -> None:
    assert _ids(runs[0], asked) == found


def test_the_runs_of_one_reason_are_found(runs) -> None:
    [reason] = get(runs[0], "run-activity")["reasons"]
    assert _ids(runs[0], f"reason={reason['id']}") == ["ccc"]


def test_a_span_of_time_holds_its_start_and_not_its_end(runs) -> None:
    http, house = runs
    at = {run.run_id: run.created_at.isoformat().replace("+", "%2B") for run in house.runs}
    assert _ids(http, f"start={at['bbb']}&end={at['ddd']}") == ["ccc", "bbb"]


def test_pages_follow_each_other_without_a_gap_or_a_repeat(runs) -> None:
    http, _ = runs
    seen, cursor = [], ""
    for size in (3, 1):
        page = get(http, f"run-activity/runs?limit=3{cursor}")
        assert (page["total"], len(page["items"])) == (4, size)
        seen += [run["run_id"] for run in page["items"]]
        cursor = f"&cursor={page['next_cursor']}"
    assert seen == ["ddd", "ccc", "bbb", "aaa"]
    assert page["next_cursor"] is None
    # A page that holds exactly the rest is the last one.
    assert get(http, "run-activity/runs?limit=4")["next_cursor"] is None


@pytest.mark.parametrize(
    "said",
    [
        "half",
        [],
        ["2026-01-01T00:00:00+00:00", "p"],
        ["2026-01-01T00:00:00", "p", "r"],
        ["yesterday", "p", "r"],
        ["2026-01-01T00:00:00+00:00", 1, "r"],
        ["2026-01-01T00:00:00+00:00", "p", 1],
        [1, "p", "r"],
    ],
)
def test_a_cursor_that_phlo_did_not_make_is_refused(lakehouse, said: Any) -> None:
    http, _ = lakehouse
    cursor = base64.urlsafe_b64encode(json.dumps(said).encode()).decode()
    for one in (cursor, "%21%21"):
        answer = http.get(f"/api/v1/run-activity/runs?env=prod&cursor={one}")
        assert answer.status_code == 422, one


# -- the counts ------------------------------------------------------------------------------------------


def test_every_table_and_run_is_counted_once_and_by_domain(runs) -> None:
    said = get(runs[0], "run-activity")
    assert said["runs"] == {"worked": 2, "failed": 1, "running": 1, "waiting": 0, "cancelled": 0}
    tables = said["tables"]
    assert (tables["total"], tables["stopped"], tables["never_loaded"]) == (6, 1, 3)
    assert (tables["without_owner"], tables["without_description"]) == (6, 6)
    # The domain with something stopped comes first.
    assert [(row["domain"], row["tables"], row["stopped"]) for row in tables["domains"]] == [
        ("Finance", 3, 1),
        ("Shop", 3, 0),
    ]
    domains = {row["domain"]: row for row in said["domains"]}
    assert [row["domain"] for row in said["domains"]] == ["Shop", "Finance"]
    counted = {
        domain: (
            row["runs"],
            sum(bucket["runs"] for bucket in row["buckets"]),
            sum(bucket["failed"] for bucket in row["buckets"]),
        )
        for domain, row in domains.items()
    }
    assert counted == {"Shop": (3, 3, 0), "Finance": (1, 1, 1)}


@pytest.mark.parametrize(
    ("asked", "found"),
    [
        ("", 6),
        ("domain=shop", 3),
        ("domain=shop&domain=finance", 6),
        ("domain=nobody", 0),
        ("state=stopped", 1),
        ("state=stopped&domain=shop", 0),
        ("state=never_loaded", 3),
        ("owned=true", 1),
        ("owned=false", 5),
    ],
)
def test_the_tables_behind_a_count_are_listed(runs, asked: str, found: int) -> None:
    http, house = runs
    first, *rest = asyncio.run(house.list_assets())

    async def list_assets() -> list[Any]:
        return [replace(first, metadata={**first.metadata, "owner": "shop"}), *rest]

    house.model.list_assets = list_assets
    page = get(http, f"run-activity/tables?{asked}")
    assert (page["total"], len(page["items"])) == (found, found)
    page = get(http, f"run-activity/tables?limit=1&{asked}")
    assert (page["total"], len(page["items"])) == (found, min(found, 1))


@pytest.mark.parametrize(
    ("earlier", "minutes", "usual", "slow"),
    [
        # Too few runs say nothing about what is usual.
        ([10, 10], 60, None, False),
        ([60, 60, 60], 1.25, 60, False),
        ([60, 60, 60], 2, 60, True),
        # One that took as long before is no reason to worry.
        ([60, 60, 300], 4, 60, False),
        ([1, 1, 1], 0.25, 1, False),
    ],
)
def test_a_run_is_slow_only_against_its_own_past(
    lakehouse, earlier: list[int], minutes: float, usual: float | None, slow: bool
) -> None:
    http, house = lakehouse
    for number, seconds in enumerate(earlier):
        house.ran(f"old{number}", "shop_0", 300 + number)
        old = house.runs[-1]
        house.runs[-1] = replace(old, ended_at=old.started_at + timedelta(seconds=seconds))
    # Another table's runs do not count.
    house.ran("other", "shop_1", 200)
    house.ran("now", "shop_0", minutes)
    house.runs[-1] = replace(house.runs[-1], status="STARTED", ended_at=None)
    [running] = get(http, "run-activity")["running"]
    assert (running["run_id"], running["usual_seconds"], running["slow"]) == ("now", usual, slow)
    assert running["elapsed_seconds"] == pytest.approx(minutes * 60, abs=10)


# -- what comes next ----------------------------------------------------------------------------------------


@pytest.fixture
def schedules(lakehouse, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Any]:
    """Set what the orchestrator starts by itself; ``orders`` loads two tables."""
    http, _ = lakehouse

    def use(*items: Any, failure: Exception | None = None, off: Collection[str] = ()) -> Any:
        async def job_data(*_args: Any) -> Any:
            if failure is not None:
                raise failure
            return None, list(items), {("here", "orders"): {("shop_0",), ("shop_1",)}}

        monkeypatch.setattr(v1_jobs, "_job_data", job_data)
        monkeypatch.setattr(v1_jobs, "_schedules", list)
        monkeypatch.setattr(v1_jobs, "turned_off_in", lambda _jobs: set(off))
        return http

    return use


def _schedule(cron: str | None, job: str = "orders", **more: Any) -> Any:
    kept = {"id": f"{job}_schedule", "job_id": job, "kind": "schedule", "status": "RUNNING"}
    return SimpleNamespace(**(kept | {"cron": cron, "timezone": None} | more))


def _each(*items: tuple[str, str | None]) -> Any:
    assets = [SimpleNamespace(asset_id=name, cron=cron, timezone=None) for name, cron in items]
    return SimpleNamespace(id="each", job_id="", kind="automation", status="RUNNING", assets=assets)


def test_what_loads_within_the_hour_is_counted_table_by_table(schedules) -> None:
    http = schedules(_schedule("*/30 * * * *"), _schedule("*/30 * * * *", "tidy_up"))
    said = get(http, "run-activity/upcoming")
    assert (said["count"], said["paused"]) == (6, 0)
    assert [(turn["count"], turn["names"]) for turn in said["turns"]] == [
        (3, ["shop_0", "shop_1", "tidy_up_schedule"])
    ] * 2


def test_what_is_off_or_never_starts_is_not_expected(schedules) -> None:
    http = schedules(
        _schedule("* * * * *", status="STOPPED"),
        _schedule(None),
        _schedule("not a cron"),
        _schedule("0 0 * * *", timezone="Mars/Base"),
        _each(("shop_2", None)),
    )
    said = get(http, "run-activity/upcoming")
    assert (said["count"], said["turns"], said["paused"]) == (0, [], 1)


def test_what_is_turned_off_is_not_expected(schedules) -> None:
    due = "*/30 * * * *"
    http = schedules(
        _schedule(due), _each(("shop_2", due), ("shop_3", due)), off=("shop_0", "shop_2")
    )
    said = get(http, "run-activity/upcoming")
    assert {name for turn in said["turns"] for name in turn["names"]} == {"shop_1", "shop_3"}


def test_a_load_later_today_is_listed_and_not_counted(schedules) -> None:
    at = datetime.now(UTC) + timedelta(hours=5)
    http = schedules(_each(("shop_2", f"{at.minute} {at.hour} * * *")))
    said = get(http, "run-activity/upcoming")
    assert said["count"] == 0
    [turn] = said["turns"]
    assert turn["names"] == ["shop_2"]
    assert datetime.fromisoformat(turn["at"]) == at.replace(second=0, microsecond=0)


@pytest.mark.parametrize(
    ("tables", "hours"),
    [({"shop_0"}, 5), ({"shop_2"}, 3), ({"shop_0", "shop_2"}, 3), ({"finance_0"}, None)],
)
def test_the_next_load_is_the_first_of_any_of_the_tables(
    schedules, tables: set[str], hours: int | None
) -> None:
    now = datetime.now(UTC).replace(second=0, microsecond=0)

    def cron(ahead: int) -> str:
        at = now + timedelta(hours=ahead)
        return f"{at.minute} {at.hour} * * *"

    schedules(
        _schedule(cron(2), status="STOPPED"),
        _schedule(cron(2), "tidy_up"),
        _schedule(cron(5)),
        _each(("shop_2", cron(3)), ("shop_1", None)),
    )
    found = asyncio.run(v1_activity.next_load(NOBODY, "prod", tables, frozenset()))
    assert found == (now + timedelta(hours=hours) if hours else None)


def test_an_orchestrator_that_says_nothing_of_schedules_does_not_hide_the_tables(schedules) -> None:
    schedules(failure=BackendUnavailableError("gone"))
    assert asyncio.run(v1_activity.next_load(NOBODY, "prod", {"a"}, frozenset())) is None
