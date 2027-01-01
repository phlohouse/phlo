"""The leak plugin fails the file that changes the process, and only that file."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_the_file_that_leaves_something_behind_is_named(tmp_path: Path) -> None:
    (tmp_path / "test_a_tidy.py").write_text(
        "import pytest, threading, time\n"
        "@pytest.fixture(scope='module', autouse=True)\n"
        "def value():\n"
        "    with pytest.MonkeyPatch.context() as patch:\n"
        "        patch.setenv('TIDY', '1')\n"
        "        yield\n"
        "def test_case(monkeypatch, tmp_path):\n"
        "    monkeypatch.chdir(tmp_path)\n"
        "    ending = threading.Thread(target=time.sleep, args=(0.2,), name='ending')\n"
        "    ending.start()\n"
        "    import anyio\n"
        "    anyio.run(anyio.to_thread.run_sync, int)\n"
    )
    (tmp_path / "test_b_leaky.py").write_text(
        "import logging, os, signal, subprocess, sys, threading\n"
        "def test_first():\n"
        "    os.environ['LEFT_SECRET'] = 'hunter2'\n"
        "    os.chdir('/')\n"
        "    signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "    logging.getLogger().addHandler(logging.NullHandler())\n"
        "    threading.Thread(target=threading.Event().wait, name='waiter', daemon=True).start()\n"
        "    global child\n"
        "    child = subprocess.Popen([sys.executable, '-c', 'input()'], stdin=subprocess.PIPE)\n"
        "def test_last():\n"
        "    pass\n"
    )
    (tmp_path / "test_c_broken_teardown.py").write_text(
        "import os, pytest\n"
        "@pytest.fixture\n"
        "def broken():\n"
        "    yield\n"
        "    os.environ['LEFT_BY_BROKEN'] = '1'\n"
        "    raise RuntimeError('teardown failed')\n"
        "def test_case(broken):\n"
        "    pass\n"
    )
    (tmp_path / "test_d_tidy.py").write_text("def test_case():\n    pass\n")
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "scripts.pytest_leaks", "-q", str(tmp_path)],
        cwd=tmp_path,
        env={
            **os.environ,
            "PYTHONPATH": str(ROOT),
            "PYTEST_ADDOPTS": "",
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert "5 passed, 2 errors" in result.stdout, result.stdout + result.stderr
    assert "test_b_leaky.py leaves the process changed" in result.stdout
    assert "teardown failed" in result.stdout
    assert "test_a_tidy.py leaves" not in result.stdout
    assert "test_d_tidy.py leaves" not in result.stdout
    for change in (
        "environment LEFT_SECRET: added",
        "working directory cwd: changed",
        "signal handler SIGTERM: changed",
        "root log handler",
        "thread waiter",
        "child process",
    ):
        assert change in result.stdout
    assert "hunter2" not in result.stdout


def test_telemetry_reset_for_tests_stops_observe_core_threads() -> None:
    """Calling phlo.telemetry.reset_for_tests() must not leave observe-core worker threads alive."""
    import threading

    import pytest

    # reason: observe-core SDK is optional in minimal core-only environments
    pytest.importorskip("observe_core")
    from phlo import telemetry

    telemetry.reset_for_tests()
    before = {t.ident for t in threading.enumerate() if t.name.startswith("observe-core")}
    telemetry.emit("test.leak_check", category="application", attributes={"ok": True})
    during = {t.ident for t in threading.enumerate() if t.name.startswith("observe-core")}
    assert during - before, "expected observe-core worker thread to start before reset"
    telemetry.reset_for_tests()
    after = {t.ident for t in threading.enumerate() if t.name.startswith("observe-core")}
    assert after <= before
