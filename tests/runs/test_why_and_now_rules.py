"""How ``phlo why`` words a cause, and which stops of a service nobody has to hear of."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest

from phlo.runs import now, why
from phlo.runs.diff import Change, RunDiff
from phlo.runs.journal import RunSummary
from phlo.runs.services import ServiceEvent, ServiceReport
from phlo.runs.tree import Attempt, Cause, Node, RunTree, Step


@pytest.mark.parametrize(
    ("more", "said"),
    [
        ({}, []),
        ({"file": "a.py"}, ["at a.py"]),
        (
            {"file": "a.py", "line": 3, "function": "load", "stage": "write"},
            ["at a.py:3 in load, during write"],
        ),
        ({"stage": "write", "line": 3}, ["during write"]),
        ({"attempts": 3, "same_error_attempts": 3}, ["the same error on all 3 attempts"]),
        ({"attempts": 3, "same_error_attempts": 2}, ["2 of 3 attempts ended in this error"]),
        ({"last_work": "a > write"}, ["last heard from the run: a > write"]),
    ],
)
def test_a_cause_is_worded_line_by_line(more: dict[str, Any], said: list[str]) -> None:
    cause = Cause("orders", more.pop("stage", None), "IOError", "disk full", **more)
    assert why._cause_lines(cause) == ["IOError: disk full", *said]


@pytest.mark.parametrize("kind", ["OutOfMemory", "ContainerStopped"])
def test_a_lost_container_is_counted_in_the_run(kind: str) -> None:
    lines = why._cause_lines(Cause("a", None, kind, "gone", attempts=2, same_error_attempts=2))
    assert lines == [f"{kind}: gone", "2 times in this run"]


@pytest.mark.parametrize(
    ("message", "service", "may"),
    [
        ("trino did not answer", "trino", True),
        ("Trino did not answer", "trino", True),
        ("trino-preview did not answer", "trino", False),
        ("nessie did not answer", "trino", False),
        ("connection refused", "trino", True),
        ("column a is null", "trino", False),
    ],
)
def test_a_service_may_explain_an_error_that_names_it_or_nothing(
    message: str, service: str, may: bool
) -> None:
    report = ServiceReport(services=["trino", "nessie"])
    tree = RunTree(run_id="a", services=report)
    assert why._may_explain(tree, Cause("a", None, None, message), service) is may
    assert why._may_explain(tree, None, service) is True


def _built(name: str, table: str | None, *, failed: bool = False) -> Step:
    children = []
    if table:
        attributes = {"table": table}
        children = [Node("commit", "e", "commit", f"wrote {table}", attributes=attributes)]
    node = Node("step", "e", name, outcome="failure" if failed else "success", children=children)
    return Step(name, [Attempt(1, node)])


def test_the_effect_says_what_was_and_was_not_written() -> None:
    steps = [
        _built("a", "raw.a", failed=True),
        _built("b", None, failed=True),
        _built("c", None),
        _built("d", None, failed=True),
    ]
    tree = RunTree(run_id="0" * 16, steps=steps)
    good = [
        RunTree(run_id="1" * 16, steps=[_built("a", "raw.a")]),
        RunTree(run_id="2" * 16, steps=[_built("b", "raw.b")]),
        RunTree(run_id="3" * 16, steps=[_built("b", "raw.b")]),
    ]
    assert why._effect(tree, good, None) == [
        "committed before the failure: wrote raw.a",
        "b: no table commit was recorded in this run",
        "raw.b was last committed by run 22222222",
        "d: no table commit was recorded in this run",
    ]
    assert why._effect(tree, good, "d") == ["d: no table commit was recorded in this run"]


def _moment(second: int) -> str:
    return f"2026-01-02T03:04:{second:02d}Z"


@pytest.mark.parametrize(
    ("event", "expected"),
    [
        (ServiceEvent("setup", "died", _moment(0), exit_code=0), True),
        (ServiceEvent("setup", "not_running", _moment(0), exit_code=0), True),
        (ServiceEvent("setup", "died", _moment(0), exit_code=1), False),
        (ServiceEvent("setup", "killed", _moment(0), exit_code=0), False),
        (ServiceEvent("trino", "killed", _moment(15)), True),
        (ServiceEvent("trino", "killed", _moment(14)), False),
        (ServiceEvent("trino", "killed", _moment(35)), True),
        (ServiceEvent("trino", "killed", _moment(36)), False),
        (ServiceEvent("nessie", "killed", _moment(25)), False),
        (ServiceEvent("trino", "killed", "damaged"), False),
        (ServiceEvent("nessie", "killed", _moment(55)), True),
    ],
)
def test_a_stop_is_expected_when_it_was_asked_for(event: ServiceEvent, expected: bool) -> None:
    asked = [
        ("damaged", _moment(59), []),
        (_moment(20), _moment(30), ["trino"]),
        (_moment(50), _moment(55), []),  # A command that stopped everything.
    ]
    assert now._expected(event, asked) is expected


NOTHING = (
    "nothing this run measured differs from the last good run, which points outside "
    "the run: the source, a service, or the code"
)


def test_guesses_start_with_services_and_leave_out_the_outcome() -> None:
    changed = [
        Change("a", "outcome", "failed", "was ok", 1e9),
        Change("a", "attempts", "3", "was 1", 3),
        *(Change("a", f"m{number}", "2", "was 1", number) for number in range(1, 9)),
    ]
    diff = RunDiff("a", "b", "", None, 1, changed=changed, code=("v1", "v2"))
    diff.new_warnings = [f"w{number}" for number in range(9)]
    once = Cause("a", None, None, "x")

    assert why._guesses(diff, once, ["trino stopped"]) == [
        "trino stopped",
        "the code is v2, and the last good run was on v1",
        *(f"a: m{8 - number} 2, was 1" for number in range(why.MAX_GUESSES)),
        *(f'warned for the first time: "w{number}"' for number in range(why.MAX_GUESSES)),
    ]
    assert why._guesses(None, once, ["trino stopped"]) == ["trino stopped"]


@pytest.mark.parametrize(
    ("attempts", "same", "lasting"), [(1, 1, False), (2, 2, True), (3, 2, False)]
)
def test_a_retry_that_failed_the_same_way_is_no_passing_fault(attempts, same, lasting) -> None:
    cause = Cause("a", None, None, "x", attempts=attempts, same_error_attempts=same)
    said = ["not a passing fault: retrying did not help"] if lasting else []
    assert why._guesses(RunDiff("a", "b", "", None, 1), cause, []) == [NOTHING, *said]


def test_services_that_went_down_are_guesses_or_ruled_out(monkeypatch) -> None:
    monkeypatch.setattr(why, "_clock", lambda moment: moment[-3:-1])
    events = [
        ServiceEvent("trino", "died", _moment(1), exit_code=1),
        ServiceEvent("nessie", "died", _moment(2), exit_code=1),
        ServiceEvent("minio", "not_running", _moment(3)),
        ServiceEvent("dagster", "out_of_memory", _moment(4), ran_the_run=True),
    ]
    tree = RunTree(run_id="a", services=ServiceReport(events=events))
    earlier = ServiceEvent("trino", "died", _moment(1), exit_code=1)
    good = RunTree(run_id="b", services=ServiceReport(events=[earlier]))

    assert why._service_guesses(tree, [good], None) == (
        ["nessie exited with code 1 at 02", "minio was not running since 03"],
        ["trino exited with code 1 in the last good run too"],
    )
    about = Cause("a", None, None, "minio did not answer")
    assert why._service_guesses(tree, [], about) == (
        ["minio was not running since 03"],
        [
            "trino exited with code 1 meanwhile, but the error is not about it",
            "nessie exited with code 1 meanwhile, but the error is not about it",
        ],
    )


def test_a_streak_of_failures_ends_at_the_last_other_run(monkeypatch) -> None:
    def summary(name: str, second: int, **more: Any) -> RunSummary:
        kept = {"finished": True, "failed": True, "has_verdict": True, "assets": ["orders"]}
        return RunSummary(name, _moment(second), **(kept | more))

    runs = [
        summary("later", 9),
        summary("now", 8),
        summary("same time", 8),
        summary("other", 7, assets=["sales"], failed=False),
        summary("before", 6),
        summary("good", 5, failed=False),
        summary("long ago", 4),
    ]
    monkeypatch.setattr(why.journal, "list_runs", lambda _root: runs)
    tree = RunTree(run_id="now", started_at=_moment(8))
    assert why._failing_since(Path(), tree, "orders") == (_moment(6), 2)
    assert why._failing_since(Path(), tree, None) == (_moment(8), 1)


def test_a_time_that_cannot_be_read_is_shown_as_it_is(monkeypatch) -> None:
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    assert why._local(_moment(5)) == "2026-01-02 03:04"
    assert why._clock(_moment(5)) == "03:04:05"
    monkeypatch.undo()
    time.tzset()
    assert (why._local("soon"), why._local("")) == ("soon", "an unknown time")
    assert why._clock("soon") == "soon"
