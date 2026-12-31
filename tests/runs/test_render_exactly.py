"""Everything a run prints, compared whole: a lost line, blank or colour is a difference."""

from __future__ import annotations

import time
from collections.abc import Iterator
from typing import Any

import pytest

from phlo.runs import render
from phlo.runs.code_version import CodeVersion
from phlo.runs.diff import Change, RunDiff
from phlo.runs.journal import RunSummary
from phlo.runs.now import Running, Unusual, View
from phlo.runs.services import ServiceEvent, ServiceLine, ServiceReport
from phlo.runs.tree import Attempt, Cause, Node, RunTree, Started, Step
from phlo.runs.why import Answer

RUN = "0123456789abcdef"
VERSION = CodeVersion("fedcba9876543210", modified=True)


@pytest.fixture(autouse=True)
def _utc(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    with monkeypatch.context() as patch:
        patch.setenv("TZ", "UTC")
        time.tzset()
        patch.setattr(render, "runs_in_container", lambda: True)
        yield
    time.tzset()


def marked(text: str, **how: Any) -> str:
    """Colours and weights as a terminal gets them, but readable."""
    said = [name if value is True else str(value) for name, value in how.items() if value]
    return f"<{' '.join(said)}|{text}>" if said else text


def at(second: int) -> str:
    return f"2026-01-02T03:04:{second:02d}Z"


def node(kind: str, label: str, summary: str = "", **more: Any) -> Node:
    return Node(kind=kind, event="e", label=label, summary=summary, **more)


def shown(lines: list[str]) -> str:
    return "\n".join(lines)


def tree(**more: Any) -> RunTree:
    """A failed run of one step that was tried twice, beside one that worked."""
    write = node("stage", "write", "3 rows", outcome="failure", duration_ms=1000, at=at(4))
    write.error = {"message": "disk full"}
    write.children = [
        node("log", "warning", "slow disk"),
        node("log", "debug", "kept detail", attributes={"kept": True}),
        node("log", "info", "from phlo itself"),
        node("log", "info", "from the asset", attributes={"origin": "user"}),
        node("log", "info", "printed", attributes={"origin": "user", "stream": "stdout"}),
        node("log", "error", "no space left"),
        node("query", "query", "SELECT 1", duration_ms=59_999),
        node("check", "check", "unique passed", duration_ms=5),
        node("check", "check", "not_null failed", outcome="failure"),
        node("other", "inner", detail=True),
        node("log", "warning", "always so", attributes={"standing": True}),
    ]
    first = node("step", "orders", outcome="failure", duration_ms=999.6, at=at(1))
    first.children = [node("stage", "hidden first try")]
    second = node("step", "orders", outcome="failure", duration_ms=60_000, at="soon")
    second.children = [node("stage", "extract", outcome="partial"), write]
    second.error = {"message": "disk full\nsecond line", "exception_type": "OSError"}
    good = node("step", "customers", duration_ms=3_600_000)
    good.children = [node("commit", "commit", "raw.customers"), node("other", "note", "a word")]
    return RunTree(
        run_id=RUN,
        steps=[
            Step("customers", [Attempt(1, good)]),
            Step("orders", [Attempt(1, first), Attempt(2, second)]),
        ],
        loose=[
            node("log", "error", "lost the lock"),
            node("log", "info", "nobody asked"),
            node("commit", "commit", "ref main", outcome="cancelled"),
        ],
        started_at=at(0),
        duration_ms=61_000,
        partition="2026-01-01",
        private=True,
        version=VERSION,
        finished=True,
        run_failed=True,
        **more,
    )


def test_a_failed_run_is_printed_whole() -> None:
    assert (
        shown(render.render_tree(tree(), style=marked))
        == """\
run 01234567  <red bold|failed>  after 1m 01s  partition 2026-01-01  on a private copy  started 03:04:00  on fedcba9876 with uncommitted changes

<bold|customers>  <green|ok>  <dim|1h 00m>
├─ commit  raw.customers  <green|ok>
└─ note  a word

<bold|orders>
├─ attempt 1 of 2  <red bold|failed>  <dim|1.0s>  <dim|03:04:01>
└─ attempt 2 of 2  <red bold|failed>  <dim|1m 00s>
   ├─ <bold|extract>  <yellow|partial>
   └─ <bold|write>  3 rows  <red bold|failed>  <dim|1.0s>
      ├─ <yellow|warn  slow disk>
      ├─ info  from the asset
      ├─ print printed
      ├─ <red|error no space left>
      ├─ query  SELECT 1  <green|ok>  <dim|1m 00s>
      ├─ check  unique passed
      ├─ check  <red|not_null failed>
      └─ <red|error error: disk full>

<bold|outside any step>
├─ <red|error lost the lock>
└─ commit  ref main  <yellow|cancelled>

<dim|services  what they did during this run is not known>

<red bold|Cause>  OSError: disk full
       second line
       during write
       1 of 2 attempts failed with this error

<dim|1 line of debug detail was kept because the run failed: phlo logs --run 01234567 --verbose>"""
    )


def test_a_run_printed_in_full_shows_every_detail_of_the_asked_attempt() -> None:
    assert (
        shown(render.render_tree(tree(), attempt=1, verbose=True))
        == """\
run 01234567  failed  after 1m 01s  partition 2026-01-01  on a private copy  started 03:04:00  on fedcba9876 with uncommitted changes

customers  ok  1h 00m
├─ commit  raw.customers  ok
└─ note  a word

orders
├─ attempt 1 of 2  failed  1.0s  03:04:01
│  └─ hidden first try  ok
└─ attempt 2 of 2  failed  1m 00s

outside any step
├─ error lost the lock
├─ info  nobody asked
└─ commit  ref main  cancelled

services  what they did during this run is not known

Cause  OSError: disk full
       second line
       during write
       1 of 2 attempts failed with this error"""
    )


def service_run(**more: Any) -> RunTree:
    events = [
        ServiceEvent("trino", "out_of_memory", at(5), memory_limit=2**30),
        ServiceEvent("trino", "out_of_memory", at(9), memory_limit=2**30),
        ServiceEvent("nessie", "died", at(6), exit_code=1),
        ServiceEvent("nessie", "started", at(7)),
        ServiceEvent("minio", "died", at(8), exit_code=2),
        ServiceEvent("dagster", "killed", at(10), signal="9", ran_the_run=True),
        ServiceEvent("postgres", "not_running", at(1), exit_code=3),
        ServiceEvent("api", "unhealthy", at(3)),
        ServiceEvent("api", "started", at(2)),
    ]
    lines = [ServiceLine("trino", at(1), f"word {number}", context=True) for number in range(7)]
    lines += [
        ServiceLine("minio", at(2), "failed after 3 s", "error"),
        ServiceLine("minio", at(2), "failed after 4 s", "error"),
        ServiceLine("minio", at(2), "failed after 4 s", "warn"),
        ServiceLine("loki", at(2), "full", "warn"),
    ]
    names = ["trino", "nessie", "minio", "dagster", "postgres", "api", "loki", "pgweb", "otel"]
    return RunTree(
        run_id=RUN,
        started=[Started(at(0), "step", "orders", "orders")],
        services=ServiceReport(swept=True, services=names, events=events, lines=lines),
        **more,
    )


def test_what_the_services_did_is_printed_whole() -> None:
    assert (
        shown(render.service_lines(service_run(), style=marked))
        == """\
<bold|services during this run>
├─ <bold|postgres>  <red|was not running (exit code 3)>  since 03:04:01
├─ <bold|trino>  <red|ran out of memory (limit 1 GB)>  2 times, 03:04:05 to 03:04:09
│  <dim|its last lines before that:>
│  <dim|  word 2>
│  <dim|  word 3>
│  <dim|  word 4>
│  <dim|  word 5>
│  <dim|  word 6>
├─ <bold|nessie>  <red|exited with code 1>  <dim|03:04:06>  during orders
├─ <bold|minio>  <red|exited with code 2>  <dim|03:04:08>  during orders  and did not come back
│  <red|error failed after 3 s>  x2
│  <yellow|warn  failed after 4 s>
├─ <bold|dagster>  <red|was killed (signal 9)>  <dim|03:04:10>  during orders  and did not come back  (this run was running in it)
├─ <bold|api>  <yellow|turned unhealthy>  <dim|03:04:03>
├─ <bold|loki>  <yellow|warn  full>
└─ <dim|2 others had nothing to report>"""
    )


def test_the_services_in_full_show_their_starts_and_all_last_lines() -> None:
    lines = render.service_lines(service_run(), verbose=True)
    assert [line for line in lines if "word" in line or "started" in line] == [
        *(f"│    word {number}" for number in range(7)),
        "│  started  03:04:07",
        "│  started  03:04:02",
    ]


def test_a_run_that_nobody_watched_says_so_only_when_it_failed() -> None:
    failed = RunTree(run_id=RUN, run_failed=True, services=ServiceReport(swept=True))
    worked = RunTree(run_id=RUN, run_failed=False, services=ServiceReport(swept=True))
    quiet = RunTree(run_id=RUN, services=ServiceReport(True, True, ["a", "b"]))
    assert render.service_lines(failed, style=marked) == [
        "<dim|services  nothing found, but they were not being watched for the whole run>"
    ]
    assert render.service_lines(worked) == []
    assert render.service_lines(quiet, style=marked) == [
        "<dim|services  nothing to report from 2 services>"
    ]


def test_outside_containers_unknown_services_are_not_mentioned(monkeypatch) -> None:
    monkeypatch.setattr(render, "runs_in_container", lambda: False)
    assert render.service_lines(RunTree(run_id=RUN, run_failed=True)) == []


def test_a_second_failed_step_says_its_own_error() -> None:
    def broken(name: str, error: str) -> Step:
        failed = node("step", name, outcome="failure", duration_ms=10)
        failed.error = {"message": error, "exception_type": "ValueError"}
        return Step(name, [Attempt(1, failed)])

    lines = render.render_tree(
        RunTree(
            run_id=RUN,
            run_failed=True,
            finished=True,
            steps=[broken("a", "first"), broken("b", "second\nmore")],
            services=ServiceReport(swept=True, recorded=True),
        ),
        style=marked,
    )
    assert (
        shown(lines)
        == """\
run 01234567  <red bold|failed>

<bold|a>  <red bold|failed>  <dim|10ms>

<bold|b>  <red bold|failed>  <dim|10ms>
<red|   error ValueError: second>

<dim|services  nothing to report from 0 services>

<red bold|Cause>  ValueError: first"""
    )


@pytest.mark.parametrize(
    ("more", "said"),
    [
        ({"cancelled": True}, "cancelled||No steps were recorded for this run."),
        ({}, "running||No step has finished yet."),
        ({"finished": True, "duration_ms": 5}, "ok  in 5ms||No steps were recorded for this run."),
        (
            {"carry_on": "phlo resume x", "duration_ms": 5},
            "interrupted  after 5ms||No steps were recorded for this run."
            "|Its process is gone. Carry on with it: phlo resume x",
        ),
        (
            {
                "cancelled": True,
                "started": [
                    Started(at(1), "step", "b", "b", "1"),
                    Started(at(2), "stage", "write", "b", "2"),
                    Started(at(1), "step", "a", "a", "3"),
                    Started(at(1), "step", "", "", "4"),
                ],
            },
            "cancelled||No step finished; it ended during a, b > write.",
        ),
    ],
)
def test_a_run_without_steps_says_what_is_known(more: dict[str, Any], said: str) -> None:
    lines = render.render_tree(RunTree(run_id=RUN, **more))
    assert "|".join(lines) == f"run 01234567  {said}"


@pytest.mark.parametrize(
    ("cause", "said"),
    [
        ({"file": "a.py"}, ["raised at a.py"]),
        (
            {"file": "a.py", "line": 3, "function": "load", "stage": "write"},
            ["raised at a.py:3 in load during write"],
        ),
        ({"attempts": 3, "same_error_attempts": 3}, ["the same error on all 3 attempts"]),
        (
            {"attempts": 3, "same_error_attempts": 2},
            ["2 of 3 attempts failed with this error"],
        ),
        ({"attempts": 2, "error_type": "OutOfMemory"}, ["2 times in this run"]),
        (
            {"not_run": ["b", "c"], "last_work": "a > write"},
            ["did not run: b, c", "last heard from the run: a > write"],
        ),
    ],
)
def test_a_cause_says_where_and_how_often(monkeypatch, cause: dict[str, Any], said: Any) -> None:
    kind = cause.pop("error_type", None)
    stage = cause.pop("stage", None)
    found = Cause("orders", stage, kind, "it broke", **cause)
    monkeypatch.setattr(RunTree, "cause", lambda _self: found)
    head = f"<red bold|Cause>  {kind + ': ' if kind else ''}it broke"
    lines = render.render_cause(RunTree(run_id=RUN), marked)
    assert lines == [head, *(f"       {line}" for line in said)]


@pytest.mark.parametrize(
    ("ms", "said"),
    [
        (None, ""),
        (0, "0ms"),
        (999.4, "999ms"),
        (999.6, "1.0s"),
        (1000, "1.0s"),
        (59_940, "59.9s"),
        (59_960, "1m 00s"),
        (60_000, "1m 00s"),
        (3_599_000, "59m 59s"),
        (3_600_000, "1h 00m"),
        (7_265_000, "2h 01m"),
    ],
)
def test_a_duration_is_read_at_a_glance(ms: float | None, said: str) -> None:
    assert render.duration(ms) == said


# -- lists and answers ----------------------------------------------------------------


def test_recent_runs_are_one_line_each() -> None:
    ended = {"finished": True, "has_verdict": True}
    runs = [
        RunSummary(RUN, at(1), assets=["a", "b", "c", "d"], partition="2026", **ended),
        RunSummary("f" * 16, "long ago", failed=True, private=True, version=VERSION, **ended),
        RunSummary("e" * 16, at(2), assets=["a", "b", "c"], carry_on="phlo resume"),
        RunSummary("d" * 16, at(2)),
    ]
    assert (
        shown(render.render_runs(runs, style=marked))
        == """\
01234567  <green|ok         >  2026-01-02 03:04:01  a, b, c ...  partition 2026
ffffffff  <red|failed     >  -                    -  (on a private copy)  on fedcba9876 with uncommitted changes
eeeeeeee  <yellow|interrupted>  2026-01-02 03:04:02  a, b, c
dddddddd  <cyan|running    >  2026-01-02 03:04:02  -"""
    )


def test_a_difference_is_printed_whole() -> None:
    diff = RunDiff(
        run_id=RUN,
        baseline_id="f" * 16,
        baseline_started_at=at(1),
        baseline_duration_ms=1500,
        history=4,
        same=["a ok", "b ok"],
        changed=[
            Change("a", "rows", "5", "was 4", 1.2),
            Change("b", "outcome", "failed", "was ok", 1e9),
        ],
        new=["a > write"],
        new_messages=["no space"],
        missing=["c"],
        code=("v1", "v2"),
    )
    assert (
        shown(render.render_diff(diff, style=marked))
        == """\
run 01234567 against run ffffffff  started 2026-01-02 03:04:01  succeeded in 1.5s
numbers are judged against the last 4 good runs
the code is another version: v1 then, v2 now

  <green|same     > a ok · b ok
  <yellow|changed  > b: failed, was ok
            a: rows 5, was 4
  <red|new      > a > write
            "no space"
  <red|missing  > c"""
    )


def test_no_difference_says_so() -> None:
    diff = RunDiff(RUN, "f" * 16, "", None, 1)
    assert render.render_diff(diff) == [
        "run 01234567 against run ffffffff  started -",
        "",
        "  Nothing this run recorded differs from the last good run.",
    ]


def test_an_answer_keeps_its_parts_apart() -> None:
    answer = Answer(
        subject="orders",
        status="failed",
        run_id=RUN,
        headline="orders failed",
        cause=["disk full\non /data", "twice"],
        probably=["the disk"],
        not_cause=["the code"],
        effect=["sales is old"],
        next_steps=[("phlo logs", "read it"), ("df", "look")],
        note="One note.",
    )
    assert (
        shown(render.render_answer(answer, style=marked))
        == """\
<red bold|orders failed>

  <bold|Cause    > disk full
            on /data
            twice
  <bold|Probably > the disk
  <bold|Not      > the code
  <bold|Effect   > sales is old

  One note.

  <bold|Next     > phlo logs  read it
            df         look"""
    )
    answer.status = "ok"
    assert (
        shown(render.render_answer(answer, style=marked))
        == """\
<green bold|orders failed>

  <bold|Next     > phlo logs  read it
            df         look"""
    )


def test_now_and_unusual_are_printed_whole() -> None:
    view = View(
        at=at(0),
        window_seconds=3600,
        now=[
            Running(RUN, "orders", "2026", "writing", 61_000, "usually 5s", slow=True),
            Running("f" * 16, "sales", None, "reading", 500),
        ],
        unusual=[
            Unusual(at(1), "failed", "orders", "disk full", "phlo why orders"),
            Unusual("", "interrupted", "s" * 30, "gone"),
            Unusual(at(2), "odd", "x", "y"),
        ],
        quiet=["trino", "minio"],
        quiet_lines=12_000,
        learning=["loki"],
        note="Nobody watched.",
    )
    assert (
        shown(render.render_view(view, style=marked))
        == """\
<bold|Running now>
  <cyan|▶> <bold|orders> · partition 2026 · writing · <yellow|1m 01s so far (usually 5s)>  <dim|run 01234567>
  <cyan|▶> <bold|sales> · reading · 500ms so far  <dim|run ffffffff>

<bold|Unusual><dim|  last hour>
  <dim|03:04:01>  <red|failed     >  orders                        disk full
                         <dim|phlo why orders>
  <dim|        >  <yellow|interrupted>  ssssssssssssssssssssssssssssss  gone
  <dim|03:04:02>  odd          x                             y

<bold|Quiet>  trino · minio: nothing unusual in 12,000 lines
<bold|Learning>  loki: watched for under an hour, so nothing they write is called new yet
<dim|Nobody watched.>"""
    )


def test_nothing_going_on_is_said_in_a_few_lines() -> None:
    assert render.render_view(View(at(0), 172_800)) == [
        "Running now",
        "  nothing is running",
        "",
        "Unusual  last 2 days",
        "  nothing",
    ]
