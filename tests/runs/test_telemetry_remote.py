"""Remote drains are delivered on their own thread, so the run journal never waits."""

from __future__ import annotations

import socket
import subprocess
import sys
import textwrap
import threading
import time
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from phlo import telemetry, telemetry_remote
from phlo.telemetry_remote import DetachedDrain, detach_remote_drains

if TYPE_CHECKING:
    from pathlib import Path

CRITICAL = "critical"


class _Delivery:
    """Stands in for observe-core's DrainDelivery around one remote drain."""

    def __init__(self, drain: Any) -> None:
        self.drain = drain
        self.spooled: list[Any] = []
        self.replays = 0

    def deliver(self, batch: list[Any]) -> None:
        try:
            self.drain.emit_batch(batch)
        except Exception:  # noqa: BLE001  # reason: mirrors the runtime's drain isolation
            self.spooled.extend(event for event in batch if event.delivery == CRITICAL)

    def maybe_replay(self) -> None:
        self.replays += 1

    def spool_event(self, event: Any, drain: Any) -> bool:
        assert drain is self.drain
        self.spooled.append(event)
        return True


class _Remote:
    name = "http"
    is_remote = True

    def __init__(self, *, gate: threading.Event | None = None, fail: bool = False) -> None:
        self.gate = gate
        self.fail = fail
        self.received: list[Any] = []
        self.closed = False

    def emit_batch(self, events: Any) -> None:
        if self.gate is not None:
            self.gate.wait(10)
        if self.fail:
            raise RuntimeError("observer unreachable")
        self.received.extend(events)

    def emit_raw(self, payloads: Any) -> None:
        self.received.extend(payloads)

    def flush(self) -> None:
        return

    def close(self) -> None:
        self.closed = True


def _event(name: str, delivery: str = "telemetry") -> Any:
    return SimpleNamespace(event=name, delivery=delivery)


def _wait_for(check: Any, seconds: float = 5.0) -> None:
    deadline = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.01)


def test_a_slow_remote_drain_takes_a_batch_without_waiting() -> None:
    gate = threading.Event()
    remote = _Remote(gate=gate)
    drain = DetachedDrain(remote, _Delivery(remote), critical=CRITICAL)

    started = time.monotonic()
    drain.emit_batch([_event("a"), _event("b")])
    assert time.monotonic() - started < 0.5
    assert remote.received == []

    gate.set()
    _wait_for(lambda: len(remote.received) == 2)
    drain.close()
    assert remote.closed


def test_critical_events_the_remote_drain_refuses_are_spooled() -> None:
    remote = _Remote(fail=True)
    delivery = _Delivery(remote)
    drain = DetachedDrain(remote, delivery, critical=CRITICAL)

    drain.emit_batch([_event("run", CRITICAL), _event("log")])

    _wait_for(lambda: len(delivery.spooled) == 1)
    assert delivery.spooled[0].event == "run"
    drain.close()


def test_close_waits_briefly_then_spools_held_critical_events(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(telemetry_remote, "CLOSE_WAIT_SECONDS", 0.2)
    gate = threading.Event()
    remote = _Remote(gate=gate)
    delivery = _Delivery(remote)
    drain = DetachedDrain(remote, delivery, critical=CRITICAL)
    drain.emit_batch([_event("first")])
    _wait_for(lambda: drain._busy)
    drain.emit_batch([_event("run", CRITICAL), _event("log")])

    started = time.monotonic()
    drain.close()

    assert time.monotonic() - started < 2
    assert [event.event for event in delivery.spooled] == ["run"]
    gate.set()
    drain._thread.join(timeout=5)
    # What went to the spool is not delivered as well.
    assert [event.event for event in remote.received] == ["first"]


def test_an_unreachable_observer_cannot_grow_the_process_without_bound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(telemetry_remote, "MAX_PENDING_EVENTS", 3)
    gate = threading.Event()
    remote = _Remote(gate=gate)
    delivery = _Delivery(remote)
    drain = DetachedDrain(remote, delivery, critical=CRITICAL)
    drain.emit_batch([_event("first")])
    _wait_for(lambda: drain._busy)

    drain.emit_batch([_event("run", CRITICAL), *(_event(f"log{i}") for i in range(4))])

    assert len(drain._pending) == 3
    assert [event.event for event in delivery.spooled] == ["run"]
    gate.set()
    drain.close()


def test_only_remote_drains_are_moved_off_the_delivery_thread() -> None:
    pytest.importorskip("observe_core")  # reason: the delivery rules are observe-core's
    local = SimpleNamespace(name="journal", is_remote=False)
    remote = _Remote()
    runtime = SimpleNamespace(
        drains=[remote, local],
        stats=SimpleNamespace(incr=lambda *args, **kwargs: None),
        spool=None,
        settings=SimpleNamespace(spool_replay_interval_s=30.0),
    )

    assert detach_remote_drains(runtime) == 1
    assert isinstance(runtime.drains[0], DetachedDrain)
    assert runtime.drains[0].drain is remote
    assert runtime.drains[1] is local
    # Already moved: a second configure leaves it alone.
    assert detach_remote_drains(runtime) == 0
    runtime.drains[0].close()


def test_a_runtime_of_another_shape_is_left_alone() -> None:
    assert detach_remote_drains(SimpleNamespace()) == 0


_STEP_RUN = textwrap.dedent(
    """
    import os, sys, time
    from phlo import telemetry

    with telemetry.bind_context(run_id="run-remote-1"):
        with telemetry.observe("pipeline.step", category="pipeline"):
            telemetry.emit("test.step_event", category="application")
    started = time.monotonic()
    telemetry.flush(20.0)
    print(round(time.monotonic() - started, 2))
    """
)


@pytest.fixture
def _silent_observer() -> Any:
    """An observer that accepts connections and never answers."""
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(16)
    accepted: list[socket.socket] = []
    stop = threading.Event()

    def accept() -> None:
        server.settimeout(0.2)
        while not stop.is_set():
            try:
                accepted.append(server.accept()[0])
            except OSError:
                continue

    thread = threading.Thread(target=accept, daemon=True)
    thread.start()
    yield server.getsockname()[1]
    stop.set()
    thread.join(2)
    for connection in accepted:
        connection.close()
    server.close()


def test_a_silent_observer_does_not_hold_back_the_run_journal(
    tmp_path: Path, _silent_observer: int
) -> None:
    pytest.importorskip("observe_core")  # reason: delivery belongs to the observe runtime
    telemetry.reset_for_tests()
    (tmp_path / "phlo.yaml").write_text("name: t\n")
    (tmp_path / ".phlo").mkdir()
    env = {
        "PATH": "/usr/bin:/bin",
        "PHLO_PROJECT_PATH": str(tmp_path),
        "PHLO_RUN_JOURNAL": "true",
        "PHLO_RUN_SESSION": "remotetest",
        "OBSERVE_HTTP_ENDPOINT": f"http://127.0.0.1:{_silent_observer}/v1/events",
        "NO_PROXY": "*",
    }

    done = subprocess.run(
        [sys.executable, "-c", _STEP_RUN],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert done.returncode == 0, done.stderr
    # A flush that waits for the observer takes all of its 20 s. On its own the journal
    # takes a fraction of one, and a busy machine may make that a second or two.
    assert float(done.stdout.strip().splitlines()[-1]) < 10
    text = "".join(
        path.read_text() for path in (tmp_path / ".phlo" / "runs" / "journal").rglob("*.jsonl")
    )
    assert '"pipeline.step"' in text
    assert "test.step_event" in text
