"""Stop a command forwarded into the stack when the command that started it goes away.

Some commands run inside a container of the project's stack (a WAP launch
binds the catalogue and engine routes it sees, so ``phlo run`` launches
from there). ``docker exec`` and ``compose exec`` do not pass signals on: a
person who presses Ctrl-C stops the command in their terminal, while the one
in the container carries on and would still launch the run.

The two ends are therefore linked by the forwarded command's standard input:
the outer command holds a pipe open and never writes to it
(:func:`run_linked`); the inner one watches that pipe and interrupts itself
when it closes (:func:`stop_with_launcher`), as it does when the outer command
is interrupted, killed or loses its terminal. The inner command then unwinds
like any interrupted command: a launch still waiting in line leaves the line
and launches nothing, and a command only waiting for a run to be published
stops waiting (the run itself carries on).
"""

from __future__ import annotations

import contextlib
import os
import shutil
import signal
import subprocess
import sys
import threading
from collections.abc import Callable, Generator, Sequence
from typing import Any

LAUNCHER_LINK_ENV = "PHLO_STOP_WITH_LAUNCHER"
# The size of the terminal that the outer command writes to, as "100x40".
TERMINAL_ENV = "PHLO_LAUNCHER_TERMINAL"
# How long an interrupted outer command gives the inner one to unwind.
_UNWIND_SECONDS = 15.0


def was_forwarded(environ: dict[str, str] | None = None) -> bool:
    """Whether another phlo command started this one and waits for it."""
    return (environ if environ is not None else os.environ).get(LAUNCHER_LINK_ENV) == "1"


def terminal_to_pass_on() -> dict[str, str]:
    """What tells a forwarded command that a person's terminal is at the end of its pipes.

    Its output then looks as it would here. Nothing when the output goes elsewhere.
    """
    if not sys.stdout.isatty() or not sys.stderr.isatty():
        return {}
    size = shutil.get_terminal_size()
    also = {
        name: value
        for name, value in os.environ.items()
        if name in {"TERM", "NO_COLOR", "CI"} and value
    }
    return {TERMINAL_ENV: f"{size.columns}x{size.lines}", **also}


def terminal_exec_args() -> list[str]:
    """:func:`terminal_to_pass_on` as options of ``compose exec``."""
    return [
        word for name, value in terminal_to_pass_on().items() for word in ("-e", f"{name}={value}")
    ]


def launchers_terminal(environ: dict[str, str] | None = None) -> str | None:
    """The size of the terminal at the launcher's end, or None when there is none."""
    return (environ if environ is not None else os.environ).get(TERMINAL_ENV)


def take_the_launchers_terminal() -> bool:
    """Write as if to the launcher's terminal. Returns whether there is one."""
    size = launchers_terminal()
    if not size:
        return False
    os.environ["COLUMNS"], _, os.environ["LINES"] = size.partition("x")
    # The two pipes reach the terminal in any order, and steps are taken away by counting lines.
    sys.stderr = sys.stdout
    return True


def stop_with_launcher(
    *,
    environ: dict[str, str] | None = None,
    stream: int = 0,
    interrupt: Callable[[], None] | None = None,
) -> threading.Thread | None:
    """Interrupt this process when its standard input closes, if it was started linked.

    Does nothing unless the launcher set ``PHLO_STOP_WITH_LAUNCHER=1``, so a
    command run by hand, by a schedule or with its input at ``/dev/null`` is
    never stopped by this.
    """
    if not was_forwarded(environ):
        return None

    def interrupt_self() -> None:
        os.kill(os.getpid(), signal.SIGINT)

    def watch() -> None:
        with contextlib.suppress(OSError):
            while os.read(stream, 4096):
                pass
        (interrupt or interrupt_self)()

    watcher = threading.Thread(target=watch, name="phlo-launcher-link", daemon=True)
    watcher.start()
    return watcher


@contextlib.contextmanager
def linked_process(command: Sequence[str], **popen_kwargs: Any) -> Generator[subprocess.Popen[Any]]:
    """Start a forwarded command whose inner end stops when this process does.

    ``command`` must attach standard input to the inner command (``exec -i``,
    or ``compose exec`` without ``-i=false``) and set
    ``PHLO_STOP_WITH_LAUNCHER=1`` for it. Read its output inside the block;
    an interrupt or error there closes the link, gives the inner command
    ``_UNWIND_SECONDS`` to unwind, then kills it and passes the interrupt on.
    """
    # A session of its own: the terminal sends Ctrl-C to every process of the command, and
    # would end the outer half at once, before it has shown how the inner one ended.
    process = subprocess.Popen(
        list(command), stdin=subprocess.PIPE, start_new_session=True, **popen_kwargs
    )
    try:
        yield process
        process.wait()
    except BaseException:
        # Closing the pipe is what tells the inner command to stop.
        _close(process.stdin)
        try:
            process.wait(timeout=_UNWIND_SECONDS)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        raise
    finally:
        _close(process.stdin)
        _close(process.stdout)
        _close(process.stderr)


def unlink(process: subprocess.Popen[Any]) -> None:
    """Have a linked command stop by itself; whoever started it still waits for it."""
    _close(process.stdin)


def run_linked(command: Sequence[str], **popen_kwargs: Any) -> subprocess.CompletedProcess[Any]:
    """Run a forwarded command to the end, linked as in :func:`linked_process`.

    Returns like ``subprocess.run`` (pipe at most one of the output streams).
    """
    with linked_process(command, **popen_kwargs) as process:
        # Not communicate(): it closes standard input, which is the link.
        stdout = process.stdout.read() if process.stdout is not None else None
        stderr = process.stderr.read() if process.stderr is not None else None
        process.wait()
    return subprocess.CompletedProcess(process.args, process.returncode, stdout, stderr)


def _close(stream: Any) -> None:
    if stream is not None and not stream.closed:
        with contextlib.suppress(OSError):
            stream.close()
