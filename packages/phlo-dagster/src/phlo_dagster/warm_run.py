"""Run ``phlo_dagster.tagged_materialize`` in the warm worker, or fresh when it is not ready.

``phlo materialize`` executes this module in the Dagster container with the
arguments ``tagged_materialize`` takes. It hands them, with its environment,
working directory and standard streams, to the warm worker
(``phlo_dagster.warm_worker``) and exits with the run's exit code. When no
worker is serving, or the worker answers that the code or settings changed, it
runs ``tagged_materialize`` in a fresh process exactly as before, then starts
a worker for the next command.

It imports nothing heavy: it is the process every materialization starts.
With ``PHLO_WARM_WORKER=false`` ``phlo materialize`` runs
``tagged_materialize`` directly instead of this module.

Usage: ``python -m phlo_dagster.warm_run <tagged_materialize arguments>``
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from phlo_dagster import warm_worker

FRESH_COMMAND = ("-m", "phlo_dagster.tagged_materialize")


def _forward_signals(pid: int) -> None:
    def forward(signum: int, _frame: Any) -> None:
        with contextlib.suppress(OSError):
            os.kill(pid, signum)

    for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, forward)


def run_warm(argv: Sequence[str]) -> int | None:
    """Run in the warm worker; None when it cannot (not serving, or stale)."""
    if not warm_worker.private_state_directory():
        return None
    path = warm_worker.STATE_DIRECTORY / warm_worker.SOCKET_NAME
    connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        connection.connect(str(path))
    except OSError:
        connection.close()
        return None
    with connection:
        request = {"argv": list(argv), "env": dict(os.environ), "cwd": str(Path.cwd())}
        body = json.dumps(request).encode()
        try:
            socket.send_fds(connection, [warm_worker.HEADER.pack(len(body))], [0, 1, 2])
            connection.sendall(body)
            reply = warm_worker.receive_message(connection)
        except (OSError, ConnectionError, ValueError):
            return None
        if reply.get("status") != "started":
            return None
        _forward_signals(int(reply["pid"]))
        try:
            done = warm_worker.receive_message(connection)
        except (OSError, ConnectionError, ValueError):
            # The worker died with the run still going: say so, do not run it twice.
            print("phlo: the warm worker stopped during the run", file=sys.stderr)
            return 1
        return int(done.get("code", 1))


def _recently_refused() -> bool:
    refused = warm_worker.STATE_DIRECTORY / warm_worker.REFUSED_NAME
    try:
        age = time.time() - refused.stat().st_mtime
    except OSError:
        return False
    return age < warm_worker.REFUSED_BACKOFF_SECONDS


def start_worker() -> None:
    """Start a warm worker in the background, unless one is loading or serving."""
    if _recently_refused():
        return
    directory = warm_worker.STATE_DIRECTORY
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not warm_worker.private_state_directory():
            return
        log = (directory / warm_worker.LOG_NAME).open("ab")  # noqa: SIM115  # reason: handed to the child
    except OSError:
        return
    with log:
        subprocess.Popen(  # noqa: S603  # reason: our own interpreter and module
            [sys.executable, "-m", "phlo_dagster.warm_worker"],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
        )


def run_fresh(argv: Sequence[str]) -> int:
    """Run ``tagged_materialize`` in a new process, as without a warm worker."""
    process = subprocess.Popen([sys.executable, *FRESH_COMMAND, *argv])  # noqa: S603  # reason: our own interpreter and module
    _forward_signals(process.pid)
    code = process.wait()
    return 128 - code if code < 0 else code


def main(argv: Sequence[str] | None = None) -> int:
    """Run the materialization warm when possible, fresh otherwise."""
    arguments = list(sys.argv[1:] if argv is None else argv)
    code = run_warm(arguments)
    if code is not None:
        return code
    code = run_fresh(arguments)
    # After the run, so loading the worker does not slow this one down.
    start_worker()
    return code


if __name__ == "__main__":
    sys.exit(main())
