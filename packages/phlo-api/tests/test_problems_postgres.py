"""Problems from beginning to end, over an orchestrator that declares a read model."""

from __future__ import annotations

import itertools
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg2
import pytest
import test_v1_run_activity as activity_api
from phlo.capabilities import AuthPrincipal
from phlo.capabilities.orchestrator_reads import (
    OrchestratorCheck,
    OrchestratorCheckExecution,
    OrchestratorJob,
    OrchestratorMaterialization,
    OrchestratorSchedule,
)
from phlo.table_checks import TableCheck
from testcontainers.community.postgres import PostgresContainer

from phlo_api import activity, database
from phlo_api.api import v1, v1_problems
from phlo_api.checks_after_change import CheckView
from phlo_api.problems import again, changes, checks, kept, pauses, watching

pytestmark = pytest.mark.integration
DOWN = activity_api.DOWN
lakehouse = activity_api.lakehouse
airflowish = activity_api.airflowish
client = activity_api.client
_starts_now = activity_api._each_test_starts_now
_keys = itertools.count()


@pytest.fixture(scope="module")
def postgres() -> Iterator[str]:
    with PostgresContainer("postgres:18-alpine", password="test") as container:
        yield container.get_connection_url(driver=None)


class House:
    """The lakehouse as one person sees it, and what they do about its problems."""

    def __init__(self, http: Any, house: Any) -> None:
        self.http, self.house, self.subject = http, house, "ana"
        self.checks: list[OrchestratorCheckExecution] = []
        self.running = {"nightly": True}
        self.late_after: int | None = None
        self.writes: list[OrchestratorMaterialization] = []
        listed = house.list_assets

        async def assets() -> list[Any]:
            return [
                replace(
                    asset,
                    checks=(OrchestratorCheck(name="has_an_order", description="It has an order"),),
                    freshness_fail_seconds=self.late_after if asset.key == ("shop_0",) else None,
                    deps=(("shop_0",),) if asset.key == ("finance_0",) else (),
                    job_ids=("nightly",) if asset.key == ("finance_0",) else asset.job_ids,
                )
                for asset in await listed()
            ]

        async def results(asset_key: Any, *, limit: int) -> list[Any]:
            return [one for one in self.checks if tuple(one.asset_key) == tuple(asset_key)]

        async def jobs() -> list[Any]:
            return [
                OrchestratorJob(job_id="phlo_orders", assets=(("shop_0",), ("shop_1",))),
                OrchestratorJob(job_id="nightly", assets=(("finance_0",),)),
            ]

        async def schedules() -> list[Any]:
            return [
                OrchestratorSchedule(schedule_id=one, job_id=one, running=running, cron="0 6 * * *")
                for one, running in self.running.items()
            ]

        async def turn(schedule_id: str, running: bool) -> Any:
            self.running[schedule_id] = running
            return next(one for one in await schedules() if one.schedule_id == schedule_id)

        async def writes(_: Any, *, limit_per_asset: int) -> list[Any]:
            return self.writes

        house.model.list_assets = assets
        house.model.list_materializations = writes
        house.model.list_check_executions = results
        house.model.list_jobs = jobs
        house.model.list_schedules = schedules
        house.model.set_schedule_running = turn

    def loaded(self, run_id: str, asset: str, minutes_ago: float) -> None:
        """Place a load that worked, with what it wrote."""
        self.house.ran(run_id, asset, minutes_ago)
        run = self.house.runs[-1]
        # The orchestrator lists the newest write first.
        self.writes.insert(0, OrchestratorMaterialization((asset,), run_id, run.ended_at, run))

    def checked(self, run_id: str, asset: str, minutes_ago: float, failed_rows: int) -> None:
        """Place what the check of a table found after a load that worked."""
        self.house.ran(run_id, asset, minutes_ago)
        run = self.house.runs[-1]
        self.checks.append(
            OrchestratorCheckExecution(
                asset_key=(asset,),
                check_name="has_an_order",
                run_id=run_id,
                timestamp=run.ended_at,
                status="FAILED" if failed_rows else "SUCCEEDED",
                run=run,
                passed=not failed_rows,
                severity="WARN",
                metadata={"failed_count": failed_rows},
            )
        )

    def look(self) -> None:
        """Have the next page look at the lakehouse again."""
        activity.forget()
        checks.forget()
        with database.transaction() as connection, connection.cursor() as cur:
            cur.execute("UPDATE phlo.problem_look SET observed_at=observed_at-interval '1 hour'")

    def listed(self, more: str = "") -> list[dict[str, Any]]:
        self.look()
        return activity_api._get(self.http, f"problems{more}")["items"]

    def one(self, problem_id: str) -> dict[str, Any]:
        return activity_api._get(self.http, f"problems/{problem_id}")

    def ask(
        self, path: str, body: Any = None, *, method: str = "POST", key: str = "", status: int = 200
    ) -> dict[str, Any]:
        response = self.http.request(
            method,
            f"/api/v1/problems{path}?env=prod",
            json=body if body is not None else {},
            headers={"Idempotency-Key": key or f"key-{next(_keys)}"},
        )
        assert response.status_code == status, response.text
        return response.json()


@pytest.fixture
def shop(lakehouse, postgres, monkeypatch) -> House:
    http, house = lakehouse
    with psycopg2.connect(postgres) as connection, connection.cursor() as cur:
        cur.execute("DROP SCHEMA IF EXISTS phlo CASCADE")
    monkeypatch.setenv("PHLO_RUN_EVIDENCE_DB_URL", postgres)
    database.initialize_database()
    found = House(http, house)

    def someone(_request: Any) -> AuthPrincipal:
        return AuthPrincipal(
            subject=found.subject, principal_type="user", email=f"{found.subject}@example.com"
        )

    monkeypatch.setattr(database, "get_request_principal", someone)
    monkeypatch.setattr(
        v1_problems,
        "require_scope",
        lambda *_: {"subject": found.subject, "scopes": ["lakehouse:operate"]},
    )
    monkeypatch.setattr(watching, "_FRESH", timedelta(seconds=10))
    checks.forget()
    return found


def _titles(problems: list[dict[str, Any]]) -> list[tuple[str, str]]:
    return [(one["kind"], one["title"]) for one in problems]


def test_loads_that_fail_for_one_reason_are_one_problem_until_all_have_loaded(shop) -> None:
    shop.house.ran("s0", "shop_0", 30, failed=DOWN.format("0"))
    shop.house.ran("s1", "shop_1", 29, failed=DOWN.format("1"))
    [problem] = shop.listed()
    assert _titles([problem]) == [("load", "shop-db did not answer")]
    assert (problem["tables"], problem["table_count"]) == (["shop_0", "shop_1"], 2)
    assert problem["taker"] is None and problem["ended_at"] is None

    shop.house.ran("s0-later", "shop_0", 10)
    [still] = shop.listed()
    assert still["id"] == problem["id"] and still["ended_at"] is None
    # What it held up stays known, also when one of them has loaded.
    assert still["table_count"] == 2

    shop.house.ran("s1-later", "shop_1", 5)
    assert shop.listed() == []
    [over] = shop.listed("?state=over")
    assert over["id"] == problem["id"] and over["ended_at"] is not None
    assert over["ended_by"] is None


def test_the_same_failure_later_is_another_problem_with_the_notes_of_before(shop) -> None:
    shop.house.ran("s0", "shop_0", 50, failed=DOWN.format("0"))
    [first] = shop.listed()
    shop.ask(f"/{first['id']}/take")
    shop.ask(f"/{first['id']}/notes", {"text": "The host had moved it."}, status=201)
    shop.house.ran("s0-later", "shop_0", 40)
    assert shop.listed() == []

    shop.house.ran("again", "shop_0", 5, failed=DOWN.format("0"))
    [second] = shop.listed()
    assert second["id"] != first["id"] and second["taker"] is None
    [before] = shop.one(second["id"])["earlier"]
    assert before["id"] == first["id"] and before["taker"]["name"] == "ana@example.com"
    assert [note["text"] for note in before["notes"]] == ["The host had moved it."]


def test_a_check_that_fails_without_stopping_the_load_is_a_problem(shop) -> None:
    shop.checked("c0", "shop_0", 40, 0)
    assert shop.listed() == []
    shop.checked("c1", "shop_0", 30, 5)
    shop.checked("c2", "shop_0", 20, 12)
    [problem] = shop.listed()
    assert _titles([problem]) == [("check", "12 rows fail “It has an order”")]
    assert (problem["failed_rows"], problem["times"]) == (12, 2)
    assert problem["began_at"] < shop.checks[-1].timestamp.isoformat()

    shop.checked("c3", "shop_0", 10, 0)
    assert shop.listed() == []


def test_a_late_table_is_a_problem_until_it_has_loaded(shop) -> None:
    shop.late_after = 1800
    shop.loaded("s0", "shop_0", 50)
    [late] = shop.listed()
    assert _titles([late]) == [("late", "shop_0 is late")]
    updated, due = (datetime.fromisoformat(late[one]) for one in ("updated_at", "due_at"))
    assert due - updated == timedelta(minutes=30)
    assert late["began_at"] == late["due_at"]

    shop.loaded("s0-later", "shop_0", 1)
    assert shop.listed() == []
    [over] = shop.listed("?state=over")
    assert over["id"] == late["id"] and over["ended_by"] is None


def test_a_check_can_be_run_again_without_a_load(shop, monkeypatch) -> None:
    shop.checked("c1", "shop_0", 30, 12)
    [problem] = shop.listed()
    path = f"/{problem['id']}/check"
    shop.ask(path, status=409)  # Only a load can run one that is no SQL.

    async def as_sql(*_: Any) -> TableCheck:
        return TableCheck("has_an_order", "It has an order", "SELECT 1")

    rows = iter((3, 0))

    async def run(*_: Any) -> CheckView:
        left = next(rows)
        return CheckView(name="has_an_order", about="It has an order", passed=not left, rows=left)

    monkeypatch.setattr(again, "check_of", as_sql)
    monkeypatch.setattr(again, "run_again", run)
    assert shop.ask(path)["title"] == "3 rows fail “It has an order”"
    # The result of the last load is older than that.
    assert _titles(shop.listed()) == [("check", "3 rows fail “It has an order”")]
    over = shop.ask(path)
    # What it was about stays known.
    assert over["ended_at"] is not None and over["failed_rows"] == 3
    assert shop.listed() == []
    shop.checked("c2", "shop_0", -1, 4)
    [later] = shop.listed()
    assert _titles([later]) == [("check", "4 rows fail “It has an order”")]
    # The loads that failed before it was over belong to the one before.
    assert later["began_at"] > over["ended_at"] and later["times"] == 1
    shop.checked("c3", "shop_0", -2, 4)
    assert [one["times"] for one in shop.listed()] == [2]


def test_one_person_is_on_it_at_a_time(shop) -> None:
    shop.house.ran("s0", "shop_0", 30, failed=DOWN.format("0"))
    path = f"/{shop.listed()[0]['id']}"
    assert shop.ask(f"{path}/take")["taker"] == {
        "id": "ana",
        "name": "ana@example.com",
        "you": True,
    }
    shop.subject = "bo"
    refused = shop.ask(f"{path}/take", status=409)
    assert "ana@example.com is on it now." in refused["error"]["message"]
    shop.ask(f"{path}/let-go", status=409)
    assert shop.ask(f"{path}/take", {"instead_of": "ana"})["taker"]["id"] == "bo"
    shop.ask(f"{path}/take", {"to": "ana", "instead_of": "bo"})
    shop.subject = "ana"
    assert shop.ask(f"{path}/let-go")["taker"] is None
    people = activity_api._get(shop.http, "problems/people")["items"]
    assert [person["id"] for person in people] == ["ana", "bo"]


def test_a_change_that_is_sent_twice_is_made_once(shop) -> None:
    report = {"asset_id": "shop_0", "title": "Refunds look doubled"}
    first = shop.ask("", report, key="same", status=201)
    assert shop.ask("", report, key="same", status=201)["id"] == first["id"]
    shop.ask("", {**report, "title": "Something else"}, key="same", status=409)
    path = f"/{first['id']}/notes"
    for _ in range(2):
        shop.ask(path, {"text": "Only from Monday."}, key="note", status=201)
    [note] = shop.one(first["id"])["all_notes"]
    shop.subject = "bo"
    shop.ask(f"{path}/{note['id']}", method="DELETE", status=404)
    shop.subject = "ana"
    assert shop.ask(f"{path}/{note['id']}", method="DELETE")["all_notes"] == []


def test_a_report_stays_until_somebody_says_that_it_is_solved(shop, monkeypatch) -> None:
    sent: list[Any] = []
    monkeypatch.setattr(v1_problems, "deliver", lambda events, _root: sent.extend(events))
    shop.ask("", {"asset_id": "gone", "title": "Wrong"}, status=404)
    shop.ask("", {"asset_id": "shop_0", "title": "  "}, status=422)
    report = shop.ask(
        "", {"asset_id": "shop_0", "title": "Refunds look doubled", "says": "183"}, status=201
    )
    [alert] = sent
    assert alert.title == "ana@example.com reported a problem with shop_0: Refunds look doubled"
    assert report["watching"] and report["reporter"]["you"]
    assert _titles(shop.listed("?asset=shop_0")) == [("report", "Refunds look doubled")]
    assert shop.listed("?asset=shop_1") == []

    shop.subject = "bo"
    path = f"/{report['id']}"
    solved = shop.ask(f"{path}/solve", {"what_it_was": "It was joined twice."})
    assert (solved["solved"], solved["ended_by"]["id"]) == ("It was joined twice.", "bo")
    shop.ask(f"{path}/solve", status=409)
    again_open = shop.ask(f"{path}/reopen")
    assert (again_open["ended_at"], again_open["version"]) == (None, "2")

    shop.subject = "ana"
    news = activity_api._get(shop.http, "notifications?view=for_you")["items"]
    assert [(item["kind"], item["actor_name"]) for item in news] == [
        ("reopened", "bo@example.com"),
        ("solved", "bo@example.com"),
    ]


def test_only_a_person_closes_a_report_and_only_phlo_closes_a_failure(shop) -> None:
    shop.house.ran("s0", "shop_0", 30, failed=DOWN.format("0"))
    [problem] = shop.listed()
    refused = shop.ask(f"/{problem['id']}/solve", status=409)
    assert "closes this itself" in refused["error"]["message"]
    shop.ask(f"/{problem['id']}/reopen", {})


def test_a_regulated_project_signs_a_solved_report(shop, monkeypatch) -> None:
    from phlo_api.api import v1_admin_identity

    monkeypatch.setattr(v1_problems, "is_regulated", lambda: True)
    report = shop.ask("", {"asset_id": "shop_0", "title": "Wrong"}, status=201)
    assert report["signature_needed"]
    path = f"/{report['id']}/solve"
    shop.ask(path, {"what_it_was": "A join"}, status=422)
    asked: list[Any] = []

    class Authority:
        def consume_signature(self, signature_id: str, expected: Any) -> bool:
            asked.append(expected)
            return signature_id == "good"

    monkeypatch.setattr(v1_problems, "IdentityAuthority", Authority)
    monkeypatch.setattr(v1_admin_identity, "_identity_call", lambda call: call())
    shop.ask(path, {"what_it_was": "A join", "signature_id": "used"}, status=409)
    solved = shop.ask(path, {"what_it_was": "A join", "signature_id": "good"})
    assert solved["ended_at"] is not None
    assert (asked[-1].action, asked[-1].record_version) == ("problem.solve", report["version"])


def test_what_builds_from_it_waits_until_it_is_over(shop) -> None:
    shop.house.ran("s0", "shop_0", 30, failed=DOWN.format("0"))
    [problem] = shop.listed()
    path = f"/{problem['id']}"
    [waiting] = activity_api._get(shop.http, f"problems{path}/schedules")["items"]
    assert (waiting["schedule_id"], waiting["tables"]) == ("nightly", ["finance_0"])
    assert waiting["running"] and waiting["next_at"] is not None
    shop.ask(f"{path}/pause", {"schedule_ids": ["phlo_orders"]}, status=422)

    assert shop.ask(f"{path}/pause")["paused"] == 1
    assert shop.running == {"nightly": False}
    assert shop.ask(f"{path}/start")["paused"] == 0
    assert shop.running == {"nightly": True}

    shop.ask(f"{path}/pause")
    shop.house.ran("s0-later", "shop_0", 5)
    assert shop.listed() == []
    assert shop.http.portal.call(pauses.settle, "prod") == []
    assert shop.running == {"nightly": True}


def test_a_schedule_waits_for_every_problem_that_paused_it(shop) -> None:
    shop.house.ran("s0", "shop_0", 30, failed=DOWN.format("0"))
    [failure] = shop.listed()
    report = shop.ask("", {"asset_id": "shop_0", "title": "Wrong"}, status=201)
    for one in (failure, report):
        assert shop.ask(f"/{one['id']}/pause")["paused"] == int(one is failure)
    shop.house.ran("s0-later", "shop_0", 5)
    assert _titles(shop.listed()) == [("report", "Wrong")]
    assert shop.http.portal.call(pauses.settle, "prod") == []
    assert shop.running == {"nightly": False}
    assert shop.one(report["id"])["paused"] == 1
    shop.ask(f"/{report['id']}/solve")
    assert shop.running == {"nightly": True}


def test_a_schedule_that_somebody_starts_by_hand_is_theirs_again(shop) -> None:
    shop.house.ran("s0", "shop_0", 30, failed=DOWN.format("0"))
    [problem] = shop.listed()
    shop.ask(f"/{problem['id']}/pause")
    kept.let_go("prod", "nightly")
    assert shop.one(problem["id"])["paused"] == 0
    shop.house.ran("s0-later", "shop_0", 5)
    shop.listed()
    shop.http.portal.call(pauses.settle, "prod")
    assert shop.running == {"nightly": False}


def test_what_was_found_stays_while_the_orchestrator_is_away(shop, monkeypatch) -> None:
    shop.house.ran("s0", "shop_0", 30, failed=DOWN.format("0"))
    [problem] = shop.listed()

    async def away(*_: Any, **__: Any) -> None:
        raise v1.BackendUnavailableError("The orchestrator is away.")

    monkeypatch.setattr(watching, "read_scene", away)
    monkeypatch.setattr(v1_problems, "inventory", away)
    [still] = shop.listed()
    assert still["id"] == problem["id"]


def test_the_latest_problem_of_a_reason_can_be_asked_for(shop) -> None:
    shop.house.ran("s0", "shop_0", 50, failed=DOWN.format("0"))
    [first] = shop.listed()
    shop.house.ran("s0-later", "shop_0", 40)
    assert shop.listed() == []
    shop.house.ran("again", "shop_0", 5, failed=DOWN.format("0"))
    [second] = shop.listed()

    of_reason = f"?state=all&reason={first['reason_id']}"
    assert [one["id"] for one in shop.listed(of_reason)] == [second["id"], first["id"]]
    assert shop.listed("?state=all&reason=another") == []


def test_a_problem_shows_what_changed_in_the_code_that_its_table_is_built_from(
    shop, monkeypatch
) -> None:
    asked = []
    change = changes.FileChange(
        commit="abc",
        at=datetime(2026, 12, 28, tzinfo=UTC),
        by="Sam",
        about="Take refunds off",
        path="shop_0.sql",
        asset_id="shop_0",
    )

    def before(_root: Any, assets: list[str], at: datetime) -> list[changes.FileChange]:
        asked.append((assets, at))
        return [change]

    monkeypatch.setattr(changes, "changes_before", before)
    report = shop.ask("", {"asset_id": "finance_0", "title": "Doubled", "says": ""}, status=201)
    found = activity_api._get(shop.http, f"problems/{report['id']}/changes")

    assert [(one["about"], one["asset_id"]) for one in found["items"]] == [
        ("Take refunds off", "shop_0")
    ]
    assert asked == [(["finance_0", "shop_0"], datetime.fromisoformat(report["began_at"]))]

    monkeypatch.setattr(changes, "lines_of", lambda _root, one: f"+{one.path}")
    found = activity_api._get(shop.http, "problems/changes?asset=finance_0&lines=true")
    assert [one["lines"] for one in found["items"]] == ["+shop_0.sql"]
    assert asked[-1][0] == ["finance_0", "shop_0"]


def test_what_was_found_is_for_everyone_unless_it_rests_on_rows(shop) -> None:
    report = shop.ask(
        "",
        {"asset_id": "shop_0", "title": "Doubled", "facts": ["Its SQL changed", "It is late"]},
        status=201,
    )
    [note] = report["all_notes"]
    assert (note["by_assistant"], note["text"]) == (True, "Its SQL changed\nIt is late")
    assert report["finding"] is None

    path = f"/{report['id']}/finding"
    evidence = [{"says": "Two joins", "source": {"kind": "change", "of": "abc"}}]
    found = {"headline": "A join.", "evidence": evidence, "ask": "a1"}
    mine = shop.ask(path, found, status=201)["finding"]
    assert (mine["headline"], mine["ask"], mine["evidence"]) == ("A join.", "a1", evidence)
    shop.subject = "ben"
    theirs = shop.one(report["id"])["finding"]
    assert (theirs["by"]["you"], theirs["ask"], theirs["headline"]) == (False, None, "A join.")

    shop.ask(path, {**found, "only_me": True}, status=201)
    seen = shop.one(report["id"])["finding"]
    assert (seen["only_you"], seen["from_assistant"]) == (True, True)
    shop.subject = "ana"
    assert shop.one(report["id"])["finding"] is None
