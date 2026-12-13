"""Run telemetry across forks: worker processes, and parents that fork them."""

from __future__ import annotations

import subprocess
import sys
import textwrap
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from phlo import telemetry


@pytest.fixture(autouse=True)
def _fresh_telemetry() -> Any:
    telemetry.reset_for_tests()
    yield
    telemetry.reset_for_tests()


_WORKER_RUN = textwrap.dedent(
    """
    import multiprocessing, sys, time

    def step():
        from phlo import telemetry
        from phlo.runs import journal

        written = journal.RunJournalDrain.emit_batch

        def slow(self, events):
            # A delivery thread that lags behind, as on a busy machine.
            time.sleep(0.2)
            written(self, events)

        journal.RunJournalDrain.emit_batch = slow
        for index in range(40):
            telemetry.emit("test.step_event", category="application", attributes={"i": index})
            if index % 10 == 9:
                time.sleep(0.05)

    worker = multiprocessing.get_context("fork").Process(target=step)
    worker.start()
    worker.join()
    sys.exit(worker.exitcode)
    """
)


def test_a_multiprocessing_worker_delivers_every_event_before_it_exits(tmp_path: Path) -> None:
    pytest.importorskip("observe_core")  # reason: delivery belongs to the observe runtime
    (tmp_path / "phlo.yaml").write_text("name: t\n")
    (tmp_path / ".phlo").mkdir()
    env = {
        "PATH": "/usr/bin:/bin",
        "PHLO_PROJECT_PATH": str(tmp_path),
        "PHLO_RUN_JOURNAL": "true",
        "PHLO_RUN_SESSION": "forktest",
    }

    done = subprocess.run(
        [sys.executable, "-c", _WORKER_RUN],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert done.returncode == 0, done.stderr
    lines = [
        line
        for path in (tmp_path / ".phlo" / "runs" / "journal").rglob("forktest-*.jsonl")
        for line in path.read_text().splitlines()
        if "test.step_event" in line
    ]
    # multiprocessing workers end with os._exit, which skips atexit flushing.
    assert len(lines) == 40


def test_only_a_multiprocessing_worker_flushes_from_a_finalizer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import multiprocessing
    from multiprocessing import util

    registered: list[Any] = []
    monkeypatch.setattr(util, "Finalize", lambda *args, **kwargs: registered.append(kwargs))

    monkeypatch.setattr(multiprocessing, "parent_process", lambda: None)
    telemetry._flush_when_worker_exits()
    assert registered == []

    monkeypatch.setattr(multiprocessing, "parent_process", lambda: object())
    telemetry._flush_when_worker_exits()
    # A priority, so multiprocessing runs it as the worker exits.
    assert registered == [{"exitpriority": 100}]


def test_releasing_for_a_fork_stops_the_runtime_and_forgets_the_setup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stopped: list[float] = []
    runtime = SimpleNamespace(shutdown=stopped.append)
    monkeypatch.setattr(telemetry, "_import_optional", lambda name, attr=None: runtime)
    monkeypatch.setattr(telemetry, "_configured", True)
    monkeypatch.setattr(telemetry, "_journal_drain", object())

    telemetry.release_for_fork()

    assert stopped == [2.0]
    assert telemetry._configured is False
    assert telemetry._journal_drain is None


def test_journal_records_set_telemetry_up_when_nothing_was_logged_yet(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    written: list[list[bytes]] = []
    drain = SimpleNamespace(emit_raw=written.append)

    def configure() -> bool:
        monkeypatch.setattr(telemetry, "_configured", True)
        monkeypatch.setattr(telemetry, "_journal_drain", drain)
        return True

    monkeypatch.setattr(telemetry, "_ensure_configured", configure)

    telemetry.write_to_journal([{"event": "pipeline.run"}])

    assert written == [[b'{"event":"pipeline.run"}']]


def test_a_process_without_a_journal_is_not_set_up_again_for_each_record(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(telemetry, "_configured", True)
    monkeypatch.setattr(telemetry, "_ensure_configured", pytest.fail)

    telemetry.write_to_journal([{"event": "pipeline.run"}])
