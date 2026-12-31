"""Flo looks into a problem and helps to write about it: what it sees, keeps and offers."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

import pytest
import test_assistant as talking
from phlo.capabilities.model_providers import ModelUnavailable, ToolCall

from phlo_api.assistant import chat
from phlo_api.assistant.abilities import Abilities
from phlo_api.assistant.asking import Asking
from phlo_api.assistant.lookups import LookupRefused
from phlo_api.assistant.problem_help import (
    add_to_report,
    look_into,
    write_issue,
    write_solution,
)

ask = talking.ask
_commands = talking._commands
Ask = Callable[..., dict[str, Any]]
MAKES = "select sum(cty) as city from silver.orders"
ADA = {"id": "ada", "name": "Ada", "you": True}


@dataclass
class Shop(talking.Looks):
    kept: list[tuple[str, dict[str, Any], str | None]] = field(default_factory=list)
    # The rows of every query.
    rows: list[Any] = field(default_factory=list)
    ran: list[str] = field(default_factory=list)

    async def post(self, path: str, body: Mapping[str, Any], *, key: str | None = None) -> Any:
        if path.endswith("/finding"):
            self.kept.append((path, dict(body), key))
            return {}
        return await super().post(path, body)

    async def rows_of(self, sql: str, most: int) -> dict[str, Any]:
        self.ran.append(sql)
        return {"rows": self.rows[:most], "has_more": False}


def _problem(**more: Any) -> dict[str, Any]:
    return {
        "id": "p1",
        "kind": "report",
        "title": "Refunds look doubled",
        "says": "Glasgow shows 366",
        "began_at": "2026-12-28T16:40:00Z",
        "ended_at": None,
        "solved": None,
        "failed_rows": None,
        "all_rows": None,
        "check": None,
        "check_sql": None,
        "times": None,
        "due_at": None,
        "updated_at": None,
        "run_id": None,
        "all_tables": ["daily_sales"],
        "all_notes": [{"by": ADA, "at": "2026-12-28T17:00:00Z", "text": "The bank says 183"}],
        "earlier": [
            {
                "id": "p0",
                "began_at": "2026-11-12T05:00:00Z",
                "ended_at": "2026-11-12T09:00:00Z",
                "solved": "The server had moved",
                "notes": [],
            }
        ],
        "finding": None,
        **more,
    }


CHANGE = {
    "commit": "abc123",
    "at": "2026-12-28T16:40:00Z",
    "by": "Sam",
    "about": "Add refunds",
    "path": "daily_sales.sql",
    "asset_id": "daily_sales",
    "lines": "+left join refunds",
}


def _shop(**problem: Any) -> Shop:
    changes = {"items": [CHANGE]}
    table = talking._table("gold.daily_sales", {"city": None})
    orders = talking._table("silver.orders", {"id": None, "cty": None})
    return Shop(
        {
            **talking._lakehouse().answers,
            "assets/daily_sales": {**table, "dependencies": [["orders"]]},
            "assets/orders": {**orders, "last_materialization_at": "2026-12-30T05:00:00Z"},
            "transform": {"models": [{"path": "daily_sales.sql", "asset_id": "daily_sales"}]},
            "transform/models/daily_sales/source": {
                "path": "daily_sales.sql",
                "sql": MAKES,
                "fixed_because": None,
            },
            "problems/p1": _problem(**problem),
            "problems/p1/changes": changes,
            "problems/changes": changes,
        }
    )


def _says(tool: str = "say_what_you_found", **given: Any) -> tuple[ToolCall, ...]:
    found = {"headline": "Refunds count double.", "why": "", "evidence": [], "needs": "", **given}
    return (ToolCall("end", tool, found),)


def _heard(model: talking.Model) -> str:
    """What the last tool said to it."""
    return [turn.text for turn in model.asked[-1].turns if turn.who == "tool"][-1]


def _alone(job: Callable[[Asking], Any]) -> Callable[[Asking], Any]:
    """The job where the project has nobody for the chat."""

    def run(asking: Asking) -> Any:
        asking.assistant = replace(asking.assistant, chat=None)
        return job(asking)

    return run


def test_it_looks_until_it_knows_and_names_only_places_that_it_saw(ask: Ask) -> None:
    look = ToolCall("c1", "look_at_table", {"table": "gold.daily_sales"})
    says = _says(
        why="The change\n joins twice.",
        evidence=[
            {"says": "Sam changed it", "source": "[S4]"},
            {"says": "It was built", "source": "S2"},
            {"says": "I just know", "source": "S99"},
            {"says": "", "source": "S1"},
        ],
    )
    model, shop = talking.Model([(look,), says]), _shop()
    found = ask(look_into, model, shop, problem_id="p1", text="Since Monday")

    sources = [one["source"] for one in found["finding"]["evidence"]]
    assert sources == [
        {"kind": "change", "of": "abc123"},
        {"kind": "table", "of": "daily_sales"},
        None,
    ]
    assert found["finding"]["why"] == "The change joins twice."
    first = model.asked[0].turns[0].text
    for said in ("Refunds look doubled", "The bank says 183", "The server had moved", "Since Mon"):
        assert said in first
    # A second look at the same place has the number that it had.
    assert _heard(model).startswith("[S2]\n")
    [(path, body, key)] = shop.kept
    assert path == "problems/p1/finding"
    assert (body["headline"], body["only_me"]) == ("Refunds count double.", False)
    assert body["ask"] == key


def test_a_look_that_stays_too_long_is_put_in_order_by_the_writer(ask: Ask) -> None:
    found = '{"headline": "Refunds count double.", "why": "", "evidence": [], "needs": ""}'
    model = talking.Model([*[talking._cut_off("Refunds join twice")] * 3, found])
    said = ask(look_into, model, _shop(), problem_id="p1")
    assert said["finding"]["headline"] == "Refunds count double."
    # Three tries of the chat's model and no more rounds, since each can cost a lot.
    assert [question.model for question in model.asked] == ["talker"] * 3 + ["writer"]
    assert "Refunds join twice" in model.asked[-1].turns[0].text


def test_what_rests_on_rows_is_only_for_who_asked(ask: Ask) -> None:
    query = ToolCall("c1", "run_query", {"sql": "select 1 as n"})
    says = _says(evidence=[{"says": "366 and not 183", "source": "S5"}])
    model, shop = talking.Model([(query,), says]), _shop()
    shop.rows = [[366]]
    found = ask(look_into, model, shop, problem_id="p1", settings={"show_rows": True})
    assert found["finding"]["evidence"][0]["source"] == {"kind": "query", "of": "select 1 as n"}
    assert shop.kept[0][1]["only_me"] is True


def test_the_rows_that_fail_a_check_go_out_only_when_a_setting_allows_it(ask: Ask) -> None:
    for allowed in (False, True):
        shop = _shop(kind="check", check="paid", failed_rows=2, all_rows=9, check_sql="select 2")
        shop.rows = [["Glasgow"]]
        model = talking.Model([_says()])
        ask(look_into, model, shop, problem_id="p1", settings={"show_rows": allowed})
        assert "2 rows of 9 fail the check paid" in model.seen
        assert ("Glasgow']" in model.seen, bool(shop.ran)) == (allowed, allowed)


@pytest.mark.parametrize(("may", "setting"), [(False, True), (True, False), (True, True)])
def test_the_lines_of_a_change_go_out_only_to_who_may_see_code(
    ask: Ask, may: bool, setting: bool
) -> None:
    shop, model = _shop(), talking.Model([_says()])
    asked: list[Any] = []
    get = shop.get

    async def seen(path: str, /, **given: Any) -> Any:
        if path.endswith("/changes"):
            asked.append(given["lines"])
            return {"items": [CHANGE | {"lines": CHANGE["lines"] if given["lines"] else None}]}
        return await get(path, **given)

    shop.get = seen  # ty: ignore[invalid-assignment]  # reason: to see what is asked for
    settings = {"show_files": setting}
    ask(look_into, model, shop, problem_id="p1", may=Abilities(code=may), settings=settings)
    assert asked == [may and setting]
    assert "Add refunds" in model.seen
    assert ("+left join refunds" in model.seen) == (may and setting)


def test_an_offer_waits_with_the_problem(ask: Ask) -> None:
    offer = ToolCall(
        "c1",
        "offer_edit",
        {"path": "daily_sales.sql", "find": "sum(cty)", "replace": "max(cty)", "why": "Once."},
    )
    model = talking.Model([(offer,), _says()])

    def run() -> dict[str, Any]:
        return ask(
            look_into,
            model,
            _shop(),
            problem_id="p1",
            may=Abilities(code=True),
            settings={"show_files": True},
        )

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("phlo.project_files.read_if_there", lambda *_: MAKES)
        [kept] = run()["offers"]
    assert (kept["kind"], kept["files"][0]["content"]) == ("models", MAKES.replace("sum", "max"))


@pytest.mark.parametrize("ahead", [False, True])
def test_what_agents_may_do_at_once_still_waits_for_the_button(ask: Ask, ahead: bool) -> None:
    @dataclass
    class Lets(Shop):
        """A project that lets agents do it, unless a request has to wait."""

        async def post(self, path: str, body: Mapping[str, Any], *, key: str | None = None) -> Any:
            now = await super().post(path, body, key=key)
            return {**now, "by_itself": not body["wait"]} if path == "action-requests" else now

    shop = Lets(_shop().answers)
    shop.answers["actions/table_list_create"] = {"takes": {"properties": {"env": {}}}}
    model = talking.Model([talking._plan(talking.LIST), _says()])
    found = ask(look_into, model, shop, problem_id="p1", approve_all=ahead)
    # Handed over once, for a person to decide.
    assert [asked["wait"] for asked in shop.asked_for] == [True]
    assert len(found["offers"]) == 1
    assert "so it was done" not in model.seen


def test_it_cannot_use_what_only_a_chat_has(ask: Ask) -> None:
    web = ToolCall("c1", "open_page", {"page": "home", "of": "", "how": "", "show": ""})
    model = talking.Model([(web,), _says()])
    ask(look_into, model, _shop(), problem_id="p1")
    assert "open_page" not in {tool.name for tool in model.asked[0].tools}
    assert _heard(model) == "There is no such tool."


def test_a_model_that_only_talks_is_asked_again_and_then_written_down(ask: Ask) -> None:
    said = talking._answer(headline="It moved.", why="", evidence=[], needs="The new address")
    model = talking.Model([*["It moved."] * 16, said])
    found = ask(look_into, model, _shop(), problem_id="p1")
    assert (found["finding"]["headline"], found["finding"]["needs"]) == (
        "It moved.",
        "The new address",
    )
    assert "say_what_you_found" in model.asked[1].turns[-1].text


def test_without_a_chat_the_writer_reads_what_is_known_and_can_offer_sql(ask: Ask) -> None:
    said = talking._answer(
        headline="A name.",
        why="",
        evidence=[{"says": "It is so", "source": "S1"}],
        needs="",
        edits=[{"model": "daily_sales", "find": "sum(cty)", "replace": "max(city)"}],
    )
    for may, offers in ((Abilities(code=True), 1), (Abilities(), 0)):
        model, shop = talking.Model([said, said]), _shop()
        found = ask(_alone(look_into), model, shop, problem_id="p1", may=may)
        assert found["finding"]["evidence"][0]["source"] == {"kind": "problem", "of": "p0"}
        assert len(found["offers"]) == offers
        assert len(shop.kept) == 1
    assert "[S3] orders, which it reads, was last loaded: 30 December 2026" in model.seen


def test_a_failed_load_brings_its_run_without_the_error(ask: Ask) -> None:
    shop = _shop(kind="load", title="Column cty not found", says="near 'Zoe'", run_id="r1")
    shop.answers |= talking._failed_run().answers
    model = talking.Model([_says()])
    ask(look_into, model, shop, problem_id="p1", settings={"show_errors": False})
    assert "[S2] Its latest run." in model.seen
    assert "Zoe" not in model.seen


def test_the_answer_stays_when_it_cannot_be_kept(ask: Ask) -> None:
    class Closed(Shop):
        async def post(self, path: str, body: Mapping[str, Any], *, key: str | None = None) -> Any:
            raise LookupRefused("The database is away.")

    shop = Closed(_shop().answers)
    found = ask(look_into, talking.Model([_says()]), shop, problem_id="p1")
    assert found["finding"]["headline"] == "Refunds count double."


def test_an_issue_has_no_rows_and_nothing_that_was_found_in_them(ask: Ask) -> None:
    finding = {
        "at": "2026-12-28T18:00:00Z",
        "headline": "Glasgow is 366.",
        "why": "",
        "evidence": [],
        "needs": "",
        "ask": None,
        "only_you": True,
    }
    shop = _shop(check_sql="select 2", finding=finding)
    shop.rows = [["Glasgow"]]
    said = {"title": "Refunds  double", "wrong": "They do.\n", "known": ["Two joins", " "]}
    model = talking.Model([talking._answer(**said, needed=[])])
    found = ask(write_issue, model, shop, problem_id="p1", settings={"show_rows": True})
    assert (found["title"], found["text"]) == (
        "Refunds double",
        "They do.\n\nWhat we know:\n\n- Two joins",
    )
    assert shop.ran == [] and "Glasgow is 366." not in model.seen
    assert shop.kept == []


def test_a_solution_is_written_from_what_was_done(ask: Ask) -> None:
    finding = {
        "at": "2026-12-28T18:00:00Z",
        "headline": "The join is double.",
        "why": "",
        "evidence": [{"says": "Two joins", "source": None}],
        "needs": "",
        "ask": "a1",
        "only_you": False,
    }
    shop = _shop(finding=finding)
    offer = {
        "kind": "models",
        "files": [{"path": "daily_sales.sql"}],
        "job": "j1",
        "change": "c1",
        "dismissed": False,
    }
    shop.answers["assistant/asks/a1"] = {"result": {"offers": [offer]}}
    model = talking.Model([talking._answer(text=" Fixed. ")])
    assert ask(write_solution, model, shop, problem_id="p1")["text"] == "Fixed."
    for said in ("Since it began, people changed", "The join is double", "They pressed it"):
        assert said in model.seen


def test_a_report_gets_facts_and_nothing_is_offered(ask: Ask) -> None:
    facts = [{"says": "Its SQL changed", "source": "S2"}]
    model = talking.Model([_says("add_to_the_report", facts=facts)])
    found = ask(add_to_report, model, _shop(), asset_id="daily_sales", text="Refunds doubled")
    assert found["facts"] == [
        {"says": "Its SQL changed", "source": {"kind": "change", "of": "abc123"}}
    ]
    assert not [tool.name for tool in model.asked[0].tools if tool.name.startswith("offer_")]

    model = talking.Model([talking._answer(facts=facts)])
    found = ask(_alone(add_to_report), model, _shop(), asset_id="daily_sales", text="Doubled")
    assert len(found["facts"]) == 1


def test_the_chat_goes_on_about_a_problem(ask: Ask) -> None:
    model = talking.Model(["Yes."])
    ask(chat.answer, model, _shop(), text="Sure?", about={"problem": "p1"})
    assert "The bank says 183" in model.asked[0].turns[-1].text


def test_a_problem_that_someone_may_not_see_is_not_looked_into(ask: Ask) -> None:
    with pytest.raises((LookupRefused, ModelUnavailable)):
        ask(look_into, talking.Model([]), _shop(), problem_id="other")


def test_it_reads_what_the_check_asks_and_when_things_happened(ask: Ask) -> None:
    fails = "select * from silver.orders where id % 7 = 0"
    shop = _shop(kind="check", check="orders_ok", check_sql=fails, failed_rows=20, times=1)
    shop.answers["assets/orders"]["last_materialization_at"] = None
    # A table that loads day by day has no load of the whole table.
    shop.answers["assets/orders"]["materializations"] = [
        {"timestamp": "2026-12-29T05:00:00Z"},
        {"timestamp": "2026-12-30T05:00:00Z"},
    ]
    said = talking._answer(headline="It is wrong.", why="", evidence=[], needs="", edits=[])
    model = talking.Model([said])
    ask(_alone(look_into), model, shop, problem_id="p1")
    seen = model.seen
    assert fails in seen and "One load found it." in seen
    assert "began at 28 December 2026 16:40 UTC" in seen
    assert "was last loaded: 30 December 2026 05:00 UTC, a part of it" in seen
    # Its rows stay here until a setting lets them go.
    assert not shop.ran


@pytest.mark.parametrize("text", [None, "It has a new address"])
def test_another_look_is_a_fresh_one_unless_someone_answers_the_last(
    ask: Ask, text: str | None
) -> None:
    found = {
        "headline": "The server moved.",
        "why": "",
        "evidence": [],
        "needs": "The new address",
        "at": "2026-12-28T17:00:00Z",
        "only_you": False,
        "ask": None,
    }
    model = talking.Model([_says()])
    ask(look_into, model, _shop(finding=found), problem_id="p1", text=text)
    assert ("The server moved." in model.seen) == bool(text)


@pytest.mark.parametrize("allowed", [True, False])
def test_what_is_made_of_a_private_find_is_private_too(ask: Ask, allowed: bool) -> None:
    found = {
        "headline": "Glasgow is 366.",
        "why": "",
        "evidence": [],
        "needs": "Is that right?",
        "at": "2026-12-28T17:00:00Z",
        "only_you": True,
        "ask": None,
    }
    model, shop = talking.Model([_says()]), _shop(finding=found)
    settings = {"show_rows": allowed}
    ask(look_into, model, shop, problem_id="p1", text="No, 183", settings=settings)
    assert ("Glasgow is 366." in model.seen) == allowed
    assert shop.kept[0][1]["only_me"] is allowed
