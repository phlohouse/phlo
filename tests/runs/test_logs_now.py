"""Tests for the default ``phlo logs`` view: what is running and what is unusual."""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import click
import pytest
from click.testing import CliRunner

from phlo.infrastructure.container_activity import ContainerDetail, ContainerEvent, ContainerLine
from phlo.runs import journal, normal, now, recorder, services
from phlo.runs.render import render_view, window_name
from phlo.runs.tree import build_run_tree

if TYPE_CHECKING:
    from pathlib import Path

ASSET = "dlt_events"
HOST = "24f1e2705633"
NOW = datetime(2026, 12, 10, 14, 30, tzinfo=UTC)


def _at(moment: datetime) -> str:
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _event(
    name: str,
    at: datetime,
    *,
    run: str,
    span: str | None = None,
    parent: str | None = None,
    duration_ms: float | None = None,
    outcome: str = "success",
    attributes: dict[str, Any] | None = None,
    error: dict[str, Any] | None = None,
    asset: str = ASSET,
) -> dict[str, Any]:
    return {
        "event_id": f"{run}-{name}-{span}-{at.timestamp()}",
        "event": name,
        "outcome": outcome,
        "severity": "error" if outcome == "failure" else "info",
        "started_at": _at(at),
        "observed_at": _at(at + timedelta(milliseconds=duration_ms or 0)),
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


def _run(
    run: str,
    at: datetime,
    *,
    rows: int = 100,
    extract_ms: float = 1000,
    failed: bool = False,
    asset: str = ASSET,
) -> list[dict[str, Any]]:
    """A run of one step with an extract and a write stage."""
    error = {"message": "contract failed", "exception_type": "ContractError"} if failed else None
    outcome = "failure" if failed else "success"
    common: dict[str, Any] = {"run": run, "asset": asset}
    return [
        _event(
            "pipeline.stage",
            at,
            span=f"{run}-x",
            parent=f"{run}-s",
            duration_ms=extract_ms,
            attributes={"stage": "extract", "rows": rows},
            **common,
        ),
        _event(
            "pipeline.stage",
            at + timedelta(milliseconds=extract_ms),
            span=f"{run}-w",
            parent=f"{run}-s",
            duration_ms=500,
            outcome=outcome,
            error=error,
            attributes={"stage": "write"},
            **common,
        ),
        _event(
            "pipeline.step",
            at,
            span=f"{run}-s",
            duration_ms=extract_ms + 500,
            outcome=outcome,
            error=error,
            **common,
        ),
        _event(
            "pipeline.run",
            at,
            duration_ms=extract_ms + 2000,
            outcome=outcome,
            **common,
        ),
    ]


def _started(run: str, at: datetime, kind: str, name: str, span: str) -> dict[str, Any]:
    return _event("work.started", at, run=run, span=span, attributes={"kind": kind, "name": name})


def _project(tmp_path: Path, *runs: list[dict[str, Any]]) -> Path:
    (tmp_path / ".phlo").mkdir(exist_ok=True)
    root = tmp_path / ".phlo" / "runs" / "journal"
    drain = journal.RunJournalDrain(root, session="t")
    drain._host = HOST
    for events in runs:
        drain.emit_raw([json.dumps(event).encode() for event in events])
    drain.close()
    return root


def _history(count: int = 4) -> list[list[dict[str, Any]]]:
    """Good runs, one a day, ending the day before ``NOW``."""
    return [
        _run(f"good-{day}", NOW - timedelta(days=day), rows=96 + day) for day in range(count, 0, -1)
    ]


def _detail(service: str, hostname: str = "aaaaaaaaaaaa", **changes: Any) -> ContainerDetail:
    values: dict[str, Any] = {
        "service": service,
        "name": f"fresh-{service}-1",
        "container_id": hostname + "0" * 52,
        "hostname": hostname,
        "status": "running",
        "started_at": "2026-12-09T08:00:00.000000000Z",
        "finished_at": "",
        "exit_code": 0,
        "out_of_memory": False,
        "restart_count": 0,
        "memory_limit": None,
    }
    return ContainerDetail(**{**values, **changes})


class FakeRuntime:
    """A container runtime that answers from fixed lists."""

    def __init__(
        self,
        details: list[ContainerDetail],
        events: list[ContainerEvent] | None = None,
        output: dict[str, list[ContainerLine]] | None = None,
    ) -> None:
        self.details = details
        self.events = events or []
        self.output = output or {}

    def project_events(self, project_name: str, *, since: datetime, until: datetime):
        return list(self.events)

    def project_container_details(self, project_name: str):
        return list(self.details)

    def container_output(self, container: str, *, since: datetime, until: datetime, limit: int):
        return list(self.output.get(container, []))

    def watch_events_command(self) -> list[str]:
        return ["true"]


def _no_services(monkeypatch) -> None:
    monkeypatch.setattr(services, "_project", lambda: None)


def _view(root: Path, **options: Any) -> now.View:
    return now.build_view(root, now=NOW, **options)


# -- what a line reduces to ------------------------------------------------------


def test_lines_that_say_the_same_thing_reduce_to_one_template() -> None:
    first = normal.reduce(
        "2026-12-10T14:00:01.123Z INFO query 20261210_140001_00012_abcde finished in 31ms"
    )
    second = normal.reduce(
        "2026-12-10T14:07:44.001Z INFO query 20261210_140744_00731_zzzzz finished in 1204ms"
    )
    assert first[0] == second[0]
    assert first[1].startswith("INFO query 20261210_140001")
    assert first[2] is None


def test_a_structured_line_is_read_by_its_message_and_level() -> None:
    shape, readable, level = normal.reduce(
        json.dumps({"ts": "x", "level": "error", "msg": "spill failed for task 12"})
    )
    assert readable == "spill failed for task 12"
    assert shape == "spill failed for task N"
    assert level == "error"


def test_reading_the_same_output_twice_counts_it_once() -> None:
    known = normal.Normal(service="trino")
    lines = [
        ("2026-12-10T13:00:00.123456789Z", "server started"),
        ("2026-12-10T13:00:05.987654321Z", "listening on port 8080"),
    ]
    assert known.learn("c", lines) == 2
    assert known.learn("c", lines) == 0
    assert known.templates["server started"].count == 1
    assert known.lines == 2


def _known(since: datetime) -> normal.Normal:
    known = normal.Normal(service="trino")
    known.learn("c", [(_at(since), "server started")])
    return known


def test_nothing_is_new_while_a_service_is_still_being_learned() -> None:
    known = _known(NOW - timedelta(minutes=30))
    known.learn("c", [(_at(NOW - timedelta(minutes=5)), "ERROR disk is full")])
    assert known.learning(NOW)
    assert known.new(NOW - timedelta(hours=1)) == []


def test_only_problems_are_new_in_a_service_first_day() -> None:
    known = _known(NOW - timedelta(hours=5))
    known.learn(
        "c",
        [
            (_at(NOW - timedelta(minutes=9)), "checkpoint starting"),
            (_at(NOW - timedelta(minutes=5)), "ERROR disk is full"),
        ],
    )
    assert not known.learning(NOW)
    assert [seen.sample for _shape, seen in known.new(NOW - timedelta(hours=1))] == [
        "ERROR disk is full"
    ]


def test_any_line_never_seen_is_new_once_a_service_is_known() -> None:
    known = _known(NOW - timedelta(days=3))
    known.learn(
        "c",
        [
            (_at(NOW - timedelta(hours=2)), "an old line"),
            (_at(NOW - timedelta(minutes=9)), "code server: no heartbeat, shutting down"),
            (_at(NOW - timedelta(minutes=5)), "WARN slow"),
        ],
    )
    fresh = [seen.sample for _shape, seen in known.new(NOW - timedelta(hours=1))]
    assert fresh == ["WARN slow", "code server: no heartbeat, shutting down"]


def _ticks(known: normal.Normal, start: datetime, end: datetime, every: int = 30) -> None:
    moment = start
    lines = []
    while moment <= end:
        lines.append((_at(moment), f"sensor tick {int(moment.timestamp())}"))
        moment += timedelta(seconds=every)
    known.learn("c", lines)


def test_lines_that_come_in_clumps_are_not_regular() -> None:
    known = normal.Normal(service="trino")
    lines = []
    for burst in range(40):
        begin = NOW - timedelta(hours=5) + timedelta(minutes=7 * burst)
        lines.extend(
            (_at(begin + timedelta(seconds=n)), f"query {burst}{n} done") for n in range(4)
        )
    known.learn("c", lines)
    assert known.missing(NOW + timedelta(hours=2)) == []


def test_a_regular_line_that_goes_quiet_is_missing() -> None:
    known = normal.Normal(service="daemon")
    _ticks(known, NOW - timedelta(hours=3), NOW - timedelta(minutes=4))
    (seen, usual, silent), *_ = known.missing(NOW)
    assert seen.sample.startswith("sensor tick")
    assert round(usual) == 30
    assert round(silent) == 240
    # Still ticking: nothing is missing.
    _ticks(known, NOW - timedelta(minutes=3, seconds=30), NOW - timedelta(seconds=10))
    assert known.missing(NOW) == []


def test_a_burst_of_activity_is_not_a_rhythm() -> None:
    known = normal.Normal(service="nessie")
    _ticks(known, NOW - timedelta(minutes=20), NOW - timedelta(minutes=10), every=8)
    assert known.missing(NOW) == []


def test_an_outage_does_not_teach_that_silence_is_normal() -> None:
    known = normal.Normal(service="daemon")
    _ticks(known, NOW - timedelta(hours=6), NOW - timedelta(hours=3))
    # Twenty minutes of nothing, then ticking again until four minutes ago.
    _ticks(known, NOW - timedelta(hours=2, minutes=40), NOW - timedelta(minutes=4))
    seen = next(iter(known.templates.values()))
    assert 29 < seen.every < 32
    assert [round(usual) for _seen, usual, _silent in known.missing(NOW)] == [30]


def test_a_restart_is_not_a_silence() -> None:
    known = normal.Normal(service="daemon")
    _ticks(known, NOW - timedelta(hours=9), NOW - timedelta(hours=7))
    # Down for five hours, then up again and ticking.
    back = NOW - timedelta(hours=2)
    moment, lines = back, []
    while moment <= NOW - timedelta(minutes=5):
        lines.append((_at(moment), f"sensor tick {int(moment.timestamp())}"))
        moment += timedelta(seconds=30)
    known.learn("c", lines, up_since=_at(back))
    assert round(next(iter(known.templates.values())).every) == 30
    # A service that has only just come back is given time to settle.
    assert known.missing(NOW, up_since=_at(NOW - timedelta(seconds=30))) == []


def test_a_service_writing_far_more_than_usual_is_noisy() -> None:
    known = normal.Normal(service="trino")
    for hour in range(10, 1, -1):
        begin = NOW - timedelta(hours=hour)
        known.learn("c", [(_at(begin + timedelta(seconds=n)), f"line {n}") for n in range(50)])
    assert known.noisy(NOW - timedelta(hours=1), NOW) is None
    begin = NOW - timedelta(minutes=50)
    known.learn("c", [(_at(begin + timedelta(seconds=n)), f"line {n}") for n in range(900)])
    rate, low, high = known.noisy(NOW - timedelta(hours=1), NOW) or (0, 0, 0)
    assert rate >= 900
    assert (low, high) == (50, 50)


def test_what_is_learned_is_kept_between_reads(tmp_path: Path) -> None:
    root = tmp_path / ".phlo" / "runs" / "journal"
    known = _known(NOW - timedelta(hours=2))
    normal.save(root, known)
    again = normal.load(root, "trino")
    assert again.to_dict() == known.to_dict()
    assert normal.known_services(root) == ["trino"]
    assert normal.load(root, "unknown").lines == 0


def test_the_recorder_learns_each_running_service(tmp_path: Path) -> None:
    root = _project(tmp_path)
    runtime = FakeRuntime(
        [_detail("trino"), _detail("minio", "bbbbbbbbbbbb", status="exited")],
        output={
            "fresh-trino-1": [
                ContainerLine(at="2026-12-10T14:00:00.000000001Z", text="query 12 finished"),
                ContainerLine(at="2026-12-10T14:00:01.000000001Z", text="query 13 finished"),
            ],
            "fresh-minio-1": [ContainerLine(at="2026-12-10T14:00:00.000000001Z", text="x")],
        },
    )
    watcher = recorder.Recorder(root, runtime, "fresh")
    watcher._refresh()
    assert watcher.learn_once(NOW) == 2
    assert watcher.learn_once(NOW) == 0
    assert normal.load(root, "trino").templates["query N finished"].count == 2
    assert normal.known_services(root) == ["trino"]


@pytest.mark.parametrize("state", [{"status": "restarting"}, {"status": "exited", "exit_code": 1}])
def test_the_recorder_learns_what_a_broken_service_wrote(
    tmp_path: Path, state: dict[str, Any]
) -> None:
    root = _project(tmp_path)
    line = ContainerLine(at="2026-12-10T14:00:00.000000001Z", text="ERROR no such module")
    runtime = FakeRuntime([_detail("superset", **state)], output={"fresh-superset-1": [line]})
    watcher = recorder.Recorder(root, runtime, "fresh")
    watcher._refresh()
    assert watcher.learn_once(NOW) == 1
    assert normal.known_services(root) == ["superset"]


def test_the_recorder_does_not_bring_back_a_deleted_project(tmp_path: Path) -> None:
    project = tmp_path / "shop"
    project.mkdir()
    root = _project(project)
    line = ContainerLine(at="2026-12-10T14:00:00.000000001Z", text="query 12 finished")
    runtime = FakeRuntime([_detail("trino")], output={"fresh-trino-1": [line]})
    watcher = recorder.Recorder(root, runtime, "fresh")
    watcher._refresh()
    assert watcher._beat()
    shutil.rmtree(project)
    watcher.learn_once(NOW)
    assert not watcher._beat()
    assert not project.exists()


# -- runs ------------------------------------------------------------------------


def test_a_number_outside_its_normal_range_is_reported(tmp_path: Path, monkeypatch) -> None:
    _no_services(monkeypatch)
    root = _project(tmp_path, *_history(), _run("today", NOW - timedelta(minutes=20), rows=1204))
    view = _view(root)
    assert view.now == []
    (changed,) = [item for item in view.unusual if item.kind == "changed"]
    assert changed.subject == f"{ASSET} > extract"
    assert changed.text == "rows 1,204 (usually 97 to 100)"
    assert changed.hint == "phlo logs --run today --diff"
    assert view.runs_seen == 5


def test_an_ordinary_run_is_not_unusual(tmp_path: Path, monkeypatch) -> None:
    _no_services(monkeypatch)
    root = _project(tmp_path, *_history(), _run("today", NOW - timedelta(minutes=20), rows=99))
    view = _view(root)
    assert view.unusual == []
    lines = render_view(view)
    assert lines[:5] == ["NOW", "  nothing is running", "", "UNUSUAL · last hour", "  nothing"]


def test_too_little_history_makes_no_range(tmp_path: Path, monkeypatch) -> None:
    _no_services(monkeypatch)
    root = _project(tmp_path, *_history(2), _run("today", NOW - timedelta(minutes=20), rows=1204))
    assert _view(root).unusual == []


def test_a_failed_run_is_reported_with_its_cause(tmp_path: Path, monkeypatch) -> None:
    _no_services(monkeypatch)
    root = _project(
        tmp_path, *_history(), _run("bad-run", NOW - timedelta(minutes=20), failed=True)
    )
    (failed,) = [item for item in _view(root).unusual if item.kind == "failed"]
    assert failed.subject == ASSET
    assert failed.text == "failed: ContractError: contract failed"
    assert failed.hint == f"phlo why {ASSET}"


def test_a_run_outside_the_window_is_left_out(tmp_path: Path, monkeypatch) -> None:
    _no_services(monkeypatch)
    root = _project(tmp_path, *_history(), _run("bad-run", NOW - timedelta(hours=3), failed=True))
    assert _view(root).unusual == []
    assert [item.kind for item in _view(root, window=timedelta(hours=6)).unusual] == ["failed"]


def test_a_run_under_way_shows_its_stage_and_the_usual_time(tmp_path: Path, monkeypatch) -> None:
    _no_services(monkeypatch)
    began = NOW - timedelta(seconds=31)
    root = _project(
        tmp_path,
        *_history(),
        [
            _started("live", began, "step", ASSET, "live-s"),
            _started("live", began, "stage", "extract", "live-x"),
        ],
    )
    view = _view(root)
    (running,) = view.now
    assert (running.what, running.doing) == (ASSET, "extract")
    assert round(running.elapsed_ms) == 31000
    assert running.usual == "usually 1.0s"
    assert running.slow
    assert view.unusual == []
    assert "▶ dlt_events · extract · 31.0s so far (usually 1.0s)" in render_view(view)[1]


def test_a_stage_that_reported_is_no_longer_under_way(tmp_path: Path) -> None:
    began = NOW - timedelta(seconds=31)
    events = [
        _started("live", began, "step", ASSET, "live-s"),
        _started("live", began, "stage", "extract", "live-x"),
        _event(
            "pipeline.stage",
            began,
            run="live",
            span="live-x",
            parent="live-s",
            duration_ms=2000,
            attributes={"stage": "extract"},
        ),
        _started("live", began + timedelta(seconds=2), "stage", "write", "live-w"),
    ]
    tree = build_run_tree("live", events)
    assert [(note.kind, note.name) for note in tree.open_work()] == [
        ("step", ASSET),
        ("stage", "write"),
    ]
    assert tree.at_work(_at(NOW)) == f"{ASSET} > write"
    assert tree.at_work(_at(began + timedelta(seconds=1))) == f"{ASSET} > extract"
    # The notes are not part of what the run did.
    assert all(node.event != "work.started" for node in tree.loose)


def test_a_run_that_went_quiet_without_a_result_is_reported(tmp_path: Path, monkeypatch) -> None:
    _no_services(monkeypatch)
    began = NOW - timedelta(minutes=40)
    root = _project(
        tmp_path,
        [
            _started("lost", began, "step", ASSET, "lost-s"),
            _started("lost", began, "stage", "write", "lost-w"),
        ],
    )
    view = _view(root)
    assert view.now == []
    (silent,) = view.unusual
    assert silent.kind == "silent"
    assert silent.text == f"went quiet in {ASSET} > write and gave no result"


def test_an_asset_that_misses_its_turn_is_reported(tmp_path: Path, monkeypatch) -> None:
    _no_services(monkeypatch)
    nightly = [_run(f"night-{day}", NOW - timedelta(days=day, hours=2)) for day in range(9, 2, -1)]
    root = _project(tmp_path, *nightly)
    (stopped,) = _view(root).unusual
    assert stopped.kind == "stopped"
    assert stopped.subject == ASSET
    assert stopped.text == "has not run for 3d 2h (usually every 24h)"


def test_runs_by_hand_are_not_a_schedule(tmp_path: Path, monkeypatch) -> None:
    _no_services(monkeypatch)
    by_hand = [
        _run(f"hand-{n}", NOW - timedelta(hours=5) + timedelta(minutes=2 * n)) for n in range(8)
    ]
    assert _view(_project(tmp_path, *by_hand)).unusual == []


def test_finished_runs_are_reduced_once(tmp_path: Path, monkeypatch) -> None:
    _no_services(monkeypatch)
    root = _project(tmp_path, *_history())
    _view(root)
    assert set(json.loads((root.parent / "normal" / "runs.json").read_text())) == {
        "good-1",
        "good-2",
        "good-3",
        "good-4",
    }
    built = []
    monkeypatch.setattr(now, "build_run_tree", lambda run_id, events: built.append(run_id) or None)
    _view(root)
    assert built == []


# -- services --------------------------------------------------------------------


def _watched(monkeypatch, runtime: FakeRuntime) -> None:
    monkeypatch.setattr(services, "_project", lambda: (runtime, "fresh"))
    monkeypatch.setattr(recorder, "ensure_running", lambda *args, **kwargs: False)


def _down(service: str, at: datetime, **more: Any) -> ContainerEvent:
    return ContainerEvent(
        service=service,
        container=f"fresh-{service}-1",
        container_id="c" * 64,
        action="died",
        at=_at(at),
        **more,
    )


def test_a_service_that_went_down_is_unusual_and_the_rest_are_quiet(
    tmp_path: Path, monkeypatch
) -> None:
    root = _project(tmp_path)
    for name in ("trino", "minio"):
        known = normal.Normal(service=name)
        known.learn("c", [(_at(NOW - timedelta(days=2)), "request 0")])
        known.learn("c", [(_at(NOW - timedelta(minutes=n)), f"request {n}") for n in (9, 5)])
        normal.save(root, known)
    runtime = FakeRuntime(
        [_detail("trino"), _detail("minio", "bbbbbbbbbbbb", status="exited", exit_code=137)],
        events=[_down("minio", NOW - timedelta(minutes=10), exit_code=137)],
    )
    _watched(monkeypatch, runtime)
    view = _view(root)
    (down,) = view.unusual
    assert (down.kind, down.subject) == ("down", "minio")
    assert down.text == "was killed (exit 137) and is still down"
    assert view.quiet == ["trino"]
    assert view.quiet_lines == 2
    assert "QUIET  trino: nothing unusual in 2 lines" in render_view(view)


def test_a_job_that_finished_and_a_stop_that_was_asked_for_are_not_unusual(
    tmp_path: Path, monkeypatch
) -> None:
    root = _project(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PHLO_PROJECT_PATH", raising=False)
    (root.parent / "recorder.json").write_text("{}")
    with recorder.Asked("stop", ["nessie"]) as asked:
        asked._began = NOW - timedelta(minutes=10, seconds=2)
    record = root / NOW.strftime("%Y-%m-%d")
    # Rewrite the note's times to the moment the test looks at.
    for path in root.rglob("services-*.jsonl"):
        note = json.loads(path.read_text())
        note["attributes"]["from"] = _at(NOW - timedelta(minutes=10, seconds=2))
        note["attributes"]["to"] = _at(NOW - timedelta(minutes=9, seconds=50))
        record.mkdir(exist_ok=True)
        path.write_text(json.dumps(note) + "\n")
    runtime = FakeRuntime(
        [_detail("trino")],
        events=[
            _down("minio-setup", NOW - timedelta(minutes=12), exit_code=0),
            _down("nessie", NOW - timedelta(minutes=10), exit_code=143),
            _down("trino", NOW - timedelta(minutes=10), exit_code=1),
            # No exit code is not a clean exit: nothing says it went well.
            _down("postgres", NOW - timedelta(minutes=8), exit_code=None),
        ],
    )
    _watched(monkeypatch, runtime)
    assert sorted((item.kind, item.subject) for item in _view(root).unusual) == [
        ("down", "postgres"),
        ("down", "trino"),
    ]


def test_what_a_service_never_wrote_before_is_new(tmp_path: Path, monkeypatch) -> None:
    root = _project(tmp_path)
    known = normal.Normal(service="daemon")
    known.learn("c", [(_at(NOW - timedelta(days=2)), "started")])
    known.learn(
        "c",
        [
            (_at(NOW - timedelta(minutes=9 - n)), text)
            for n, text in enumerate(
                [
                    "code server: no heartbeat in 20 seconds, shutting down",
                    "ERROR could not reach the code server",
                    "retrying in 5 seconds",
                    "giving up",
                    "bye",
                ]
            )
        ],
    )
    normal.save(root, known)
    young = normal.Normal(service="trino")
    young.learn("c", [(_at(NOW - timedelta(minutes=20)), "ERROR something")])
    normal.save(root, young)
    _watched(monkeypatch, FakeRuntime([_detail("daemon"), _detail("trino", "bbbbbbbbbbbb")]))
    view = _view(root)
    assert [item.text for item in view.unusual if item.kind == "new"] == [
        "and 2 more kinds of line not seen before",
        "retrying in 5 seconds",
        "ERROR could not reach the code server",
        "code server: no heartbeat in 20 seconds, shutting down",
    ]
    assert view.learning == ["trino"]
    assert view.quiet == []
    assert any(line.startswith("LEARNING  trino") for line in render_view(view))


def test_the_view_says_when_the_services_were_not_looked_at(tmp_path: Path, monkeypatch) -> None:
    root = _project(tmp_path)
    _no_services(monkeypatch)
    assert "no container runtime" in _view(root).note
    off = FakeRuntime([], events=[_down("trino", NOW - timedelta(minutes=10), exit_code=143)])
    _watched(monkeypatch, off)
    view = _view(root)
    assert view.note == "the services are not running"
    assert view.unusual == []


def test_windows_are_named_as_people_say_them() -> None:
    assert window_name(3600) == "last hour"
    assert window_name(600) == "last 10 minutes"
    assert window_name(2 * 86400) == "last 2 days"
    assert window_name(90) == "last 90 seconds"


# -- the command -----------------------------------------------------------------


def _cli(tmp_path: Path, monkeypatch):
    from phlo.cli.commands.services.logs import logs_cmd

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PHLO_PROJECT_PATH", raising=False)
    _no_services(monkeypatch)
    return logs_cmd


def test_logs_with_nothing_else_shows_now_and_unusual(tmp_path: Path, monkeypatch) -> None:
    recent = datetime.now(UTC) - timedelta(minutes=5)
    _project(tmp_path, _run("bad-run", recent, failed=True))
    logs_cmd = _cli(tmp_path, monkeypatch)
    shown = CliRunner().invoke(logs_cmd, [])
    assert shown.exit_code == 0, shown.output
    assert "NOW\n  nothing is running" in shown.output
    assert "UNUSUAL · last hour" in shown.output
    assert "failed: ContractError: contract failed" in shown.output
    assert "phlo logs --follow" in shown.output
    wider = CliRunner().invoke(logs_cmd, ["--since", "2d", "--json"])
    body = json.loads(wider.stdout)  # the answer is stdout; stderr may carry logs
    assert body["window_seconds"] == 2 * 86400
    assert [item["kind"] for item in body["unusual"]] == ["failed"]


def test_logs_refuses_a_window_it_cannot_read(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path)
    logs_cmd = _cli(tmp_path, monkeypatch)
    bad = CliRunner().invoke(logs_cmd, ["--since", "yesterday"])
    assert bad.exit_code == 2
    assert "such as 10m, 2h or 1d" in bad.output
    assert CliRunner().invoke(logs_cmd, ["--follow", "--json"]).exit_code == 2
    assert CliRunner().invoke(logs_cmd, ["--verbose"]).exit_code == 2


def test_raw_output_is_still_there_when_asked_for(tmp_path: Path, monkeypatch) -> None:
    from phlo.cli.commands.services import logs as logs_module

    _project(tmp_path)
    logs_cmd = _cli(tmp_path, monkeypatch)
    asked: list[list[str]] = []

    class Done:
        returncode = 0

    monkeypatch.setattr(logs_module, "require_container_backend", lambda name: None)
    monkeypatch.setattr(logs_module, "ensure_compose_project", lambda: tmp_path / ".phlo")
    monkeypatch.setattr(logs_module, "get_project_name", lambda: "fresh")
    monkeypatch.setattr(logs_module, "compose_base_cmd", lambda **kwargs: ["compose"])
    monkeypatch.setattr(
        logs_module, "run_compose", lambda cmd, **kwargs: asked.append(cmd) or Done()
    )
    runner = CliRunner()
    for arguments in (["--all"], ["trino"], ["--tail", "5"], ["--timestamps"]):
        assert runner.invoke(logs_cmd, arguments).exit_code == 0
    assert [cmd[:2] for cmd in asked] == [["compose", "logs"]] * 4
    assert asked[1][-1] == "trino"
    assert runner.invoke(logs_cmd, ["--all", "--json"]).exit_code == 2

    @click.group()
    def services_group() -> None:
        """Stand-in for ``phlo services``."""

    services_group.name = "services"
    services_group.add_command(logs_cmd)
    assert runner.invoke(services_group, ["logs"]).exit_code == 0
    assert len(asked) == 5


# -- the note that work began ----------------------------------------------------


def test_a_stage_notes_in_the_journal_that_it_began(tmp_path: Path, monkeypatch) -> None:
    from phlo import telemetry

    root = tmp_path / ".phlo" / "runs" / "journal"
    drain = journal.RunJournalDrain(root, session="t")
    monkeypatch.setattr(telemetry, "_journal_drain", drain)
    monkeypatch.setattr(
        telemetry,
        "_import_optional",
        lambda module, attr=None: (
            lambda: {"run_id": "live", "asset_key": ASSET, "span_id": "sp", "extra": {"a": 1}}
        ),
    )

    class Scope:
        def __enter__(self) -> str:
            return "event"

        def __exit__(self, *raised: object) -> bool:
            return False

    with telemetry._Announced(Scope(), "stage", "extract") as entered:
        assert entered == "event"
    drain.close()
    (note,) = list(journal.iter_events(root))
    assert note["event"] == "work.started"
    assert note["attributes"].items() >= {"kind": "stage", "name": "extract"}.items()
    assert note["correlation"] == {"run_id": "live", "asset_key": ASSET, "span_id": "sp"}
    tree = build_run_tree("live", [note])
    assert [(n.kind, n.name, n.step) for n in tree.open_work()] == [("stage", "extract", ASSET)]


def test_no_note_is_written_outside_a_run(tmp_path: Path, monkeypatch) -> None:
    from phlo import telemetry

    root = tmp_path / ".phlo" / "runs" / "journal"
    drain = journal.RunJournalDrain(root, session="t")
    monkeypatch.setattr(telemetry, "_journal_drain", drain)
    monkeypatch.setattr(telemetry, "_import_optional", lambda module, attr=None: dict)
    telemetry._note_started("stage", "extract")
    monkeypatch.setattr(telemetry, "_journal_drain", None)
    telemetry._note_started("stage", "extract")
    drain.close()
    assert list(journal.iter_events(root)) == []


def test_a_run_whose_executor_noted_its_end_is_not_running(tmp_path: Path, monkeypatch) -> None:
    """The run's own result, noted as it ends, ends it at once in the view."""
    _no_services(monkeypatch)
    began = NOW - timedelta(seconds=10)
    steps_only = [event for event in _run("done", began) if event["event"] != "pipeline.run"]
    (tmp_path / "without").mkdir()
    (tmp_path / "with").mkdir()
    without = _project(tmp_path / "without", *_history(), steps_only)
    # Steps alone may still be followed by more: the view waits a little.
    assert [running.run_id for running in _view(without).now] == ["done"]

    noted = _event("pipeline.run", began, run="done", duration_ms=3000)
    noted["attributes"] = {"noted_by": "executor"}
    root = _project(tmp_path / "with", *_history(), [*steps_only, noted])
    assert _view(root).now == []


def test_a_result_reported_twice_counts_once(tmp_path: Path) -> None:
    """The executor's note and the sensor's later report are one verdict."""
    events = _run("twice", NOW - timedelta(minutes=5), failed=True)
    sensor = dict(events[-1], event_id="sensor-report")
    root = _project(tmp_path, [*events, sensor])
    (run,) = journal.list_runs(root)
    assert run.failed
    # The failed stage, the failed step and one failed run.
    assert run.errors == 3
