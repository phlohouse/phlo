"""Test how serious a line of a run looks."""

from __future__ import annotations

import pytest

from phlo.runs.lines import _level
from phlo.runs.tree import Node


@pytest.mark.parametrize(
    ("passed", "outcome", "level"),
    [(True, "success", "info"), (False, "success", "warning"), (False, "failure", "error")],
)
def test_a_check_that_passed_is_not_as_bad_as_its_failure(
    passed: bool, outcome: str, level: str
) -> None:
    node = Node(
        kind="check",
        event="quality.check",
        label="check",
        summary="unique_id",
        outcome=outcome,
        severity="warning",
        attributes={"passed": passed},
    )
    assert _level(node) == level
