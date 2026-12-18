"""Ctrl-C on a command forwarded into the stack stops the command in the container too."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import textwrap
import threading
import time

import pytest

from phlo.cli.launcher_link import LAUNCHER_LINK_ENV, run_linked, stop_with_launcher

# The forwarded end: waits like a launch in line until interrupted.
_INNER = textwrap.dedent(
    """
    import sys, time
    from phlo.cli.launcher_link import stop_with_launcher
    stop_with_launcher()
    print("waiting", flush=True)
    try:
        time.sleep(60)
    except KeyboardInterrupt:
        print("left the line", flush=True)
        sys.exit(130)
    """
)


def test_the_inner_command_stops_when_its_launcher_closes_the_link():
    read, write = os.pipe()
    interrupted = threading.Event()
    watcher = stop_with_launcher(
        environ={LAUNCHER_LINK_ENV: "1"}, stream=read, interrupt=interrupted.set
    )
    assert watcher is not None
    assert not interrupted.wait(0.1)
    os.close(write)
    assert interrupted.wait(5)
    os.close(read)


def test_an_unlinked_command_is_never_stopped_by_its_input():
    """Run by hand, by a schedule or with input at /dev/null: nothing watches it."""
    assert stop_with_launcher(environ={}, stream=0) is None


_LAUNCHER = textwrap.dedent(
    """
    import sys
    from phlo.cli.launcher_link import run_linked
    try:
        run_linked([sys.executable, "-c", sys.argv[1]])
    except KeyboardInterrupt:
        print("launcher interrupted", flush=True)
        sys.exit(130)
    """
)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
def test_ctrl_c_on_the_launcher_stops_the_linked_command():
    """Ctrl-C reaches only the launcher (exec forwards no signal); the link stops the rest."""
    env = {**os.environ, LAUNCHER_LINK_ENV: "1"}
    launcher = subprocess.Popen(
        [sys.executable, "-c", _LAUNCHER, _INNER],
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert launcher.stdout is not None
    assert launcher.stdout.readline().strip() == "waiting"
    started = time.monotonic()
    launcher.send_signal(signal.SIGINT)
    output = launcher.communicate(timeout=30)[0]
    assert "left the line" in output
    assert "launcher interrupted" in output
    assert launcher.returncode == 130
    assert time.monotonic() - started < 15


def test_a_linked_command_that_finishes_returns_like_subprocess_run():
    result = run_linked([sys.executable, "-c", "print('done')"], stdout=subprocess.PIPE, text=True)
    assert result.returncode == 0
    assert result.stdout.strip() == "done"
