"""What ``phlo run`` says at the end, on every orchestrator."""

from __future__ import annotations

import pytest

from phlo.cli import run_result
from phlo.runs.tree import Cause

_SAME = "(not retried: the same input fails the same way on every attempt)"


@pytest.fixture
def said(monkeypatch, capsys):
    """Everything the function printed; the run's journal names no cause unless a test sets one."""
    monkeypatch.setattr(run_result, "_cause", lambda *_: None)

    def read() -> str:
        printed = capsys.readouterr()
        return printed.out + printed.err

    return read


def test_days_names_a_few_and_counts_many():
    assert run_result.days([]) is None
    assert run_result.days(["2025-03-04", "2025-03-03"]) == "2025-03-03, 2025-03-04"
    many = [f"2025-03-0{day}" for day in range(1, 8)]
    assert run_result.days(many) == "7, 2025-03-01 to 2025-03-07"


def test_every_asset_is_named_in_words(said):
    assert run_result.running("*") == "Running all assets"
    assert run_result.running(None) == "Running assets"
    run_result.say_ran("*", assets=10, rows=1000)
    run_result.say_failed("*", ["it broke"])
    text = said()
    assert "All assets loaded" in text
    assert "The run of all assets failed" in text
    assert "*" not in text


def test_failed_checks_that_blocked_nothing_are_counted_and_named(said):
    run_result.say_ran("orders", checks=[True, False], failed=["positive of orders"])
    text = said()
    assert "1 passed, 1 failed and blocked nothing" in text
    assert "positive of orders" in text


def test_several_causes_say_once_why_none_was_retried(said):
    run_result.say_failed("*", [f"a: no file {_SAME}", f"b: 1 of 44 rows failed {_SAME}"])
    lines = [line.strip() for line in said().splitlines()]
    at = next(i for i, line in enumerate(lines) if line.startswith("Cause"))
    assert lines[at].endswith("a: no file")
    assert lines[at + 1] == "b: 1 of 44 rows failed"
    assert lines[at + 2] == "not retried: the same input fails the same way on every attempt"


def test_a_run_that_did_not_go_live_says_where_it_failed(said, monkeypatch):
    cause = Cause("orders", None, "ValueError", "no such column", file="domains/a.py", line=7)
    monkeypatch.setattr(run_result, "_cause", lambda *_: cause)
    run_result.say_not_live("orders", "wap-1", "run_failed", run_id="abcdef1234567890")
    text = said()
    assert "orders did not go live" in text
    assert "ValueError: no such column" in text
    assert "domains/a.py:7" in text
    assert "phlo why orders" in text


def test_an_error_keeps_the_rows_it_names_and_not_its_advice(said, monkeypatch):
    message = "PhloConfigError (PHLO-005): no such column\nRows that failed a:\n  id=1\n\nSuggested"
    cause = Cause("orders", None, "PhloConfigError", message)
    monkeypatch.setattr(run_result, "_cause", lambda *_: cause)
    run_result.say_failed("orders", [], run_ids=["abcdef1234567890"])
    text = said()
    assert "Cause   PhloConfigError (PHLO-005): no such column" in text
    assert "id=1" in text
    assert "Suggested" not in text


def test_a_run_that_waits_for_approval_is_no_failure(said):
    run_result.say_not_live("orders", "wap-1", "approval_required")
    text = said()
    assert "orders waits for approval" in text
    assert "phlo wap approve wap-1" in text
    assert "failed" not in text
