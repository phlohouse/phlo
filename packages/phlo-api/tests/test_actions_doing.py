"""An action stays with the run, the query or the look that it started until that is over.

Nothing here waits: the clock is the number of seconds the code asked to sleep, and what the
API's routes answer is given by each test.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException

from phlo_api.actions import doing
from phlo_api.actions.catalogue import Call, catalogue, the_action
from phlo_api.actions.sending import MOST_BYTES, Answer
from phlo_api.errors import ConflictError
from phlo_api.main import app

HOUR = 3600.0
NO_ANSWER = Answer(503, {"error": {"code": "unavailable", "message": "The store is away."}})


class Lakehouse:
    """What the routes answer, by the seconds that went by."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.now = 0.0
        self.asked: list[Call] = []
        self.told: list[str] = []
        self.answers: Callable[[Call, float], Answer] = lambda *_: Answer(200, {})

        async def send(_request: Any, call: Call) -> Answer:
            self.asked.append(call)
            return self.answers(call, self.now)

        async def sleep(seconds: float) -> None:
            assert seconds > 0
            self.now += seconds

        monkeypatch.setattr(doing, "send", send)
        monkeypatch.setattr(doing.asyncio, "sleep", sleep)

    def do(
        self, name: str, answers: Callable[[Call, float], Answer], **given: Any
    ) -> doing.Outcome:
        self.answers = answers

        async def tell(said: str, _job: str | None) -> None:
            self.told.append(said)

        request: Any = SimpleNamespace(app=app)
        action = the_action(app, name)
        return asyncio.run(doing.do(request, action, given, was=None, tell=tell))


@pytest.fixture
def lakehouse(monkeypatch) -> Lakehouse:
    return Lakehouse(monkeypatch)


def _launch(lakehouse: Lakehouse, status_of: Callable[[str, float], Answer], *runs: str):
    """Load a table, which starts ``runs``."""

    def answers(call: Call, now: float) -> Answer:
        if call.method == "POST":
            return Answer(202, {"accepted": True, "result": {"run_ids": list(runs)}})
        return status_of(call.path.rsplit("/", 1)[-1], now)

    return lakehouse.do("run_retry", answers, env="dev", run_id="old", expected_status="FAILURE")


def _at(status: str) -> Answer:
    return Answer(200, {"run": {"status": status}})


# -- runs ----------------------------------------------------------------------------------


def test_a_step_ends_when_its_run_does(lakehouse) -> None:
    said = _launch(lakehouse, lambda _run, now: _at("success" if now >= 10 else "started"), "r1")
    assert said.done and said.said is None
    assert said.result["run_ids"] == ["r1"] and said.result["failed"] == []
    assert 10 <= lakehouse.now < 15
    assert set(lakehouse.told) == {"Running r1"}


@pytest.mark.parametrize("end", ["FAILURE", "CANCELED"])
def test_one_run_of_two_that_does_not_work_fails_the_step(lakehouse, end) -> None:
    ends = {"r1": (4, "SUCCESS"), "r2": (8, end)}
    said = _launch(
        lakehouse,
        lambda run, now: _at(ends[run][1] if now >= ends[run][0] else "QUEUED"),
        "r1",
        "r2",
        "r1",
    )
    assert not said.done and "1 of 2 runs did not work" in str(said.said)
    assert said.result["failed"] == ["r2"]
    # The one that ended is not asked about again.
    assert lakehouse.told[0] == "0 of 2 runs are over"
    assert lakehouse.told[-1] == "1 of 2 runs are over"
    assert sum(call.path.endswith("/r1") for call in lakehouse.asked) < sum(
        call.path.endswith("/r2") for call in lakehouse.asked
    )


def test_a_run_may_take_a_minute_to_appear_but_not_longer(lakehouse) -> None:
    late = _launch(lakehouse, lambda _r, now: _at("SUCCESS") if now > 50 else Answer(404, {}), "r1")
    assert late.done
    lakehouse.now = 0
    never = _launch(lakehouse, lambda *_: Answer(404, {}), "r1")
    assert not never.done and str(never.said).startswith("Run r1 did not work")
    assert 60 < lakehouse.now < 70


def test_an_outage_in_between_ends_nothing(lakehouse) -> None:
    said = _launch(lakehouse, lambda _r, now: NO_ANSWER if now < 900 else _at("SUCCESS"), "r1")
    assert said.done and said.said is None


def test_a_run_of_many_hours_goes_on_without_anyone_waiting(lakehouse) -> None:
    said = _launch(lakehouse, lambda *_: _at("STARTED"), "r1")
    assert said.done and said.said == "It still runs."
    assert 6 * HOUR <= lakehouse.now < 6 * HOUR + 10


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({"status": "success"}, "SUCCESS"),
        ({"run": {"status": "Failure"}}, "FAILURE"),
        ({"item": {"status": "queued"}}, "QUEUED"),
        ({"status": 3, "run": None}, None),
        (["success"], None),
        (None, None),
    ],
)
def test_the_state_of_a_run_is_found_in_each_form(body, status) -> None:
    assert doing._status_of(body) == status


# -- what the first answer says ------------------------------------------------------------


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        (Answer(409, {"error": {"message": "It runs already."}}), "It runs already."),
        (Answer(200, {"status": "rejected", "message": "No."}), "No."),
        (Answer(200, {"result": {"accepted": False}}), "phlo refused it."),
        (Answer(200, {"result": {"status": "conflict", "message": "Changed."}}), "Changed."),
        (Answer(500, "boom"), "boom"),
        (Answer(502, ""), "It did not work (502)."),
    ],
)
def test_a_refusal_is_never_taken_for_success(lakehouse, answer, why) -> None:
    said = lakehouse.do(
        "run_retry", lambda *_: answer, env="dev", run_id="old", expected_status="FAILURE"
    )
    assert (said.done, said.said) == (False, why)
    assert len(lakehouse.asked) == 1


@pytest.mark.parametrize(
    ("error", "why"),
    [
        (ConflictError("Later."), "Later."),
        (HTTPException(403, "Not you."), "Not you."),
        (HTTPException(403, {"message": "Not you."}), "Not you."),
        (HTTPException(403, {"reason": "role"}), "role"),
        (HTTPException(403, {"error": "denied"}), "denied"),
    ],
)
def test_an_error_becomes_a_sentence(lakehouse, error, why) -> None:
    def refuse(*_args) -> Answer:
        raise error

    said = lakehouse.do("run_retry", refuse, env="dev", run_id="old", expected_status="FAILURE")
    assert (said.done, said.said) == (False, why)


def test_an_answer_that_is_too_long_says_so_instead_of_itself() -> None:
    fits = "x" * (MOST_BYTES - 2)
    assert doing.kept(fits) == fits
    cut = doing.kept(fits + "x")
    assert cut["too_long"] is True and cut["bytes"] == MOST_BYTES + 1


# -- queries -------------------------------------------------------------------------------


def _query(lakehouse: Lakehouse, end: Answer):
    def answers(call: Call, now: float) -> Answer:
        if call.method == "POST":
            return Answer(202, {"id": "q1", "status": "queued"})
        assert "q1" in call.path
        return end if now >= 5 else Answer(200, {"id": "q1", "status": "running"})

    return lakehouse.do("query_submit", answers, env="dev", sql="DELETE FROM a", engine="duckdb")


def test_a_query_gives_the_number_of_rows_and_never_the_rows(lakehouse) -> None:
    end = {"id": "q1", "status": "completed", "said": "2 rows gone", "result": {"rows": [[7], [8]]}}
    said = _query(lakehouse, Answer(200, end))
    assert said.done and said.said == "2 rows gone"
    assert said.result == {
        "id": "q1",
        "said": "2 rows gone",
        "warning": None,
        "change": None,
        "rows": 2,
    }
    # It looks often at first and then every two seconds.
    assert 5 <= lakehouse.now < 8 and len(lakehouse.asked) < 12


@pytest.mark.parametrize(
    ("end", "why"),
    [
        (Answer(200, {"id": "q1", "status": "failed", "error": "no table"}), "no table"),
        (Answer(200, {"id": "q1", "status": "cancelled"}), "The query was stopped."),
        (NO_ANSWER, "The store is away."),
    ],
)
def test_a_query_that_did_not_complete_did_not_work(lakehouse, end, why) -> None:
    said = _query(lakehouse, end)
    assert (said.done, said.said) == (False, why)


# -- looking at the lakehouse's computer ---------------------------------------------------

HELPER = {"running": True}
SEEN = "2026-12-31T12:00:00Z"


def _look(lakehouse: Lakehouse, answers: Callable[[Call, float], Answer]):
    looks = [action for action in catalogue(app).values() if action.runs == "look"]
    name = next(action.name for action in looks if not action.schema.get("required"))
    return lakehouse.do(name, answers)


def test_a_look_waits_for_the_computer_to_answer(lakehouse) -> None:
    def answers(_call: Call, now: float) -> Answer:
        looking = now < 3
        result = None if looking else {"free": 7}
        seen = {"seen_at": None if looking else SEEN, "said": None, "result": result}
        return Answer(200, {"looking": looking, "helper": HELPER, **seen})

    said = _look(lakehouse, answers)
    assert said.done and said.result == {"free": 7}
    assert lakehouse.asked[0].path.startswith("/api/v1/host-looks/")


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        (NO_ANSWER, "The store is away."),
        (
            Answer(
                200,
                {
                    "looking": False,
                    "seen_at": SEEN,
                    "said": "No Docker.",
                    "result": None,
                    "helper": HELPER,
                },
            ),
            "No Docker.",
        ),
        (
            Answer(200, {"looking": False, "seen_at": None, "helper": {"running": False}}),
            "phlo helper start",
        ),
        (Answer(200, {"looking": True, "helper": {"running": False}}), "phlo helper start"),
        (Answer(200, {"looking": True, "helper": HELPER}), "did not answer in time"),
    ],
)
def test_a_look_that_sees_nothing_says_why(lakehouse, answer, why) -> None:
    said = _look(lakehouse, lambda *_: answer)
    assert not said.done and why in str(said.said)
    assert lakehouse.now <= 121
