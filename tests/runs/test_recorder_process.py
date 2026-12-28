"""The recorder as a process: what starts it, what it writes, and what ends it."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from phlo.infrastructure import container_backend, utils
from phlo.infrastructure.container_activity import ContainerDetail
from phlo.runs import journal, recorder


def _detail(service: str = "nessie", identity: str = "b" * 64, **changes: Any) -> ContainerDetail:
    values: dict[str, Any] = {
        "service": service,
        "name": f"shop-{service}-1",
        "container_id": identity,
        "hostname": identity[:12],
        "status": "running",
        "started_at": "2026-12-10T13:00:00.123456789Z",
        "finished_at": "",
        "exit_code": 0,
        "out_of_memory": False,
        "restart_count": 0,
        "memory_limit": 1024,
    }
    return ContainerDetail(**{**values, **changes})


class Runtime:
    """A runtime with fixed containers whose event stream is a real program's output."""

    def __init__(self, details: list[ContainerDetail], stream: str = "") -> None:
        self.details = details
        self.stream = stream
        self.looks: list[str] = []
        self.streams = 0

    def project_events(self, project_name: str, *, since: datetime, until: datetime):
        return []

    def project_container_details(self, project_name: str):
        self.looks.append(project_name)
        return list(self.details)

    def container_output(self, container: str, *, since: datetime, until: datetime, limit: int):
        return []

    def watch_events_command(self) -> list[str]:
        self.streams += 1
        return [sys.executable, "-c", self.stream or "pass"]


def _docker_event(action: str, *, project: str = "shop", identity: str = "b" * 64, **more: str):
    return {
        "Type": "container",
        "Action": action,
        "Actor": {
            "ID": identity,
            "Attributes": {
                "com.docker.compose.project": project,
                "com.docker.compose.service": "nessie",
                "name": "shop-nessie-1",
                **more,
            },
        },
        "timeNano": 1_797_861_600_000_000_000,
    }


@pytest.fixture
def root(tmp_path: Path) -> Path:
    folder = tmp_path / ".phlo" / "runs" / "journal"
    folder.mkdir(parents=True)
    return folder


def _service_events(root: Path) -> list[dict[str, Any]]:
    since = datetime(2026, 1, 1, tzinfo=UTC)
    return [
        event["attributes"]
        for event in journal.iter_events(root, since=since, session=recorder.SESSION)
        if event.get("event") == "service.event"
    ]


def test_a_recorder_writes_the_starts_it_missed_and_what_the_stream_says(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lines = [
        json.dumps(_docker_event("die", exitCode="137")),
        "not json",
        json.dumps(["a", "list"]),
        json.dumps(_docker_event("die", project="another")),
    ]
    runtime = Runtime([_detail()], f"print({chr(10).join(lines)!r})")
    watcher = recorder.Recorder(root, runtime, "shop")
    # The stream ends at once; a real recorder would wait five seconds and follow it again.
    monkeypatch.setattr(watcher, "_keep_alive", lambda: None)
    monkeypatch.setattr(watcher, "_learn", lambda: None)
    monkeypatch.setattr(watcher._stop, "wait", lambda seconds=None: watcher._stop.set())
    watcher.run()

    started, died = _service_events(root)
    assert (started["action"], started["at"]) == ("started", "2026-12-10T13:00:00.123Z")
    assert (died["action"], died["exit_code"], died["service"]) == ("died", 137, "nessie")
    assert started["memory_limit"] == died["memory_limit"] == 1024
    assert started["hostname"] == "b" * 12
    assert recorder.read_state(root)["project"] == "shop"


def test_a_stream_that_keeps_ending_at_once_is_given_up(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime = Runtime([_detail()])
    watcher = recorder.Recorder(root, runtime, "shop")
    monkeypatch.setattr(watcher, "_keep_alive", lambda: None)
    monkeypatch.setattr(watcher, "_learn", lambda: None)
    waits: list[float | None] = []
    monkeypatch.setattr(watcher._stop, "wait", lambda seconds=None: waits.append(seconds))
    watcher.run()
    assert runtime.streams == 5
    assert waits == [5.0] * 5
    assert watcher._stop.is_set()


def test_a_runtime_without_its_program_ends_the_recorder(root: Path) -> None:
    runtime = Runtime([_detail()])
    runtime.watch_events_command = lambda: ["/no/such/program"]
    watcher = recorder.Recorder(root, runtime, "shop")
    watcher.run()
    assert watcher._stop.is_set()


def test_a_recorder_with_nothing_to_watch_does_not_follow_events(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(recorder, "_FIRST_READ_WAIT_SECONDS", 0)
    runtime = Runtime([])
    recorder.Recorder(root, runtime, "shop").run()
    assert runtime.streams == 0
    assert len(runtime.looks) == recorder._FIRST_READS


def test_a_second_recorder_leaves_the_first_alone(root: Path) -> None:
    first = recorder.Recorder(root, Runtime([_detail()]), "shop")
    assert first._beat()
    runtime = Runtime([_detail()])
    recorder.Recorder(root, runtime, "shop").run()
    assert runtime.looks == []
    assert recorder.read_state(root)["token"] == first.token


def test_only_a_running_container_counts_as_started(root: Path) -> None:
    details = [
        _detail("trino", "c" * 64, status="exited"),
        _detail("minio", "d" * 64, started_at=""),
        _detail("nessie", "e" * 64),
    ]
    watcher = recorder.Recorder(root, Runtime(details), "shop")
    watcher._refresh()
    watcher._note_running()
    watcher._drain.close()
    assert [event["service"] for event in _service_events(root)] == ["nessie"]


def test_an_event_of_a_container_made_since_the_last_look_brings_its_limit(root: Path) -> None:
    runtime = Runtime([])
    watcher = recorder.Recorder(root, runtime, "shop")
    runtime.details = [_detail(memory_limit=2048)]
    watcher._record(json.dumps(_docker_event("start")))
    watcher._drain.close()
    (event,) = _service_events(root)
    assert event["memory_limit"] == 2048
    assert watcher._changed.is_set()


def _alive(watcher: recorder.Recorder, monkeypatch: pytest.MonkeyPatch, seconds: float) -> list:
    """Run the heartbeat on a clock that each wait moves on by ``seconds``."""
    clock = SimpleNamespace(now=1000.0)
    waits: list[float | None] = []

    def wait(timeout: float | None = None) -> bool:
        waits.append(timeout)
        assert len(waits) < 100, "the heartbeat never ends"
        clock.now += seconds
        return False

    monkeypatch.setattr(recorder, "time", SimpleNamespace(monotonic=lambda: clock.now))
    monkeypatch.setattr(watcher._stop, "wait", wait)
    watcher._keep_alive()
    return waits


def test_the_heartbeat_stops_after_three_minutes_without_containers(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime = Runtime([])
    watcher = recorder.Recorder(root, runtime, "shop")
    waits = _alive(watcher, monkeypatch, 10.0)
    # It looks at once, a minute later and a minute after that, and beats between looks.
    assert len(runtime.looks) == 3
    assert waits == [recorder.HEARTBEAT_SECONDS] * 12
    assert watcher._stop.is_set()


def test_a_container_that_comes_back_starts_the_count_again(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    answers = iter([[], [], [_detail()], [], [], []])
    runtime = Runtime([])
    looks: list[int] = []

    def details(project_name: str):
        found = next(answers)
        looks.append(len(found))
        return found

    monkeypatch.setattr(runtime, "project_container_details", details)
    _alive(recorder.Recorder(root, runtime, "shop"), monkeypatch, 60.0)
    assert looks == [0, 0, 1, 0, 0, 0]


def test_a_change_is_looked_at_before_the_minute_is_over(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime = Runtime([_detail()])
    watcher = recorder.Recorder(root, runtime, "shop")
    seen: list[int] = []

    def wait(timeout: float | None = None) -> bool:
        seen.append(len(runtime.looks))
        if len(seen) == 1:
            watcher._changed.set()
        if len(seen) == 3:
            watcher._stop.set()
        return False

    monkeypatch.setattr(recorder, "time", SimpleNamespace(monotonic=lambda: 1000.0))
    monkeypatch.setattr(watcher._stop, "wait", wait)
    watcher._keep_alive()
    assert seen == [1, 2, 2]
    assert not watcher._changed.is_set()


def test_a_look_that_fails_does_not_end_the_learning(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    watcher = recorder.Recorder(root, Runtime([_detail()]), "shop")
    looks: list[int] = []

    def learn_once(now: datetime | None = None) -> int:
        looks.append(1)
        if len(looks) == 2:
            watcher._stop.set()
        raise RuntimeError("the runtime is away")

    monkeypatch.setattr(watcher, "learn_once", learn_once)
    monkeypatch.setattr(recorder, "LEARN_SECONDS", 0)
    watcher._learn()
    assert len(looks) == 2


def test_stopping_ends_the_stream_it_follows(root: Path) -> None:
    runtime = Runtime([_detail()], "import time; time.sleep(60)")
    watcher = recorder.Recorder(root, runtime, "shop")
    thread = threading.Thread(target=watcher.run)
    thread.start()
    try:
        deadline = threading.Event()
        for _ in range(200):
            if watcher._process is not None:
                break
            deadline.wait(0.05)
        assert watcher._process is not None
        watcher.stop()
        assert watcher._process.wait(timeout=10) != 0
    finally:
        watcher._stop.set()
        thread.join(timeout=20)
    assert not thread.is_alive()


def test_old_periods_are_forgotten_and_an_open_one_grows(root: Path) -> None:
    now = datetime.now(UTC)
    old = [recorder._stamp(now - timedelta(days=400)), recorder._stamp(now - timedelta(days=399))]
    recent = [recorder._stamp(now - timedelta(hours=3)), recorder._stamp(now - timedelta(hours=2))]
    recorder._write_state(root, {"token": "gone", "periods": [old, recent, "odd", ["one"]]})
    watcher = recorder.Recorder(root, Runtime([]), "shop")
    assert watcher._beat() and watcher._beat()
    kept = recorder.read_state(root)["periods"]
    assert kept[0] == recent and len(kept) == 2
    assert kept[1][0] == recorder._stamp(watcher._started)


@pytest.mark.parametrize(
    "text", ["", "[1]", "{", '{"services_at": "x"}', '{"services_at": "2026-12-10T13:00:00Z"}']
)
def test_a_state_file_that_says_nothing_useful_is_no_state(root: Path, text: str) -> None:
    recorder.state_path(root).write_text(text)
    assert recorder.recorded_services(root) is None
    assert recorder.periods(root) == []
    assert not recorder.is_running(root)


def test_services_written_by_another_version_are_not_believed(root: Path) -> None:
    state = {"services_at": "2026-12-10T13:00:00Z", "services": [{"colour": "blue"}]}
    recorder._write_state(root, state)
    assert recorder.recorded_services(root) is None


def test_a_period_that_cannot_be_read_is_left_out(root: Path) -> None:
    good = ["2026-12-10T13:00:00.000Z", "2026-12-10T14:00:00.000Z"]
    early = ["2026-12-09T13:00:00.000Z", "2026-12-09T14:00:00.000Z"]
    recorder._write_state(root, {"periods": [good, ["x", good[1]], [good[0], "x"], 3, early]})
    assert [begin.day for begin, _ in recorder.periods(root)] == [9, 10]


def test_a_note_of_a_stop_is_found_only_near_its_time(root: Path) -> None:
    def note(begin: str, end: str, **more: Any) -> bytes:
        attributes = {"action": "stop", "from": begin, "to": end, **more}
        event = {
            "schema_version": "2.0",
            "event_id": f"{begin}{end}",
            "event": recorder.ASKED_EVENT,
            "observed_at": end or "2026-12-10T13:30:00.000Z",
            "attributes": attributes,
        }
        return json.dumps(event, separators=(",", ":")).encode()

    drain = journal.RunJournalDrain(root, session=recorder.SESSION)
    drain.emit_raw(
        [
            note("2026-12-10T13:00:00.000Z", "2026-12-10T13:01:00.000Z", services=["nessie"]),
            note("2026-12-10T13:02:00.000Z", "2026-12-10T13:03:00.000Z", services="all"),
            note("2026-12-10T15:00:00.000Z", "2026-12-10T15:01:00.000Z", services=["late"]),
            note("", "2026-12-10T13:03:00.000Z", services=["no start"]),
        ]
    )
    drain.close()
    since = datetime(2026, 12, 10, 12, tzinfo=UTC)
    found = recorder.asked(root, since, since + timedelta(hours=2))
    assert found == [
        ("2026-12-10T13:00:00.000Z", "2026-12-10T13:01:00.000Z", ["nessie"]),
        ("2026-12-10T13:02:00.000Z", "2026-12-10T13:03:00.000Z", []),
    ]


@pytest.fixture
def command(root: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """What a phlo command would find: a project, its settings and its runtime."""
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(root.parent.parent.parent))
    found = SimpleNamespace(config={}, backend=Runtime([_detail()]), started=[])
    monkeypatch.setattr(journal, "journal_root", lambda project_root=None: root)
    monkeypatch.setattr(utils, "get_project_config", lambda: found.config)
    monkeypatch.setattr(utils, "get_project_name", lambda: "shop")
    monkeypatch.setattr(
        container_backend, "select_project_container_backend", lambda: found.backend
    )
    monkeypatch.setattr(
        recorder,
        "subprocess",
        SimpleNamespace(
            Popen=lambda argv, **options: found.started.append((argv, options)),
            DEVNULL=subprocess.DEVNULL,
        ),
    )
    return found


def test_a_command_starts_the_recorder_apart_from_itself(
    root: Path, command: SimpleNamespace
) -> None:
    assert recorder.ensure_running()
    ((argv, options),) = command.started
    project = str(root.parent.parent.parent)
    assert argv == [sys.executable, "-m", "phlo.runs.recorder", project]
    assert options["cwd"] == project
    # Ctrl-C in the terminal must not reach it.
    assert options["start_new_session"] is True
    assert options["stdin"] == subprocess.DEVNULL
    assert options["stdout"] is options["stderr"]
    assert Path(options["stdout"].name) == root.parent / "recorder.log"
    assert command.backend.looks == ["shop"]


def test_a_command_does_not_start_a_second_recorder(root: Path, command: SimpleNamespace) -> None:
    assert recorder.Recorder(root, command.backend, "shop")._beat()
    assert recorder.ensure_running()
    assert command.started == [] and command.backend.looks == []


@pytest.mark.parametrize(
    "why", ["turned off", "no containers", "a runtime without events", "an error"]
)
def test_a_command_goes_on_without_a_recorder(
    command: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, why: str
) -> None:
    if why == "turned off":
        command.config = {"infrastructure": {"record_service_events": False}}
    elif why == "no containers":
        command.backend.details = []
    elif why == "a runtime without events":
        command.backend = object()
    else:
        monkeypatch.setattr(utils, "get_project_name", lambda: 1 / 0)
    assert recorder.ensure_running() is False
    assert command.started == []


def test_the_name_and_runtime_a_command_already_knows_are_used(command: SimpleNamespace) -> None:
    mine = Runtime([_detail()])
    assert recorder.ensure_running(backend=mine, project_name="other")
    assert mine.looks == ["other"] and command.backend.looks == []


def test_the_process_records_the_project_it_is_given(
    root: Path, command: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(Path(__file__).parent)
    ran: list[tuple[Path, Any, str, Path]] = []
    monkeypatch.setattr(
        recorder.Recorder,
        "run",
        lambda self: ran.append((self.root, self.backend, self.project_name, Path.cwd())),
    )
    project = root.parent.parent.parent
    assert recorder.main([str(project)]) == 0
    assert ran == [(root, command.backend, "shop", project)]
    command.backend = object()
    assert recorder.main([str(project)]) == 1
    assert len(ran) == 1
