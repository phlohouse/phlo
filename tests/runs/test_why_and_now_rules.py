"""How ``phlo why`` words a cause, and which stops of a service nobody has to hear of."""

from __future__ import annotations

from typing import Any

import pytest

from phlo.runs import now, why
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
