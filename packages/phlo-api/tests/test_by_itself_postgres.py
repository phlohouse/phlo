"""What phlo does about problems by itself: Flo looks, and issues are made and closed."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
import test_assistant as talking
import test_issues_postgres as made_by_hand
import test_problems_postgres as problems
from phlo.asks import AskStore
from phlo.assistant import Answerer, Assistant, AssistantNotReady
from phlo.capabilities.issue_trackers import IssueTrackerError
from phlo.capabilities.model_providers import ModelEndpoint
from phlo.config_schema import AssistantConfig
from phlo.hostjobs import watches
from starlette.requests import Request

from phlo_api import database
from phlo_api.api.authentication import FLO, authenticate_own_token, headers_of_flo
from phlo_api.problems import by_itself

pytestmark = pytest.mark.integration
DOWN = problems.DOWN
postgres = problems.postgres
lakehouse = problems.lakehouse
airflowish = problems.airflowish
client = problems.client
shop = problems.shop
tracker = made_by_hand.tracker
_starts_now = problems._starts_now

ISSUES = "  make_issues: {tracker: tickets, place: till, after_hours: 0}\n"


@pytest.fixture
def lets(shop, tmp_path, monkeypatch) -> Any:
    """Write what phlo may do, and have it do what is due."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))

    def act(upkeep: str | None = None, *, waited: bool = True) -> None:
        if upkeep is not None:
            (tmp_path / "phlo.yaml").write_text(f"name: shop\nupkeep:\n{upkeep}")

        async def once() -> None:
            await by_itself.act(shop.http.app, "prod")
            while by_itself._LOOKING:
                await asyncio.gather(*by_itself._LOOKING)

        asyncio.run(once())
        if waited:
            _sql("UPDATE phlo.problem_by_itself_since SET since=since-interval '1 day'")
            asyncio.run(once())

    act.root = tmp_path  # type: ignore[attr-defined]  # reason: the tests read what it kept
    return act


def _sql(statement: str) -> None:
    with database.transaction() as connection, connection.cursor() as cur:
        cur.execute(statement)


def _last(lets: Any, name: str) -> Any:
    return watches._read(lets.root).went[name]


def _an_hour_later() -> None:
    _sql("UPDATE phlo.problem_by_itself SET at=at-interval '61 minutes'")


def test_a_problem_that_nobody_takes_gets_one_issue_that_is_closed_when_it_is_over(
    shop, tracker, lets
) -> None:
    shop.house.ran("s0", "shop_0", 30, failed=DOWN.format("0"))
    [problem] = shop.listed()
    lets(ISSUES + "  close_issues: true\n")
    lets()

    [(place, title, text)] = tracker.made
    assert (place, title) == ("till", "shop_0 could not be loaded")
    assert "The table `shop_0` could not be loaded since" in text
    # The error itself can hold anything, and nobody read this before it went out.
    assert "did not answer" in problem["title"] and "did not answer" not in text
    assert shop.one(problem["id"])["issue"] == {
        "tracker": "Shop tickets",
        "label": "T-1",
        "url": "https://tickets.example.com/1",
    }
    assert _last(lets, "make-issues").said.startswith("T-1: ")
    assert tracker.closed == []

    shop.house.ran("s0-later", "shop_0", 5)
    assert shop.listed() == []
    lets()
    lets()
    [(place, label, why)] = tracker.closed
    assert (place, label) == ("till", "T-1")
    assert why.startswith("The table loads again since ")


def test_what_people_have_in_hand_is_left_alone(shop, tracker, lets) -> None:
    shop.house.ran("s0", "shop_0", 30, failed=DOWN.format("0"))
    [problem] = shop.listed()
    shop.ask(f"/{problem['id']}/take")
    lets(ISSUES + "  close_issues: true\n")
    assert tracker.made == []

    # An issue that a person made stays open.
    path = f"problems/{problem['id']}/issue"
    made_by_hand._post(shop, path, made_by_hand.ISSUE)
    shop.house.ran("s0-later", "shop_0", 5)
    shop.listed()
    lets()
    assert tracker.closed == []


def test_older_problems_and_a_full_day_wait_for_people(shop, tracker, lets) -> None:
    shop.house.ran("s0", "shop_0", 30, failed=DOWN.format("0"))
    shop.checked("c1", "finance_0", 20, 12)
    shop.listed()
    lets(ISSUES.replace("0}", "0, most_a_day: 1}"), waited=False)
    lets(waited=False)
    assert tracker.made == []  # Both began before it was turned on.
    lets()
    lets()
    assert len(tracker.made) == 1


def test_a_refused_issue_is_tried_again_but_never_when_it_may_be_there(shop, tracker, lets) -> None:
    shop.house.ran("s0", "shop_0", 30, failed=DOWN.format("0"))
    shop.listed()
    tracker.refuses = "The till is closed."
    lets(ISSUES)
    assert (_last(lets, "make-issues").worked, _last(lets, "make-issues").said) == (
        False,
        "The till is closed.",
    )
    tracker.refuses = None
    lets()
    assert tracker.made == []  # Not before an hour is over.
    _an_hour_later()

    answer = tracker.create

    def no_answer(*_: Any) -> None:
        raise IssueTrackerError("It did not answer.", unsure=True)

    tracker.create = no_answer
    lets()
    tracker.create = answer
    _an_hour_later()
    lets()
    assert tracker.made == []


@pytest.fixture
def flo(monkeypatch) -> Any:
    """The project's models, and what a look comes to."""
    settings = AssistantConfig(enabled=True, provider="own", show_rows=True, search_web=True)
    found = SimpleNamespace(
        settings=settings, missing=None, looks=[], ends={"state": "done", "why": None}
    )

    def ready(_root: Any) -> Any:
        if found.missing:
            raise AssistantNotReady(found.missing)
        return Assistant(
            found.settings,
            Answerer("own", talking.Model(), ModelEndpoint("http://127.0.0.1:1/v1"), "one"),
        )

    def start(_kind: str, given: Any, **more: Any) -> asyncio.Task[None]:
        found.looks.append((given["problem_id"], more))
        result = {"finding": {"headline": "The server moved"}, "offers": []}

        async def end() -> None:
            more["store"].end(more["ask"], found.ends["state"], result=result, why="It broke.")

        return asyncio.create_task(end())

    monkeypatch.setattr(by_itself, "ready_assistant", ready)
    monkeypatch.setattr(by_itself.work, "start", start)
    return found


def test_flo_looks_once_and_sees_no_rows(shop, flo, lets) -> None:
    shop.house.ran("s0", "shop_0", 30, failed=DOWN.format("0"))
    [problem] = shop.listed()
    lets("  look_into: true\n")
    _an_hour_later()
    lets()

    [(looked_into, how)] = flo.looks
    assert looked_into == problem["id"]
    assert how["person"] == FLO
    allowed = how["assistant"].settings
    assert not allowed.show_rows and not allowed.search_web
    assert _last(lets, "look-into").said == "The server moved"
    assert AskStore(lets.root).find(how["ask"], FLO) is not None


def test_a_look_that_fails_is_not_begun_again(shop, flo, lets) -> None:
    flo.ends["state"] = "failed"
    shop.house.ran("s0", "shop_0", 30, failed=DOWN.format("0"))
    shop.listed()
    lets("  look_into: true\n")
    _an_hour_later()
    lets()
    assert len(flo.looks) == 1
    assert (_last(lets, "look-into").worked, _last(lets, "look-into").said) == (False, "It broke.")


def test_flo_says_what_keeps_it_from_looking(shop, flo, lets) -> None:
    shop.house.ran("s0", "shop_0", 30, failed=DOWN.format("0"))
    shop.listed()
    flo.missing = "Flo, the AI helper, is off."
    lets("  look_into: true\n")
    assert _last(lets, "look-into").said == "Flo, the AI helper, is off."

    flo.missing = None
    flo.settings = flo.settings.model_copy(update={"monthly_limit": 1000})
    store = AskStore(lets.root)
    ask = store.begin(
        env="prod",
        kind="chat",
        person="ana",
        role=None,
        chat=None,
        given={},
        provider="own",
        model="one",
    )
    store.end(ask, "done", read=900, wrote=100)
    lets()
    assert "limit of tokens" in _last(lets, "look-into").said
    assert flo.looks == []


def test_what_flo_found_and_offers_is_for_those_who_may_change_the_project(
    shop, monkeypatch
) -> None:
    from phlo_api.api import v1_problems

    shop.house.ran("s0", "shop_0", 30, failed=DOWN.format("0"))
    [problem] = shop.listed()
    found = {
        "by": FLO,
        "at": datetime.now(UTC).isoformat(),
        "headline": "The server moved",
        "why": "",
        "evidence": [],
        "needs": "",
        "requests": [],
        "only_me": False,
        "ask": "abc",
    }
    with database.transaction() as connection, connection.cursor() as cur:
        v1_problems.store.set_finding(cur, "prod", problem["id"], found)
    for may, ask in ((True, "abc"), (False, None)):
        monkeypatch.setattr(v1_problems, "has_scope", lambda *_, may=may: may)
        seen = shop.one(problem["id"])["finding"]
        assert (seen["by"]["name"], seen["ask"]) == ("Flo", ask)
        assert not seen["by"]["you"]


def _request(headers: dict[str, str]) -> Request:
    sent = [(name.encode(), value.encode()) for name, value in headers.items()]
    return Request({"type": "http", "headers": sent})


def test_only_this_process_can_be_flo_and_flo_is_no_administrator(monkeypatch) -> None:
    result = authenticate_own_token(_request(headers_of_flo()))
    assert result is not None and result.principal is not None
    assert result.principal.subject == FLO
    assert "admin" not in result.principal.attributes["scopes"].split()

    assert authenticate_own_token(_request({"authorization": "Bearer other"})) is None
    assert authenticate_own_token(_request({})) is None
    monkeypatch.setattr("phlo_api.api.authentication.is_regulated", lambda: True)
    assert authenticate_own_token(_request(headers_of_flo())) is None
