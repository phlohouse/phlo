"""Tests for what the services did during a run: reading, keeping and showing it."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import pytest

from phlo.infrastructure.container_activity import (
    ContainerActivity,
    ContainerDetail,
    ContainerEvent,
    ContainerLine,
    parse_detail,
    parse_event,
)
from phlo.runs import journal, recorder, services
from phlo.runs.normal import reduce
from phlo.runs.render import render_answer, render_tree
from phlo.runs.tree import build_run_tree
from phlo.runs.why import explain, find_subject

if TYPE_CHECKING:
    from pathlib import Path

ASSET = "dlt_events"
RUN = "run-one"
HOST = "24f1e2705633"
GB = 1024**3


def _at(second: float, minute: int = 0) -> str:
    return f"2026-12-10T14:{minute:02d}:{second:06.3f}Z"


def _event(
    name: str,
    second: float,
    *,
    run: str = RUN,
    minute: int = 0,
    span: str | None = None,
    parent: str | None = None,
    duration_ms: float | None = None,
    outcome: str = "success",
    attributes: dict[str, Any] | None = None,
    error: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "event_id": f"{run}-{name}-{span}-{minute}-{second}",
        "event": name,
        "outcome": outcome,
        "severity": "error" if outcome == "failure" else "info",
        "started_at": _at(second, minute),
        "observed_at": _at(second, minute),
        "duration_ms": duration_ms,
        "attributes": attributes or {},
        "error": error,
        "correlation": {
            "run_id": run,
            "span_id": span,
            "parent_span_id": parent,
            "asset_key": ASSET,
            "extra": {"retry_number": 0},
        },
    }


def _cut_off_run() -> list[dict[str, Any]]:
    """A run whose process was killed: one finished stage, one log line, no step."""
    return [
        _event("pipeline.stage", 1, span="x", duration_ms=500, attributes={"stage": "extract"}),
        _event(
            "application.log", 2, attributes={"message": "building the payload", "level": "INFO"}
        ),
    ]


def _failed_run(run: str = RUN, minute: int = 0) -> list[dict[str, Any]]:
    """A run whose write stage could not reach the catalogue."""
    error = {"message": "connection refused", "exception_type": "ConnectionError"}
    common = {"run": run, "minute": minute}
    return [
        _event(
            "pipeline.step",
            1,
            span="s",
            duration_ms=30000,
            outcome="failure",
            error=error,
            **common,
        ),
        _event(
            "pipeline.stage",
            1,
            span="x",
            parent="s",
            duration_ms=25000,
            attributes={"stage": "extract"},
            **common,
        ),
        _event(
            "pipeline.stage",
            27,
            span="w",
            parent="s",
            duration_ms=100,
            outcome="failure",
            attributes={"stage": "write"},
            error=error,
            **common,
        ),
        _event("pipeline.run", 31, duration_ms=30000, outcome="failure", **common),
    ]


def _good_run(run: str, minute: int) -> list[dict[str, Any]]:
    common = {"run": run, "minute": minute}
    return [
        _event("pipeline.step", 1, span="s", duration_ms=3000, **common),
        _event(
            "pipeline.stage",
            1,
            span="x",
            parent="s",
            duration_ms=1000,
            attributes={"stage": "extract"},
            **common,
        ),
        _event(
            "pipeline.stage",
            2,
            span="w",
            parent="s",
            duration_ms=1000,
            attributes={"stage": "write"},
            **common,
        ),
        _event("pipeline.run", 5, duration_ms=3000, **common),
    ]


def _project(tmp_path: Path, *runs: list[dict[str, Any]], host: str = HOST) -> Path:
    (tmp_path / ".phlo").mkdir(exist_ok=True)
    root = tmp_path / ".phlo" / "runs" / "journal"
    drain = journal.RunJournalDrain(root, session="t")
    drain._host = host
    for events in runs:
        drain.emit_raw([json.dumps(event).encode() for event in events])
    drain.close()
    return root


def _detail(service: str, hostname: str, **changes: Any) -> ContainerDetail:
    values: dict[str, Any] = {
        "service": service,
        "name": f"fresh-{service}-1",
        "container_id": hostname + "0" * 52,
        "hostname": hostname,
        "status": "running",
        "started_at": "2026-12-10T13:00:00.000000000Z",
        "finished_at": "",
        "exit_code": 0,
        "out_of_memory": False,
        "restart_count": 0,
        "memory_limit": 4 * GB,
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
        self.asked = 0

    def project_events(self, project_name: str, *, since: datetime, until: datetime):
        self.asked += 1
        return list(self.events)

    def project_container_details(self, project_name: str):
        return list(self.details)

    def container_output(self, container: str, *, since: datetime, until: datetime, limit: int):
        return list(self.output.get(container, []))

    def watch_events_command(self) -> list[str]:
        return ["true"]


def _runtime_event(service: str, hostname: str, action: str, second: float, **more: Any):
    return ContainerEvent(
        service=service,
        container=f"fresh-{service}-1",
        container_id=hostname + "0" * 52,
        action=action,
        at=_at(second),
        **more,
    )


def _with_services(root: Path, runtime: object, *, run: str = RUN, finished: bool = True):
    events = services.ensure_report(
        root,
        run,
        journal.run_events(root, run),
        backend=runtime,
        project_name="fresh",
        finished=finished,
        now=datetime(2026, 12, 10, 14, 5, tzinfo=UTC),
    )
    return build_run_tree(run, events)


def test_a_fake_runtime_has_the_capability() -> None:
    assert isinstance(FakeRuntime([]), ContainerActivity)
    assert not isinstance(object(), ContainerActivity)


def test_a_run_cut_off_by_memory_names_that_as_its_cause(tmp_path: Path) -> None:
    root = _project(tmp_path, _cut_off_run())
    runtime = FakeRuntime(
        [_detail("dagster", HOST), _detail("trino", "aaaaaaaaaaaa")],
        [_runtime_event("dagster", HOST, "out_of_memory", second) for second in (5, 45)],
    )

    tree = _with_services(root, runtime, finished=False)

    assert tree.status == "failed"
    cause = tree.cause()
    assert cause is not None and cause.error_type == "OutOfMemory"
    assert cause.message == (
        "the dagster container, which was running this run, ran out of memory (limit 4 GB)"
    )
    assert cause.step == ASSET and cause.attempts == 2
    assert cause.last_work == '"building the payload"'
    text = "\n".join(render_tree(tree))
    assert "dagster  ran out of memory (limit 4 GB)  2 times" in text
    assert "(this run was running in it)" in text
    assert "1 others had nothing to report" in text
    assert "No steps were recorded" not in text
    # The run is over once its container went down, so the account is kept
    # and the run lists as failed.
    assert journal.resolve_run(root, "last-failed").run_id == RUN
    assert any(e["event"] == services.SWEEP for e in journal.run_events(root, RUN))


def test_the_account_is_read_once_and_then_kept(tmp_path: Path) -> None:
    root = _project(tmp_path, _failed_run())
    runtime = FakeRuntime(
        [_detail("dagster", HOST), _detail("nessie", "bbbbbbbbbbbb")],
        [_runtime_event("nessie", "bbbbbbbbbbbb", "killed", 10, signal="9")],
    )

    first = _with_services(root, runtime)
    again = _with_services(root, FakeRuntime([]))

    assert runtime.asked == 1
    assert [e.action for e in again.services.events] == ["killed"]
    assert first.services.to_dict()["events"] == again.services.to_dict()["events"]
    # What the services did does not move when the run happened.
    assert journal.resolve_run(root, RUN).ended_at == _at(31)


def test_a_service_killed_mid_run_is_shown_with_its_last_lines(tmp_path: Path) -> None:
    root = _project(tmp_path, _failed_run())
    lines = [ContainerLine(at=_at(second), text=f"INFO request {second}") for second in (3, 6, 9)]
    lines.append(ContainerLine(at=_at(20), text="INFO after the fall"))
    runtime = FakeRuntime(
        [_detail("dagster", HOST), _detail("nessie", "bbbbbbbbbbbb")],
        [
            _runtime_event("nessie", "bbbbbbbbbbbb", "killed", 10, signal="9"),
            _runtime_event("nessie", "bbbbbbbbbbbb", "died", 10.2, exit_code=137),
        ],
        {"fresh-nessie-1": lines},
    )

    text = "\n".join(render_tree(_with_services(root, runtime)))

    assert (
        "nessie  was killed (signal 9, exit code 137)  " in text
        and "during dlt_events > extract  and did not come back" in text
    )
    assert text.count("was killed") == 1
    assert "its last lines before that:" in text and "INFO request 9" in text
    assert "after the fall" not in text
    assert "Cause  ConnectionError: connection refused" in text


def test_problem_lines_are_kept_but_not_the_runs_own(tmp_path: Path) -> None:
    root = _project(tmp_path, _failed_run())
    runtime = FakeRuntime(
        [_detail("dagster", HOST), _detail("trino", "aaaaaaaaaaaa")],
        output={
            "fresh-dagster-1": [ContainerLine(at=_at(5), text="ERROR step failed")],
            "fresh-trino-1": [
                ContainerLine(at=_at(4), text="2026 INFO all good"),
                ContainerLine(at=_at(5), text="2026 ERROR Query 20261210_1 exceeded memory"),
                ContainerLine(at=_at(6), text="2026 ERROR Query 20261210_2 exceeded memory"),
                ContainerLine(at=_at(7), text="2026 WARN slow split"),
            ],
        },
    )

    tree = _with_services(root, runtime)

    assert {line.service for line in tree.services.lines} == {"trino"}
    text = "\n".join(render_tree(tree))
    assert "error 2026 ERROR Query 20261210_1 exceeded memory  x2" in text
    assert "warn  2026 WARN slow split" in text
    assert "all good" not in text


def test_a_service_already_down_is_reported_as_not_running(tmp_path: Path) -> None:
    root = _project(tmp_path, _failed_run())
    runtime = FakeRuntime(
        [
            _detail("dagster", HOST),
            _detail(
                "nessie",
                "bbbbbbbbbbbb",
                status="exited",
                exit_code=137,
                finished_at="2026-12-10T13:58:00.000000000Z",
            ),
            _detail(
                "minio-setup",
                "cccccccccccc",
                status="exited",
                exit_code=0,
                finished_at="2026-12-10T13:00:05.000000000Z",
            ),
        ]
    )

    tree = _with_services(root, runtime)

    assert [(e.service, e.action) for e in tree.services.went_down] == [("nessie", "not_running")]
    assert "nessie  was not running (exit code 137)  since " in "\n".join(render_tree(tree))


def test_a_setup_job_that_finished_during_the_run_did_not_go_down() -> None:
    finished = services.ServiceEvent("minio-setup", "died", "2026-12-10T14:09:10.000Z", exit_code=0)
    stopped = [
        services.ServiceEvent("trino", "killed", "2026-12-10T14:09:10.000Z", signal="15"),
        services.ServiceEvent("trino", "died", "2026-12-10T14:09:11.000Z", exit_code=0),
    ]

    report = services.ServiceReport(events=[finished, *stopped])

    assert [(event.service, event.action) for event in report.went_down] == [("trino", "killed")]


def test_why_guesses_from_services_and_rules_out_the_usual(tmp_path: Path) -> None:
    root = _project(tmp_path, _good_run("good-run", 1), _failed_run("bad-run", 9))
    recorded = [
        # Down before both runs, so it cannot be what changed.
        ("trino", "aaaaaaaaaaaa", "died", "2026-12-10T13:50:00.000Z", 137),
        ("nessie", "bbbbbbbbbbbb", "died", "2026-12-10T14:09:10.000Z", 137),
    ]
    drain = journal.RunJournalDrain(root, session=recorder.SESSION)
    for service, hostname, action, at, exit_code in recorded:
        event = ContainerEvent(
            service, f"fresh-{service}-1", hostname + "0" * 52, action, at, exit_code
        )
        drain.emit_raw([recorder.event_record(event, _detail(service, hostname))])
    drain.close()

    found = find_subject(root, ASSET)
    assert found is not None
    answer = explain(root, *found)

    assert answer.cause[0] == "ConnectionError: connection refused"
    assert answer.probably[0].startswith("nessie was killed (exit 137) at ")
    assert answer.probably[0].endswith("during dlt_events > extract")
    assert not any("trino" in line for line in answer.probably)
    assert "trino was not running (exit code 137) in the last good run too" in answer.not_cause
    assert "Probably" in "\n".join(render_answer(answer))


def test_why_explains_an_asset_whose_run_was_cut_off(tmp_path: Path) -> None:
    root = _project(tmp_path, _cut_off_run())
    runtime = FakeRuntime(
        [_detail("dagster", HOST)], [_runtime_event("dagster", HOST, "out_of_memory", 5)]
    )
    _with_services(root, runtime, finished=False)

    found = find_subject(root, ASSET)
    assert found is not None
    answer = explain(root, *found)

    assert answer.status == "failed"
    assert answer.cause[0].startswith("OutOfMemory: the dagster container")
    assert "cut off before it could report an error" in answer.note


def test_without_an_account_a_failed_run_says_so(tmp_path: Path) -> None:
    root = _project(tmp_path, _failed_run())

    tree = _with_services(root, object())
    quiet = _with_services(root, FakeRuntime([_detail("dagster", HOST)]))

    assert "services  what they did during this run is not known" in "\n".join(render_tree(tree))
    assert "they were not being watched for the whole run" in "\n".join(render_tree(quiet))


def test_a_container_stopped_after_the_last_step_is_not_a_failed_run(tmp_path: Path) -> None:
    events = [event for event in _good_run(RUN, 0) if event["event"] != "pipeline.run"]
    root = _project(tmp_path, events)
    runtime = FakeRuntime(
        [_detail("dagster", HOST)], [_runtime_event("dagster", HOST, "killed", 4, signal="15")]
    )

    tree = _with_services(root, runtime)

    assert tree.status == "ok" and tree.cause() is None


def test_recorder_periods_say_whether_a_window_was_watched(tmp_path: Path) -> None:
    root = _project(tmp_path, _failed_run())
    start = datetime(2026, 12, 10, 14, 0, tzinfo=UTC)
    recorder._write_state(
        root,
        {
            "token": "t",
            "alive_at": "2026-12-10T14:10:00.000Z",
            "periods": [["2026-12-10T13:00:00.000Z", "2026-12-10T14:10:00.000Z"]],
        },
    )

    assert recorder.covered(root, start, start + timedelta(minutes=5))
    assert not recorder.covered(root, start, start + timedelta(minutes=30))
    assert not recorder.covered(root, start - timedelta(hours=2), start)
    assert recorder.is_running(root, now=start + timedelta(minutes=10, seconds=20))
    assert not recorder.is_running(root, now=start + timedelta(minutes=12))
    tree = _with_services(root, FakeRuntime([_detail("dagster", HOST)]))
    assert "services  nothing to report from 1 services" in "\n".join(render_tree(tree))


def test_the_recorder_writes_events_as_they_happen(tmp_path: Path) -> None:
    root = _project(tmp_path, _failed_run())
    watcher = recorder.Recorder(root, FakeRuntime([_detail("nessie", "bbbbbbbbbbbb")]), "fresh")
    watcher._refresh()
    docker_line = json.dumps(
        {
            "Type": "container",
            "Action": "oom",
            "Actor": {
                "ID": "bbbbbbbbbbbb" + "0" * 52,
                "Attributes": {
                    "name": "fresh-nessie-1",
                    "com.docker.compose.service": "nessie",
                    "com.docker.compose.project": "fresh",
                },
            },
            "timeNano": 1796911210500000000,
        }
    )

    watcher._record(docker_line)
    watcher._record("not json")
    watcher._record(docker_line.replace('"fresh"', '"another-project"'))
    watcher._drain.close()

    moment = datetime.fromtimestamp(1796911210.5, tz=UTC)
    kept = services.recorded_events(
        root, moment - timedelta(minutes=1), moment + timedelta(minutes=1)
    )
    assert [(e.service, e.action, e.memory_limit, e.hostname) for e in kept] == [
        ("nessie", "out_of_memory", 4 * GB, "bbbbbbbbbbbb")
    ]


def test_recording_can_be_turned_off_in_phlo_yaml() -> None:
    assert recorder.enabled(None) and recorder.enabled({"infrastructure": {}})
    assert not recorder.enabled({"infrastructure": {"record_service_events": False}})


def test_runtime_events_are_read_in_docker_and_podman_form() -> None:
    docker = {
        "Action": "die",
        "Actor": {
            "ID": "abc",
            "Attributes": {
                "name": "fresh-trino-1",
                "exitCode": "137",
                "com.docker.compose.service": "trino",
            },
        },
        "timeNano": 1796911210500000000,
    }
    podman = {
        "Status": "died",
        "ID": "abc",
        "Name": "fresh_trino_1",
        "ContainerExitCode": 137,
        "Attributes": {"io.podman.compose.service": "trino"},
        "Time": "2026-12-10T14:00:10.5Z",
    }
    unhealthy = {**docker, "Action": "health_status: unhealthy"}
    healthy = {**docker, "Action": "health_status: healthy"}
    exec_noise = {**docker, "Action": "exec_start: sh"}

    for raw in (docker, podman):
        event = parse_event(raw)
        assert event is not None
        assert (event.service, event.action, event.exit_code) == ("trino", "died", 137)
    assert parse_event(unhealthy).action == "unhealthy"
    assert parse_event(healthy) is None and parse_event(exec_noise) is None


def test_container_detail_is_read_from_inspect() -> None:
    detail = parse_detail(
        {
            "Id": "24f1e2705633aa",
            "Name": "/fresh-dagster-1",
            "RestartCount": 2,
            "Config": {"Hostname": HOST, "Labels": {"com.docker.compose.service": "dagster"}},
            "State": {
                "Status": "running",
                "OOMKilled": True,
                "ExitCode": 0,
                "StartedAt": "2026-12-10T13:00:00Z",
                "FinishedAt": "0001-01-01T00:00:00Z",
            },
            "HostConfig": {"Memory": 4 * GB},
        }
    )

    assert detail is not None
    assert (detail.service, detail.hostname, detail.memory_limit) == ("dagster", HOST, 4 * GB)
    assert detail.out_of_memory and detail.restart_count == 2 and detail.finished_at == ""
    assert parse_detail({"Config": {"Labels": {}}}) is None
    assert services.size(512 * 1024**2) == "512 MB" and services.size(int(1.5 * GB)) == "1.5 GB"


def test_lines_are_levelled_by_what_they_say() -> None:
    assert services.level_of("2026-12-10 ERROR boom") == "error"
    assert services.level_of('{"level":"error","msg":"x"}') == "error"
    assert services.level_of("level=warn msg=slow") == "warn"
    assert services.level_of("GET /errors HTTP/1.1 200") is None
    # Trino lists its settings, and one is set to WARN.
    assert services.level_of("\x1b[32mINFO\x1b[0m main io.trino PROPERTY WARN") is None
    assert services.level_of("INFO Out of memory") == "error"


@pytest.mark.parametrize(
    ("line", "level"),
    [
        ('{"level":"info","msg":"warning: ERROR is a word here"}', None),
        ('{"msg":"a warning","severity":"INFO"}', None),
        ('time=12:00 level=info msg="warning about nothing"', None),
        ('level="debug" msg=WARN', None),
        ('{"level":"warning","msg":"slow"}', "warn"),
        ("lvl=err msg=gone", "error"),
        ('INFO wrote {"level": "error"}', None),
        ("warning: this line gives no level of its own", "warn"),
    ],
)
def test_the_level_that_a_line_gives_itself_decides(line: str, level: str | None) -> None:
    assert services.level_of(line) == level
    assert reduce(line)[2] == level


def test_a_finished_command_reads_its_runs_again_with_the_services(
    tmp_path: Path, monkeypatch
) -> None:
    from phlo.runs import live

    root = _project(tmp_path, _cut_off_run())
    runtime = FakeRuntime(
        [_detail("dagster", HOST)], [_runtime_event("dagster", HOST, "out_of_memory", 5)]
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PHLO_PROJECT_PATH", raising=False)
    monkeypatch.setattr(services, "_project", lambda: (runtime, "fresh"))
    monkeypatch.setattr(recorder, "ensure_running", lambda *args, **kwargs: False)
    before = [build_run_tree(RUN, journal.run_events(root, RUN))]
    assert not before[0].failed

    after = live.with_service_activity(before)

    assert after[0].failed
    assert "Cause  OutOfMemory" in "\n".join(live.run_failure_lines(after[0]))


def _record_death(root: Path, service: str, hostname: str, at: str) -> None:
    drain = journal.RunJournalDrain(root, session=recorder.SESSION)
    event = ContainerEvent(service, f"fresh-{service}-1", hostname + "0" * 52, "died", at, 143)
    drain.emit_raw([recorder.event_record(event, _detail(service, hostname))])
    drain.close()


def test_a_service_running_now_outranks_a_death_in_the_history(tmp_path: Path) -> None:
    """Regression: a stop and start the recorder half missed left 'was not running'."""
    root = _project(tmp_path, _failed_run())
    _record_death(root, "nessie", "bbbbbbbbbbbb", "2026-12-10T13:40:00.000Z")
    running = _detail("nessie", "dddddddddddd", started_at="2026-12-10T13:45:00.000000000Z")

    tree = _with_services(root, FakeRuntime([_detail("dagster", HOST), running]))

    assert tree.services.went_down == []


def test_with_no_runtime_to_ask_the_history_stands(tmp_path: Path) -> None:
    root = _project(tmp_path, _failed_run())
    _record_death(root, "nessie", "bbbbbbbbbbbb", "2026-12-10T13:40:00.000Z")

    tree = build_run_tree(RUN, services.recorded_run_events(root, RUN))

    assert [(e.service, e.action) for e in tree.services.went_down] == [("nessie", "not_running")]


def test_the_recorder_notes_containers_already_up(tmp_path: Path) -> None:
    root = _project(tmp_path, _failed_run())
    up = _detail("nessie", "bbbbbbbbbbbb", started_at="2026-12-10T13:45:00.123456789Z")
    down = _detail("trino", "aaaaaaaaaaaa", status="exited")
    watcher = recorder.Recorder(root, FakeRuntime([up, down]), "fresh")
    watcher._refresh()

    watcher._note_running()
    watcher._drain.close()

    moment = datetime(2026, 12, 10, 13, 45, tzinfo=UTC)
    kept = services.recorded_events(root, moment, moment + timedelta(minutes=1))
    assert [(e.service, e.action, e.at) for e in kept] == [
        ("nessie", "started", "2026-12-10T13:45:00.123Z")
    ]


def test_the_recorder_keeps_how_each_service_is(tmp_path: Path) -> None:
    root = _project(tmp_path, _failed_run())
    assert recorder.recorded_services(root) is None
    runtime = FakeRuntime(
        [
            _detail("nessie", "bbbbbbbbbbbb", health="healthy"),
            _detail("charts", "cccccccccccc", status="restarting", restart_count=3, exit_code=3),
        ]
    )
    watcher = recorder.Recorder(root, runtime, "fresh")
    assert watcher._beat() and watcher._find_containers() and watcher._beat()

    recorded = recorder.recorded_services(root)
    assert recorded is not None
    project, seen, states = recorded
    assert project == "fresh" and (datetime.now(UTC) - seen).total_seconds() < 60
    assert [(s.service, s.state) for s in states] == [
        ("charts", "restarting"),
        ("nessie", "healthy"),
    ]

    # A runtime that stops answering does not empty the list.
    runtime.details = []
    watcher._refresh()
    watcher._beat()
    watcher._drain.close()
    assert recorder.recorded_services(root) == recorded


def test_the_recorder_waits_for_containers_a_command_is_replacing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(recorder, "_FIRST_READ_WAIT_SECONDS", 0)
    root = _project(tmp_path, _failed_run())
    answers = iter([[], [], [_detail("nessie", "bbbbbbbbbbbb")]])

    class Replacing(FakeRuntime):
        def project_container_details(self, project_name: str):
            return next(answers, [])

    watcher = recorder.Recorder(root, Replacing([]), "fresh")
    assert watcher._find_containers()
    assert not watcher._find_containers()
    watcher._drain.close()


@pytest.mark.parametrize(
    ("message", "blamed"),
    [
        ("column amount: 3 values are not numbers", False),
        ("connection refused", True),
        ("HTTPConnectionPool(host='charts', port=8088): read failed", True),
        ("could not connect to nessie:19120", False),
    ],
)
def test_why_blames_a_service_only_for_an_error_it_could_cause(
    tmp_path: Path, message: str, blamed: bool
) -> None:
    recorded = json.dumps(_failed_run("bad-run", 9))
    recorded = recorded.replace("connection refused", message)
    failed = json.loads(recorded.replace("ConnectionError", "ValueError"))
    root = _project(tmp_path, _good_run("good-run", 1), failed)
    drain = journal.RunJournalDrain(root, session=recorder.SESSION)
    for service, hostname, action, at, code in (
        ("charts", "cccccccccccc", "died", "2026-12-10T14:09:10.000Z", 3),
        ("nessie", "bbbbbbbbbbbb", "started", "2026-12-10T14:09:11.000Z", None),
    ):
        event = ContainerEvent(service, f"fresh-{service}-1", hostname + "0" * 52, action, at, code)
        drain.emit_raw([recorder.event_record(event, _detail(service, hostname))])
    drain.close()

    found = find_subject(root, ASSET)
    assert found is not None
    answer = explain(root, *found)

    assert any("charts" in line for line in answer.probably) is blamed
    ruled_out = "charts exited with code 3 meanwhile, but the error is not about it"
    assert (ruled_out in answer.not_cause) is not blamed
