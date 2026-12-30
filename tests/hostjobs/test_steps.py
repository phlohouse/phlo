"""A job says how far it is, and someone can stop it while it can still put things right."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from phlo.hostjobs import helper as helper_module
from phlo.hostjobs import kinds, steps, store
from phlo.hostjobs.going import how_far
from phlo.hostjobs.helper import Helper


@pytest.fixture
def noted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The file that the helper gives to a job's command."""
    monkeypatch.setenv(steps.STEPS_ENV, str(tmp_path / "job.steps"))
    monkeypatch.delenv(steps.WHOSE_ENV, raising=False)
    monkeypatch.setattr(steps, "_at_hand", None)
    yield tmp_path / "job.steps"
    os.environ.pop(steps.WHOSE_ENV, None)


def _states(path: Path) -> list[tuple[str, str]]:
    return [(step.name, step.state) for step in steps.read(path).steps]


def test_a_step_ends_the_one_before_and_says_what_it_is_doing(noted: Path) -> None:
    steps.coming(["Back up", "Stop", "Start"])
    steps.step("Back up")
    steps.part("Copying the tables' files...")
    steps.step("Back up")
    assert _states(noted) == [("Back up", "running")]
    assert steps.read(noted).steps[0].about == "Copying the tables' files"
    steps.step("Stop")

    read = steps.read(noted)
    assert _states(noted) == [("Back up", "worked"), ("Stop", "running")]
    assert read.coming == ["Start"]
    assert read.steps[0].ended_at == read.steps[1].started_at


def test_a_step_that_comes_twice_is_still_to_come_after_the_first(noted: Path) -> None:
    steps.coming(["Stop", "Start", "Install", "Start"])
    for name in ("Stop", "Start"):
        steps.step(name)
    assert steps.read(noted).coming == ["Install", "Start"]


def test_what_failed_stays_failed_when_the_command_goes_back(noted: Path) -> None:
    steps.step("Start")
    steps.went_wrong()
    steps.step("Put the old one back")
    assert _states(noted) == [("Start", "failed"), ("Put the old one back", "running")]
    steps.worked()
    assert _states(noted) == [("Start", "failed"), ("Put the old one back", "worked")]


def test_a_command_inside_another_only_adds_to_its_step(
    noted: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steps.step("Back up")
    monkeypatch.setenv(steps.WHOSE_ENV, "1")
    steps.coming(["Nothing of the sort"])
    steps.step("Copy the catalogue")
    steps.went_wrong()
    [step] = steps.read(noted).steps
    assert (step.name, step.about, step.state) == ("Back up", "Copy the catalogue", "running")
    steps.step("Back up")
    assert steps.read(noted).steps[0].about is None
    assert steps.read(noted).coming == []


def test_without_a_page_that_follows_nothing_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(steps.STEPS_ENV, raising=False)
    before = signal.getsignal(signal.SIGINT)
    steps.step("Back up")
    steps.no_way_back()
    assert signal.getsignal(signal.SIGINT) is before
    assert not steps.followed(["docker", "compose"])
    assert steps.read(tmp_path / "none").steps == []


def test_half_a_line_and_nonsense_are_passed_over(noted: Path) -> None:
    steps.step("Stop")
    with noted.open("a") as file:
        file.write('nonsense\n{"at": "2026-01-01T00:00:00+00:00"}\n{"at": "2026-')
    assert _states(noted) == [("Stop", "running")]


COMPOSE = """\
 Container shop-trino-1  Stopping
 Container shop-trino-1  Stopped
 ✔ Container shop-minio-setup-1  Exited
 Container shop-postgres-1  Healthy
 Container shop-phlo-api-run-2a33ad203797  Created
 Container shop-phlo-api-run-2a33ad203797  Starting
 Container shop-dagster-daemon-1  Error
 Image trinodb/trino:484 Pulling
 0123456789ab Downloading [=====>     ]  10MB/40MB
 ba9876543210 Downloading  5.5MB/20MB
 0123456789ab Download complete
"""


def test_compose_says_how_each_service_is_and_what_is_downloaded(
    noted: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(steps, "_FETCHED_EVERY", 0)
    lines = steps.ComposeLines("shop")
    for line in COMPOSE.splitlines():
        lines.read(line)
    read = steps.read(noted)
    assert {service.name: service.state for service in read.services} == {
        "trino": "stopped",
        "minio-setup": "finished",
        "postgres": "ready",
        "dagster-daemon": "failed",
    }
    assert (read.fetched_bytes, read.fetching_bytes) == (45_500_000, 60_000_000)


def test_a_compose_that_says_no_sizes_still_says_what_is_there(
    noted: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(steps, "_FETCHED_EVERY", 0)
    lines = steps.ComposeLines("shop")
    # What Compose 5.8.1 printed.
    for line in (
        " f55179448640 Pulling fs layer 0B",
        " 4f4fb700ef54 Download complete 0B",
        " f55179448640 Downloading 1.049MB",
        " f55179448640 Downloading 12.42MB",
        " f55179448640 Download complete 0B",
    ):
        lines.read(line)
    read = steps.read(noted)
    assert (read.fetched_bytes, read.fetching_bytes) == (12_420_000, None)
    lines.read(" Container shop-db-1 Creating ")
    assert steps.read(noted).fetched_bytes is None


def test_a_followed_command_gives_what_subprocess_gives(noted: Path) -> None:
    says = (
        "import sys; print('out'); print(' Container a-b-1  Healthy', file=sys.stderr); sys.exit(3)"
    )
    done = steps.run_followed([sys.executable, "-c", says, "-p", "a"], capture_output=True)
    assert (done.returncode, done.stdout, done.stderr) == (
        3,
        "out\n",
        " Container a-b-1  Healthy\n",
    )
    assert [service.name for service in steps.read(noted).services] == ["b"]
    with pytest.raises(subprocess.TimeoutExpired):
        steps.run_followed([sys.executable, "-c", "import time; time.sleep(30)"], timeout=0.2)


# -- what a page sees ---------------------------------------------------------------


def _kept(
    root: Path, state: store.State, events: list[tuple[float, str, dict]], ago: float
) -> store.Job:
    """A job of ``ago`` seconds ago that noted these things, each some seconds after it began."""
    asked = store.ask(root, "backups.create", {}, "dana")
    store.discard(root, f"{asked.id}.json")
    begun = datetime.now(UTC) - timedelta(seconds=ago)
    asked.state, asked.asked_at, asked.started_at = state, begun, begun
    if state in store.OVER:
        asked.finished_at = begun + timedelta(seconds=events[-1][0])
    store.keep(root, asked)
    (root / store.RECORDS / f"{asked.id}.steps").write_text(
        "".join(
            json.dumps({"at": (begun + timedelta(seconds=at)).isoformat(), "do": what, **more})
            + "\n"
            for at, what, more in events
        )
    )
    return asked


def _step(at: float, name: str) -> tuple[float, str, dict]:
    return at, "step", {"name": name}


def test_the_last_one_that_worked_says_what_comes_and_how_long_it_takes(tmp_path: Path) -> None:
    _kept(tmp_path, "done", [_step(0, "Stop"), _step(10, "Copy"), (40, "part", {"about": "x"})], 90)
    job = _kept(tmp_path, "running", [_step(0, "Stop")], 5)
    going = how_far(tmp_path, job)
    assert [(step.name, step.state, step.usual_seconds) for step in going.steps] == [
        ("Stop", "running", 10),
        ("Copy", "coming", 30),
    ]
    assert going.usual_seconds == 40
    assert going.share == pytest.approx(5 / 40, abs=0.03)
    assert going.can_stop is (os.name != "nt")


def test_each_time_of_a_step_has_its_own_usual_time(tmp_path: Path) -> None:
    done = [_step(0, "Start"), _step(10, "Install"), _step(20, "Start"), _step(50, "Check")]
    _kept(tmp_path, "done", done, 90)
    going = how_far(tmp_path, _kept(tmp_path, "running", [_step(0, "Start")], 5))
    assert [(step.name, step.usual_seconds) for step in going.steps][:3] == [
        ("Start", 10),
        ("Install", 10),
        ("Start", 30),
    ]


def test_only_steps_that_are_all_known_are_counted(tmp_path: Path) -> None:
    first = how_far(tmp_path, _kept(tmp_path, "running", [_step(0, "Stop"), _step(1, "Copy")], 5))
    assert (first.all_known, first.share) == (False, None)
    plan = [(0, "coming", {"names": ["Stop", "Copy"]}), _step(0, "Stop"), _step(1, "Copy")]
    # Also at its last step, and then nothing of another time follows it.
    _kept(tmp_path, "done", [*plan, _step(2, "Start"), _step(3, "Wait")], 99)
    planned = how_far(tmp_path, _kept(tmp_path, "running", plan, 5))
    assert (planned.all_known, len(planned.steps)) == (True, 2)
    assert planned.share is not None


def test_what_a_step_was_doing_goes_once_it_is_done(tmp_path: Path) -> None:
    events = [_step(0, "Stop"), (1, "part", {"about": "Stopping trino"}), _step(2, "Copy")]
    going = how_far(tmp_path, _kept(tmp_path, "running", [*events[:2]], 5))
    assert going.steps[0].about == "Stopping trino"
    going = how_far(tmp_path, _kept(tmp_path, "running", events, 5))
    assert going.steps[0].about is None


def test_a_step_that_takes_longer_than_it_did_is_not_shown_as_done(tmp_path: Path) -> None:
    _kept(tmp_path, "done", [_step(0, "Stop"), _step(10, "Copy"), (40, "part", {"about": "x"})], 99)
    going = how_far(tmp_path, _kept(tmp_path, "running", [_step(0, "Stop")], 60))
    assert going.share == pytest.approx(9.5 / 40)


def test_after_a_failure_nobody_says_how_far_it_is(tmp_path: Path) -> None:
    events = [(0, "coming", {"names": ["Stop", "Start"]}), _step(0, "Stop"), (3, "failed", {})]
    going = how_far(tmp_path, _kept(tmp_path, "running", [*events, _step(3, "Go back")], 5))
    assert [(step.name, step.state) for step in going.steps] == [
        ("Stop", "failed"),
        ("Go back", "running"),
    ]
    assert going.share is None
    over = how_far(tmp_path, _kept(tmp_path, "failed", events, 5))
    assert [(step.name, step.state) for step in over.steps] == [
        ("Stop", "failed"),
        ("Start", "not_reached"),
    ]


# -- stopping -----------------------------------------------------------------------


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A project whose ``phlo`` works until someone stops it, and says so."""
    package = tmp_path / "fake" / "phlo"
    package.mkdir(parents=True)
    (package / "__init__.py").touch()
    (package / "__main__.py").write_text(
        "import json, os, signal, sys, time\n"
        "sys.path.remove(os.environ['PYTHONPATH'])\n"
        "def note(**fields):\n"
        "    fields['at'] = '2026-01-01T00:00:00+00:00'\n"
        "    open(os.environ['UNDER_PHLO_HOST_JOB_STEPS'], 'a').write(json.dumps(fields) + '\\n')\n"
        "note(do='step', name='Work')\n"
        "if 'late' in sys.argv: note(do='may_stop', yes=False)\n"
        "try:\n"
        "    time.sleep(1 if 'late' in sys.argv else 20)\n"
        "except KeyboardInterrupt:\n"
        "    note(do='part', about='Put right')\n"
        "    sys.exit(130)\n"
        "print(json.dumps({'data': None}))\n"
    )
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "fake"))
    monkeypatch.setattr(helper_module, "_LOOK_EVERY", 0.02)
    monkeypatch.setitem(
        kinds.KINDS,
        "work",
        kinds.HostJobKind(
            name="work",
            title="Work",
            details=kinds.Services,
            command=lambda details: kinds.Command(["work", *details.services]),
            stops=True,
        ),
    )
    return tmp_path


def _work(root: Path, meanwhile) -> None:
    helper = Helper(root)
    until = time.monotonic() + 15
    while time.monotonic() < until:
        helper._finish()
        helper._take()
        meanwhile()
        helper._stop_asked()
        if not helper._running and not list(store.requests(root)):
            return
        # reason: a real command works meanwhile, and says nothing when it is over.
        time.sleep(0.02)
    raise AssertionError("The helper did not finish.")


def _stop_once_it_works(root: Path, job: store.Job):
    def meanwhile() -> None:
        found = store.find(root, job.id)
        if found and found.state == "running" and store.progress(root, job.id).steps:
            store.ask_to_stop(root, job.id)

    return meanwhile


@pytest.mark.skipif(os.name == "nt", reason="nothing can be interrupted there")
def test_someone_stops_a_job_and_it_puts_right_what_it_began(root: Path) -> None:
    job = store.ask(root, "work", {"services": ["trino"]}, "dana")
    waiting = store.ask(root, "work", {"services": ["trino"]}, "dana")
    store.ask_to_stop(root, waiting.id)
    began = time.monotonic()
    _work(root, _stop_once_it_works(root, job))

    assert time.monotonic() - began < 10
    found = store.find(root, job.id)
    assert found and found.state == "stopped"
    [step] = how_far(root, found).steps
    assert (step.about, step.state) == ("Put right", "stopped")
    never = store.find(root, waiting.id)
    assert never and (never.state, never.started_at) == ("stopped", None)
    assert store.stops(root) == set()


def test_a_job_that_is_too_far_to_stop_goes_on(root: Path) -> None:
    job = store.ask(root, "work", {"services": ["late"]}, "dana")
    seen: list[bool] = []

    def meanwhile() -> None:
        if store.progress(root, job.id).may_stop is False and not seen:
            store.ask_to_stop(root, job.id)
            seen.append(True)

    _work(root, meanwhile)
    found = store.find(root, job.id)
    assert seen and found and found.state == "done"
    assert not store.asked_to_stop(root, job.id)


@pytest.mark.skipif(os.name == "nt", reason="nothing can be interrupted there")
def test_past_the_point_of_no_return_ctrl_c_does_nothing(noted: Path) -> None:
    script = (
        "import time\nfrom phlo.hostjobs import steps\n"
        "steps.step('Stop')\nsteps.no_way_back()\ntime.sleep(1.5)\nprint('done')\n"
    )
    process = subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, text=True)

    def interrupt() -> None:
        until = time.monotonic() + 10
        while steps.read(noted).may_stop and time.monotonic() < until:
            # reason: only the file of the other process says how far that is.
            time.sleep(0.02)
        process.send_signal(signal.SIGINT)

    thread = threading.Thread(target=interrupt)
    thread.start()
    out, _ = process.communicate(timeout=20)
    thread.join()
    assert (process.returncode, out) == (0, "done\n")
