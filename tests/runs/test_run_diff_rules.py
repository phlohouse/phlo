"""What counts as a difference between two runs, and which runs may be compared."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from phlo.runs import diff
from phlo.runs.code_version import CodeVersion
from phlo.runs.journal import RunSummary
from phlo.runs.tree import Attempt, Node, RunTree, Step


def node(kind: str, label: str, **more: Any) -> Node:
    return Node(kind=kind, event="e", label=label, **more)


def run(name: str, *children: Node, **more: Any) -> RunTree:
    """A run of the step ``orders`` with these pieces of work in its last try."""
    first = node("step", "orders", outcome="failure")
    last = node("step", "orders", children=list(children), **more)
    return RunTree(run_id=name, steps=[Step("orders", [Attempt(1, first), Attempt(2, last)])])


def test_every_piece_of_work_is_named_and_measured() -> None:
    write = node(
        "stage",
        "write",
        outcome="failure",
        duration_ms=20,
        attributes={"rows": 3, "ok": True, "note": "x", "job_id": 7, "snapshot_id_after": 9},
        children=[node("commit", "commit", attributes={"table": "raw.orders", "files": 2})],
    )
    tree = run(
        "a",
        write,
        node("stage", "write"),
        node("log", "info", summary="said"),
        node("query", "hidden", detail=True),
        duration_ms=50,
        attributes={"rows": 1.5},
    )

    facts = diff.facts_of(tree)

    assert [(fact.title, fact.kind, fact.outcome, fact.measures) for fact in facts.values()] == [
        ("orders", "step", "ok", {"duration_ms": 50.0, "rows": 1.5, "attempts": 2.0}),
        ("orders > write", "stage", "failed", {"duration_ms": 20.0, "rows": 3.0}),
        ("orders > write > commit raw.orders", "commit", "ok", {"files": 2.0}),
        ("orders > write #2", "stage", "ok", {}),
    ]
    assert all(key == fact.key for key, fact in facts.items())


def test_problems_are_what_was_said_at_warning_or_worse() -> None:
    broken = node("stage", "write", error={"message": "no space at 12"})
    broken.children = [
        node("log", "error", summary="lost 3 rows"),
        node("log", "info", summary="all is well"),
        node("log", "info", summary="odd but fine", severity="warning"),
        node("log", "critical", summary="standing by", attributes={"standing": True}),
        node("log", "warning", summary="bare_event"),
        node("log", "warning", summary="x :fingerprint: y"),
        node("log", "warn", summary="slow disk"),
    ]
    tree = run("a", broken, error={"message": "it all failed"})

    assert diff.problems_of(tree) == {
        "it all failed",
        "no space at N",
        "lost N rows",
        "odd but fine",
        "slow disk",
    }
    assert diff.problems_of(tree, errors=False) == {"odd but fine", "slow disk"}


@pytest.mark.parametrize(
    ("measure", "value", "name", "said"),
    [
        ("duration_ms", 59_900, "took", "59.9s"),
        ("duration_ms", 59_960, "took", "1m 00s"),
        ("duration_ms", 60_000, "took", "1m 00s"),
        ("duration_ms", 240, "took", "240ms"),
        ("wait_ms", 125_000, "wait", "2m 05s"),
        ("idle_seconds", 90, "idle", "1m 30s"),
        ("file_bytes", 999, "file", "999 B"),
        ("file_bytes", 1000, "file", "1.0 kB"),
        ("file_bytes", 999_960, "file", "1.0 MB"),
        ("bytes_read", 2_500_000, "bytes read", "2.5 MB"),
        ("bytes_read", 5e12, "bytes read", "5000.0 GB"),
        ("row_count", 12_000, "row count", "12,000"),
        ("share", 0.125, "share", "0.12"),
    ],
)
def test_a_number_is_said_in_its_own_unit(measure: str, value: float, name: str, said: str) -> None:
    assert (diff._measure_name(measure), diff._amount(measure, value)) == (name, said)


@pytest.mark.parametrize(
    ("measure", "now", "earlier", "ratio"),
    [
        ("rows", 0, [0, 0], None),
        ("rows", 5, [0, 0], float("inf")),
        ("rows", 0, [5], float("inf")),
        ("rows", 400, [100, 200], 2.0),
        ("rows", 25, [100, 200], 4.0),
        ("rows", 150, [200, 100], None),
        # Less than a second is not a change worth telling, however many times over.
        ("duration_ms", 900, [10], None),
        ("duration_ms", 10_000, [2_000], 5.0),
        ("wait_seconds", 0.9, [0.01], None),
        ("wait_seconds", 10, [2], 5.0),
    ],
)
def test_how_far_outside_its_range_a_number_is(
    measure: str, now: float, earlier: list[float], ratio: float | None
) -> None:
    assert diff._outside(measure, now, earlier) == ratio


def test_two_runs_are_compared_piece_by_piece() -> None:
    def write(rows: int, **more: Any) -> Node:
        return node("stage", "write", attributes={"rows": rows}, **more)

    before = [
        run("b", write(100), node("stage", "old", children=[node("query", "q")])),
        run("c", write(120)),
    ]
    before[0].version, before[0].started_at = CodeVersion("a" * 40, "v1"), "2026"
    before[0].duration_ms = 5.0
    now = run(
        "a",
        write(600, outcome="failure"),
        node("stage", "extra"),
        node("log", "error", summary="a b"),
    )
    now.version = CodeVersion("b" * 40, "v2")

    found = diff.compare(now, before)

    assert found.to_dict() == {
        "run_id": "a",
        "against": {
            "run_id": "b",
            "started_at": "2026",
            "duration_ms": 5.0,
            "good_runs_compared": 2,
        },
        "same": ["orders ok"],
        "changed": [
            change.to_dict()
            for change in (
                diff.Change("orders > write", "outcome", "failed", "was ok", 1e9),
                diff.Change("orders > write", "rows", "600", "usually 100 to 120", 5.0),
            )
        ],
        "new": ["orders > extra"],
        "new_messages": ["a b"],
        "missing": ["orders > old"],  # Not each thing inside it as well.
        "code": {"before": "v1", "now": "v2"},
    }


def test_only_the_innermost_failure_is_the_change() -> None:
    before = run("b", node("stage", "write", children=[node("query", "q")]))
    now = run(
        "a",
        node("stage", "write", outcome="failure", children=[node("query", "q", outcome="failure")]),
    )
    changed = diff.compare(now, [before]).changed
    assert [change.title for change in changed] == ["orders > write > q"]


def test_work_that_failed_early_did_not_get_faster() -> None:
    before = run("b", node("stage", "write", duration_ms=60_000))
    for outcome, measures in (("failure", ["outcome"]), ("success", ["took"])):
        now = run("a", node("stage", "write", duration_ms=1_000, outcome=outcome))
        assert [change.measure for change in diff.compare(now, [before]).changed] == measures


@pytest.mark.parametrize(
    ("before", "now", "said"),
    [
        (None, CodeVersion("a"), None),
        (CodeVersion("a"), None, None),
        (CodeVersion("a"), CodeVersion("a"), None),
        (CodeVersion("a", modified=True), CodeVersion("a"), ("a with uncommitted changes", "a")),
        (
            CodeVersion("a", modified=True),
            CodeVersion("a", modified=True),
            ("a with uncommitted changes", "a with uncommitted changes"),
        ),
    ],
)
def test_the_code_is_another_version_when_it_may_be(before: Any, now: Any, said: Any) -> None:
    assert diff._code_change(before, now) == said


def test_only_earlier_finished_good_runs_of_the_same_steps_are_compared(monkeypatch) -> None:
    def summary(name: str, minute: int, **more: Any) -> RunSummary:
        return RunSummary(name, f"2026-01-01T00:{minute:02d}", **({"finished": True} | more))

    summaries = [
        summary("later", 9),
        summary("same time", 8),
        summary("now", 8),
        summary("going on", 7, finished=False),
        summary("other", 6, assets=["sales"]),
        summary("failed", 5),
        summary("without", 4),
        summary("good 1", 3, assets=["orders", "sales"]),
        summary("good 2", 2),
        summary("good 3", 1),
    ]
    monkeypatch.setattr(diff.journal, "list_runs", lambda _root: summaries)
    monkeypatch.setattr(diff.services, "recorded_run_events", lambda _root, name: name)

    def build(name: str, _events: Any) -> RunTree:
        if name == "without":
            return RunTree(run_id=name)
        return run(name, outcome="failure" if name == "failed" else "success")

    monkeypatch.setattr(diff, "build_run_tree", build)
    now = run("now")
    now.started_at = "2026-01-01T00:08"

    def found(**limit: int) -> list[str]:
        return [tree.run_id for tree in diff.earlier_good_runs(Path(), now, **limit)]

    assert found() == ["good 1", "good 2", "good 3"]
    assert found(limit=2) == ["good 1", "good 2"]
    assert diff.earlier_good_runs(Path(), RunTree(run_id="now")) == []
    now.started_at = ""  # Nobody knows which came earlier, so none is left out for its time.
    assert found()[:2] == ["later", "same time"]


def test_the_biggest_change_comes_first() -> None:
    changes = [diff.Change("a", "rows", "", "", ratio) for ratio in (1.5, float("inf"), 3)]
    assert [change.ratio for change in diff.ranked(changes)] == [float("inf"), 3, 1.5]
