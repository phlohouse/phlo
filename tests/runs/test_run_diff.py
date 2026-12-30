"""Tests for comparing a run with earlier good runs, and for ``phlo why``."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest

from phlo.runs import capture, journal
from phlo.runs.diff import compare, earlier_good_runs, template
from phlo.runs.render import render_answer, render_diff
from phlo.runs.tree import build_run_tree
from phlo.runs.why import explain, find_subject

if TYPE_CHECKING:
    from pathlib import Path

ASSET = "dlt_events"


def _event(
    run: str,
    name: str,
    *,
    minute: int,
    second: float,
    span: str | None = None,
    parent: str | None = None,
    duration_ms: float | None = None,
    outcome: str = "success",
    severity: str = "info",
    attributes: dict[str, Any] | None = None,
    error: dict[str, Any] | None = None,
    asset: str | None = ASSET,
) -> dict[str, Any]:
    moment = f"2026-12-10T14:{minute:02d}:{second:06.3f}Z"
    return {
        "event_id": f"{run}-{name}-{span}-{second}",
        "event": name,
        "outcome": outcome,
        "severity": severity,
        "started_at": moment,
        "observed_at": moment,
        "duration_ms": duration_ms,
        "attributes": attributes or {},
        "error": error,
        "correlation": {
            "run_id": run,
            "span_id": span,
            "parent_span_id": parent,
            "asset_key": asset,
            "extra": {"retry_number": 0},
        },
    }


def _good(run: str, minute: int, rows: int, extract_ms: float = 200) -> list[dict[str, Any]]:
    stage = {"plan": ["extract", "validate", "write"]}
    return [
        _event(
            run,
            "pipeline.stage",
            minute=minute,
            second=1,
            span="ex",
            parent="st",
            duration_ms=extract_ms,
            attributes={"stage": "extract", "rows": rows, **stage},
        ),
        _event(
            run,
            "pipeline.stage",
            minute=minute,
            second=2,
            span="va",
            parent="st",
            duration_ms=50,
            attributes={"stage": "validate"},
        ),
        _event(
            run,
            "pipeline.stage",
            minute=minute,
            second=3,
            span="wr",
            parent="st",
            duration_ms=400,
            attributes={"stage": "write"},
        ),
        _event(
            run,
            "iceberg.commit",
            minute=minute,
            second=3.1,
            span="co",
            parent="wr",
            duration_ms=300,
            attributes={"table": "raw.events", "rows_added": rows, "snapshot_id_after": "7"},
        ),
        _event(run, "pipeline.step", minute=minute, second=0, span="st", duration_ms=900),
        _event(run, "pipeline.run", minute=minute, second=5, duration_ms=5000, asset=None),
    ]


def _bad(run: str, minute: int, rows: int) -> list[dict[str, Any]]:
    message = "contract validation failed: 171 of 1,200 rows failed"
    return [
        _event(
            run,
            "pipeline.stage",
            minute=minute,
            second=1,
            span="ex",
            parent="st",
            duration_ms=260,
            attributes={"stage": "extract", "rows": rows, "plan": ["extract", "validate", "write"]},
        ),
        _event(
            run,
            "application.log",
            minute=minute,
            second=1.1,
            span="ex",
            severity="warning",
            attributes={"message": "vendor payload is 12x its usual size", "level": "WARNING"},
        ),
        _event(
            run,
            "pipeline.stage",
            minute=minute,
            second=2,
            span="va",
            parent="st",
            duration_ms=60,
            outcome="failure",
            attributes={"stage": "validate"},
            error={"message": message, "exception_type": "ContractError"},
        ),
        _event(
            run,
            "pipeline.step",
            minute=minute,
            second=0,
            span="st",
            duration_ms=700,
            outcome="failure",
            attributes={"error_type": "ContractError"},
            error={"message": message},
        ),
        _event(
            run,
            "pipeline.run",
            minute=minute,
            second=5,
            duration_ms=4000,
            outcome="failure",
            asset=None,
        ),
    ]


def _tree(run: str, events: list[dict[str, Any]]):
    return build_run_tree(run, events)


def _project(tmp_path: Path, *runs: list[dict[str, Any]]) -> Path:
    (tmp_path / ".phlo").mkdir()
    root = tmp_path / ".phlo" / "runs" / "journal"
    drain = journal.RunJournalDrain(root, session="t")
    for events in runs:
        drain.emit_raw([json.dumps(event).encode() for event in events])
    drain.close()
    return root


def test_a_number_outside_its_usual_range_is_a_change() -> None:
    good = [
        _tree(f"good{n}", _good(f"good{n}", n, rows)) for n, rows in ((3, 100), (2, 104), (1, 96))
    ]
    diff = compare(_tree("bad", _bad("bad", 9, 1200)), good)

    text = "\n".join(render_diff(diff))
    assert "dlt_events > extract: rows 1,200, usually 96 to 104" in text
    assert "dlt_events > validate: failed, was ok" in text
    # The step failed because validate did: only the deepest failure is listed.
    assert "dlt_events: failed" not in text
    # A missing stage is listed once, not once more for each thing inside it.
    assert diff.missing == ["dlt_events > write"]
    assert diff.new_warnings == ["vendor payload is Nx its usual size"]
    assert "numbers are judged against the last 3 good runs" in text


def test_ordinary_variation_is_not_a_change() -> None:
    good = [_tree("g1", _good("g1", 1, 100)), _tree("g2", _good("g2", 0, 96))]
    # 110 rows is within a fifth of the usual range; 600ms more is under a second.
    diff = compare(_tree("now", _good("now", 9, 110, extract_ms=800)), good)

    assert diff.changed == [] and diff.new == [] and diff.missing == []
    assert "Nothing this run recorded differs" in "\n".join(render_diff(diff))


def test_messages_compare_without_their_numbers_and_ids() -> None:
    assert template("event phlo/28bab3dd6d8ad02c was replayed 3 times") == (
        "event phlo/ID was replayed N times"
    )


def test_why_keeps_the_recorded_cause_apart_from_guesses(tmp_path: Path) -> None:
    root = _project(
        tmp_path, _good("good-a", 1, 96), _good("good-b", 2, 104), _bad("bad-run", 9, 1200)
    )
    found = find_subject(root, ASSET)
    assert found is not None and found[0].run_id == "bad-run" and found[1] == ASSET

    answer = explain(root, *found)

    assert answer.status == "failed"
    assert answer.cause[0] == "ContractError: contract validation failed: 171 of 1,200 rows failed"
    assert "during validate" in answer.cause[1]
    assert answer.probably[0] == "dlt_events > extract: rows 1,200, usually 96 to 104"
    assert 'warned for the first time: "vendor payload is Nx its usual size"' in answer.probably
    assert answer.effect == [
        "dlt_events: no table commit was recorded in this run",
        "raw.events was last committed by run good-b",
    ]
    assert [command for command, _ in answer.next_steps] == [
        "phlo logs --run bad-run",
        "phlo logs --run bad-run --diff",
        "phlo run dlt_events",
    ]
    text = "\n".join(render_answer(answer))
    assert "Cause is the error the run recorded. Probably is a guess" in text
    assert answer.to_dict()["diff"]["against"]["run_id"] == "good-b"


def test_why_names_a_partition_only_for_an_asset_that_has_one(tmp_path: Path) -> None:
    """A run can build an unpartitioned asset next to partitioned ones."""
    other = _event("bad-run", "asset.materialize", minute=9, second=0, asset="daily")
    other["correlation"]["partition_key"] = "2026-12-20"
    root = _project(tmp_path, [other, *_bad("bad-run", 9, 1200)])

    commands = [command for command, _ in explain(root, *find_subject(root, ASSET)).next_steps]
    assert "phlo run dlt_events" in commands

    events = [other, *_bad("bad-run", 9, 1200)]
    for event in events:
        event["correlation"]["partition_key"] = "2026-12-20"
    (tmp_path / "all").mkdir()
    root = _project(tmp_path / "all", events)

    commands = [command for command, _ in explain(root, *find_subject(root, ASSET)).next_steps]
    assert "phlo run dlt_events --partition 2026-12-20" in commands


def test_why_with_nothing_to_compare_makes_no_guess(tmp_path: Path) -> None:
    root = _project(tmp_path, _bad("only-run", 9, 1200))
    found = find_subject(root, "last-failed")
    assert found is not None and found[1] is None

    answer = explain(root, *found)

    assert answer.probably == []
    assert answer.note.startswith("No earlier successful run is on record")
    assert answer.headline.startswith("run only-run has failed since")
    assert earlier_good_runs(root, _tree("only-run", _bad("only-run", 9, 1200))) == []


def test_why_counts_the_runs_that_failed_in_a_row(tmp_path: Path) -> None:
    root = _project(
        tmp_path, _good("good-a", 1, 100), _bad("bad-one", 5, 1200), _bad("bad-two", 9, 1300)
    )
    found = find_subject(root, ASSET)
    assert found is not None

    answer = explain(root, *found)

    assert "2 runs" in answer.headline
    assert answer.since.startswith("2026-12-10T14:05")


def _other_asset(events: list[dict[str, Any]], asset: str) -> list[dict[str, Any]]:
    """The same step events, as another asset's step in the same run."""
    renamed = []
    for event in events:
        if event["event"] == "pipeline.run":
            continue
        correlation = {**event["correlation"], "asset_key": asset}
        for name in ("span_id", "parent_span_id"):
            if correlation[name]:
                correlation[name] = f"{asset}-{correlation[name]}"
        renamed.append(
            {**event, "event_id": f"{asset}-{event['event_id']}", "correlation": correlation}
        )
    return renamed


def test_why_answers_for_the_named_asset_not_its_neighbour(tmp_path: Path) -> None:
    """Regression: a sibling's failure was reported as the named asset's."""
    run = "mixed-run"
    failing_neighbour = _other_asset(_bad(run, 9, 1200), "dlt_orders")
    root = _project(tmp_path, [*_good(run, 9, 100)[:-1], *failing_neighbour, _bad(run, 9, 1)[-1]])

    fine = explain(root, *(find_subject(root, ASSET) or ()))
    assert fine.status == "ok" and "succeeded" in fine.headline

    broken = explain(root, *(find_subject(root, "dlt_orders") or ()))
    assert broken.status == "failed" and broken.headline.startswith("dlt_orders has failed")

    # Only this asset has an earlier good run, so nothing offers to compare the whole run.
    (tmp_path / "both").mkdir()
    both = _project(
        tmp_path / "both",
        _other_asset(_good("earlier", 8, 100), "dlt_orders"),
        [*_good(run, 9, 100)[:-1], *failing_neighbour, _bad(run, 9, 1)[-1]],
    )
    alone = explain(both, *(find_subject(both, "dlt_orders") or ()))
    assert alone.diff is not None
    assert not any("--diff" in command for command, _ in alone.next_steps)

    # What to try again is what failed, not what ran first.
    whole = explain(root, *(find_subject(root, "last-failed") or ()))
    assert whole.next_steps[-1] == ("phlo run dlt_orders", "try again")


def test_a_run_that_did_more_is_still_a_baseline_for_one_asset(tmp_path: Path) -> None:
    """One asset run alone compares with a job that ran it among others."""
    nightly = [*_good("nightly", 1, 100)[:-1], *_other_asset(_good("nightly", 1, 5), "dlt_orders")]
    nightly.append(_good("nightly", 1, 100)[-1])
    root = _project(tmp_path, nightly, _bad("alone", 9, 1200))
    tree = _tree("alone", _bad("alone", 9, 1200))

    good = earlier_good_runs(root, tree)

    assert [run.run_id for run in good] == ["nightly"]
    assert [step.key for step in good[0].steps] == [ASSET]
    assert compare(tree, good).missing == ["dlt_events > write"]


def test_a_run_missing_a_step_is_not_a_baseline(tmp_path: Path) -> None:
    both = [*_bad("both", 9, 1200)[:-1], *_other_asset(_bad("both", 9, 1200), "dlt_orders")]
    both.append(_bad("both", 9, 1200)[-1])
    root = _project(tmp_path, _good("only-events", 1, 100), both)

    assert earlier_good_runs(root, _tree("both", both)) == []


def test_why_and_diff_from_the_command_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from click.testing import CliRunner

    from phlo.cli.commands.services.logs import logs_cmd
    from phlo.cli.commands.why import why_cmd

    _project(tmp_path, _good("good-a", 1, 100), _bad("bad-run", 9, 1200))
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PHLO_PROJECT_PATH", raising=False)
    runner = CliRunner()

    why = runner.invoke(why_cmd, [ASSET])
    assert why.exit_code == 0, why.output
    assert "dlt_events has failed since" in why.output
    assert "Probably  dlt_events > extract: rows 1,200, was 100" in why.output

    as_json = json.loads(runner.invoke(why_cmd, ["bad-run", "--json"]).output)
    assert as_json["status"] == "failed" and as_json["diff"]["missing"] == ["dlt_events > write"]

    diff = runner.invoke(logs_cmd, ["--run", "bad-run", "--diff"])
    assert diff.exit_code == 0, diff.output
    assert "run bad-run against run good-a" in diff.output

    ok = runner.invoke(why_cmd, ["good-a"])
    assert "succeeded in its most recent run" in ok.output

    (tmp_path / "calm").mkdir()
    _project(tmp_path / "calm", _good("good-a", 1, 100))
    monkeypatch.chdir(tmp_path / "calm")
    for command in ([why_cmd, ["last-failed"]], [logs_cmd, ["--run", "last-failed"]]):
        none_failed = runner.invoke(*command)
        assert none_failed.exit_code != 0 and "no recorded run has failed" in none_failed.output
    monkeypatch.chdir(tmp_path)

    unknown = runner.invoke(why_cmd, ["nope"])
    assert unknown.exit_code != 0 and "'nope'" in unknown.output
    no_baseline = runner.invoke(logs_cmd, ["--run", "good-a", "--diff"])
    assert no_baseline.exit_code != 0 and "no earlier successful run" in no_baseline.output
    assert runner.invoke(logs_cmd, ["--runs", "--diff"]).exit_code == 2
    assert runner.invoke(logs_cmd, ["--diff"]).exit_code == 2


def test_capture_leaves_the_passing_error_untouched() -> None:
    """Regression: an immutable error type kept its own type through a step."""
    from dataclasses import dataclass

    @dataclass(frozen=True, slots=True)
    class Immutable(RuntimeError):
        reason: str

    with pytest.raises(Immutable), capture.capture_user_output():
        raise Immutable("contract failed")


def test_a_number_that_did_not_change_is_never_outside() -> None:
    from phlo.runs.diff import _outside

    # A share-of-the-range tolerance turns inside out below zero.
    assert _outside("change", -5.0, [-5.0]) is None
    assert _outside("change", -5.0, [-9.0, -1.0]) is None


def _began(run_id: str, asset: str, *, second: int, span: str) -> dict[str, Any]:
    event = _event(run_id, "work.started", minute=9, second=second, asset=asset, span=span)
    event["attributes"] = {"kind": "step", "name": asset}
    return event


def test_why_says_an_asset_was_cancelled_only_when_the_cancel_cut_it_off(tmp_path: Path) -> None:
    cancelled = _event("stopped", "pipeline.run", minute=9, second=50, outcome="cancelled")
    cancelled["correlation"].pop("asset_key", None)
    events = [
        _began("stopped", "built", second=1, span="s1"),
        _event("stopped", "pipeline.step", minute=9, second=2, asset="built", span="s1"),
        _began("stopped", "stuck", second=3, span="s2"),
        _began("stopped", "retried", second=3, span="s3"),
        _event(
            "stopped",
            "pipeline.step",
            minute=9,
            second=4,
            asset="retried",
            span="s3",
            outcome="failure",
        ),
        _began("stopped", "retried", second=5, span="s4"),
        _event(
            "stopped",
            "pipeline.step",
            minute=9,
            second=6,
            asset="interrupted",
            span="s5",
            outcome="failure",
            attributes={"stopped": True},
        ),
        _event(
            "stopped",
            "pipeline.step",
            minute=9,
            second=7,
            asset="broken",
            span="s6",
            outcome="failure",
        ),
    ]
    (tmp_path / "ended").mkdir()
    root = _project(tmp_path / "ended", [*events, cancelled])

    answers = {
        name: explain(root, *find_subject(root, name))
        for name in ("built", "stuck", "retried", "interrupted", "broken")
    }

    assert {name: answer.status for name, answer in answers.items()} == {
        "built": "ok",
        "stuck": "cancelled",
        "retried": "cancelled",
        "interrupted": "cancelled",
        "broken": "failed",
    }
    assert answers["stuck"].headline.startswith("stuck was cancelled in its most recent run")

    (tmp_path / "going").mkdir()
    root = _project(tmp_path / "going", [_began("stopped", "stuck", second=3, span="s2")])
    assert explain(root, *find_subject(root, "stuck")).status == "running"
