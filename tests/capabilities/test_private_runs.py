"""The child process of a run on a private copy, and which assets may be in one."""

from __future__ import annotations

import contextlib
import json
import signal
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import psutil
import pytest

from phlo.capabilities import AssetSpec
from phlo.exceptions import PhloConfigError, PhloInfrastructureError
from phlo.orchestrators import private_runs
from phlo.orchestrators.execution import verify_private_run

if TYPE_CHECKING:
    from phlo.capabilities.interfaces import PrivateRunResult

REF = "try-orders-1-20261222120000"


def _run(*, ref: str, partition: str | None = None) -> PrivateRunResult:
    return private_runs.run_in_child(
        "shop.child", ["orders"], ref=ref, partition=partition, orchestrator="Shop"
    )


def test_the_child_process_is_told_what_kind_of_run_it_is(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def child(command: list[str], env: dict[str, str]) -> str:
        request, result = map(Path, command[-2:])
        seen.update(json.loads(request.read_text()), env=env)
        asset = {
            "key": "orders",
            "status": "failed",
            "duration_seconds": None,
            "error": "no",
            "failed_checks": ["unique"],
        }
        payload = {
            "run_id": "r1",
            "partition": "2026-12-21",
            "assets": [asset],
            "error": None,
            "next_scheduled": "2026-12-23T02:00:00+00:00",
        }
        result.write_text(json.dumps(payload))
        return ""

    monkeypatch.setattr(private_runs, "_said_by", child)
    result = _run(ref=REF, partition="2026-12-21")

    assert (seen["assets"], seen["ref"], seen["partition"]) == (["orders"], REF, "2026-12-21")
    assert seen["env"]["PHLO_PRIVATE_RUN"] == "true"
    assert seen["env"]["PHLO_AUTO_REFRESH_CONTRACTS"] == "0"
    assert result.assets[0].failed_checks == ("unique",)
    assert result.next_scheduled == datetime(2026, 12, 23, 2, tzinfo=UTC)


def test_a_child_that_dies_says_why(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(private_runs, "_said_by", lambda *_: "ImportError: no shop\n")
    with pytest.raises(PhloInfrastructureError, match="ImportError: no shop"):
        _run(ref=REF)


_CHILD = """
import pathlib, signal, subprocess, sys, time
# Non-interactive shells can pass SIG_IGN to Python instead of its Ctrl-C handler.
signal.signal(signal.SIGINT, signal.default_int_handler)
place = pathlib.Path(sys.argv[1])
engine = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
place.joinpath("engine").write_text(str(engine.pid))
try:
    place.joinpath("started").touch()
    time.sleep(60)
except KeyboardInterrupt:
    place.joinpath("cancelled").touch()
"""


def test_stopping_phlo_stops_the_child_and_lets_it_say_so(tmp_path: Path) -> None:
    parent = (
        "import os, sys\n"
        "from phlo.orchestrators.private_runs import _said_by\n"
        "from phlo.tries.session import _stop_signals_raise\n"
        "with _stop_signals_raise():\n"
        "    _said_by([sys.executable, '-c', sys.argv[1], sys.argv[2]], os.environ)\n"
    )
    process = subprocess.Popen([sys.executable, "-c", parent, _CHILD, str(tmp_path)])
    try:
        deadline = time.monotonic() + 60
        while not (tmp_path / "started").exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert (tmp_path / "started").exists(), "The child did not become ready"
        process.terminate()
        assert process.wait(timeout=30) == 128 + signal.SIGTERM
    finally:
        if process.poll() is None:
            for child in psutil.Process(process.pid).children(recursive=True):
                with contextlib.suppress(psutil.NoSuchProcess):
                    child.kill()
        process.kill()
        process.wait()
    assert (tmp_path / "cancelled").exists()
    # What the child started, and left behind, is gone too.
    engine = int((tmp_path / "engine").read_text())
    deadline = time.monotonic() + 10
    while _runs(engine) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not _runs(engine)


def _runs(pid: int) -> bool:
    try:
        return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False


def test_only_a_try_ref_is_accepted() -> None:
    with pytest.raises(ValueError, match="not a private copy"):
        _run(ref="main")


def test_the_child_answers_its_request(tmp_path: Path) -> None:
    request, result = tmp_path / "request.json", tmp_path / "result.json"
    request.write_text(json.dumps({"assets": ["orders"]}))
    private_runs.answer_request(lambda asked: {"ran": asked["assets"]}, [str(request), str(result)])
    assert json.loads(result.read_text()) == {"ran": ["orders"]}


def test_only_phlo_makes_a_run_private_and_only_for_assets_that_keep_to_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    export = AssetSpec(key="export", group=None, description=None)
    model = AssetSpec(
        key="model", group=None, description=None, tags={"phlo/private_run": "supported"}
    )
    assert not verify_private_run(export, "main")
    with pytest.raises(PhloConfigError, match="only through `phlo try run`"):
        verify_private_run(model, REF)
    monkeypatch.setenv("PHLO_PRIVATE_RUN", "true")
    assert verify_private_run(model, REF)
    with pytest.raises(PhloConfigError, match="export cannot run on a private copy"):
        verify_private_run(export, REF)


def test_a_second_signal_does_not_leave_the_child_running(monkeypatch: pytest.MonkeyPatch) -> None:
    killed: list[int] = []

    class _Child:
        pid = 7

        def communicate(self) -> None:
            raise SystemExit(143)

        def send_signal(self, _number: int) -> None: ...

        def wait(self, timeout: float | None = None) -> None:
            raise KeyboardInterrupt

    monkeypatch.setattr(private_runs.subprocess, "Popen", lambda *_, **__: _Child())
    monkeypatch.setattr(private_runs, "_kill_all", lambda child: killed.append(child.pid))
    with pytest.raises(KeyboardInterrupt):
        private_runs._said_by(["anything"], {})
    assert killed == [7]
