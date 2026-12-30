"""A run on a private copy is on record, but is no part of the live tables' history."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest

from phlo.runs import journal
from phlo.runs.diff import earlier_good_runs
from phlo.runs.render import render_runs
from phlo.runs.tree import build_run_tree
from phlo.runs.why import explain, find_subject

if TYPE_CHECKING:
    from pathlib import Path

LIVE, TRY = "11111111-live", "22222222-try"


def _events(run: str, minute: int, *, failed: bool, private: bool) -> list[dict[str, Any]]:
    base = {
        "severity": "error" if failed else "info",
        "outcome": "failure" if failed else "success",
        "observed_at": f"2026-12-22T10:{minute:02d}:00Z",
        "started_at": f"2026-12-22T10:{minute:02d}:00Z",
        "duration_ms": 10,
    }
    step = {"run_id": run, "asset_key": "orders", "span_id": "s"}
    events = [
        {**base, "event_id": f"{run}-1", "event": "pipeline.step", "correlation": step},
        {**base, "event_id": f"{run}-2", "event": "pipeline.run", "correlation": {"run_id": run}},
    ]
    if private:
        mark = {"event_id": f"{run}-0", "event": "run.private", "correlation": {"run_id": run}}
        events.insert(0, {**mark, "observed_at": base["observed_at"]})
    return events


@pytest.fixture
def root(tmp_path: Path) -> Path:
    folder = tmp_path / "2026-12-22"
    folder.mkdir()
    events = _events(LIVE, 1, failed=False, private=False)
    events += _events(TRY, 2, failed=True, private=True)
    lines = "".join(json.dumps(event) + "\n" for event in events)
    (folder / "session.jsonl").write_text(lines)
    return tmp_path


def test_a_try_is_listed_only_when_asked_for(root: Path) -> None:
    assert [run.run_id for run in journal.list_runs(root)] == [LIVE]
    both = journal.list_runs(root, private=True)
    assert [(run.run_id, run.private) for run in both] == [(TRY, True), (LIVE, False)]
    mine, live = render_runs(both)
    assert "on a private copy" in mine and "on a private copy" not in live


def test_last_means_the_last_live_run_and_an_id_still_finds_the_try(root: Path) -> None:
    found = {name: journal.resolve_run(root, name) for name in ("last", "last-failed", "2222")}
    assert found["last"] and found["last"].run_id == LIVE
    assert found["last-failed"] is None
    assert found["2222"] and found["2222"].run_id == TRY


def test_why_answers_about_the_live_model_and_can_explain_the_try(root: Path) -> None:
    subject = find_subject(root, "orders")
    assert subject and subject[0].run_id == LIVE
    summary = journal.resolve_run(root, "2222")
    assert summary is not None
    steps = [command for command, _ in explain(root, summary, None).next_steps]
    assert "phlo try run orders" in steps


def test_a_live_run_is_never_compared_with_a_try(root: Path) -> None:
    tree = build_run_tree(TRY, journal.run_events(root, TRY))
    assert tree.private and [step.key for step in tree.steps] == ["orders"]
    assert [run.run_id for run in earlier_good_runs(root, tree)] == [LIVE]
