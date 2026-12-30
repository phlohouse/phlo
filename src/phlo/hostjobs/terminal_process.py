"""The process of one terminal: a shell, what someone types, and what it says.

It is a process of its own so that it outlives the helper, which starts again
after an upgrade. It ends with its shell, when someone closes it, when nobody
has looked at it for a while, and when phlo.yaml no longer allows it.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import pty
import select
import signal
import stat
import struct
import sys
import termios
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

from phlo.hostjobs import store, terminals
from phlo.hostjobs.shared_folder import held_folder
from phlo.hostjobs.terminal_shell import how_to_start
from phlo.logging import get_logger

if TYPE_CHECKING:
    from collections.abc import Iterator

logger = get_logger(__name__)

_QUICK = 0.015
_CALM = 0.1
_CALM_AFTER = 5.0
_CHECK_EVERY = 3.0
# A shell that lives shorter than this did not start as it should.
_TOO_SHORT = 1.0
# How long a page has to read the end before it is deleted.
_LAST_WORDS_FOR = 20.0
_READ_BYTES = 64 * 1024
# More than anyone reads. A command that says too much would fill the disk otherwise.
_BYTES_A_SECOND = 16 * 1024 * 1024


class _Typed:
    """The lines the API adds to a file that a container can write to."""

    def __init__(self, root: Path, terminal_id: str) -> None:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with held_folder(root, terminals.ASKED) as (base, folder):
            self._handle = os.open(base / f"{terminal_id}.typed", flags, dir_fd=folder)
        if not stat.S_ISREG(os.fstat(self._handle).st_mode):
            raise OSError("not a file")
        self._rest = b""

    def lines(self) -> Iterator[dict[str, Any]]:
        self._rest += os.read(self._handle, _READ_BYTES)
        *whole, self._rest = self._rest.split(b"\n")
        if len(self._rest) > 8 * terminals.MOST_TYPED:
            self._rest = b""
        for line in whole:
            with contextlib.suppress(ValueError):
                found = json.loads(line)
                if isinstance(found, dict):
                    yield found


class _Said:
    """What the shell says, in parts of one size, without the oldest."""

    def __init__(self, root: Path, terminal_id: str) -> None:
        self._root, self._id = root, terminal_id
        self._number, self._free = -1, 0
        self._file = -1

    def add(self, content: bytes) -> None:
        while content:
            if not self._free:
                self._next()
            written = os.write(self._file, content[: self._free])
            self._free -= written
            content = content[written:]

    def _next(self) -> None:
        self.close()
        self._number, self._free = self._number + 1, terminals.PART_BYTES
        path = terminals.part(self._root, self._id, self._number)
        self._file = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        oldest = self._number - terminals.KEPT_PARTS
        if oldest >= 0:
            terminals.part(self._root, self._id, oldest).unlink(missing_ok=True)

    def close(self) -> None:
        if self._file >= 0:
            os.close(self._file)
            self._file = -1


def _environment(terminal: terminals.Terminal) -> dict[str, str]:
    from phlo.hostjobs.helper import JOB_ENV
    from phlo.hostjobs.steps import STEPS_ENV

    # What someone types here is not a job of the helper.
    left_out = {JOB_ENV, STEPS_ENV, "NO_COLOR"}
    kept = {name: value for name, value in os.environ.items() if name not in left_out}
    here = str(Path(sys.executable).parent)
    path = kept.get("PATH", os.defpath)
    return {
        **kept,
        "TERM": "xterm-256color",
        "COLORTERM": "truecolor",
        "PHLO_TERMINAL": terminal.id,
        # The same phlo that runs the lakehouse, also where it is not on the path.
        "PATH": path if here in path.split(os.pathsep) else os.pathsep.join([path, here]),
    }


def _resize(screen: int, size: terminals.Size) -> None:
    with contextlib.suppress(OSError):
        fcntl.ioctl(screen, termios.TIOCSWINSZ, struct.pack("HHHH", size.rows, size.columns, 0, 0))


class _Session:
    def __init__(self, root: Path, opening: terminals.Opening) -> None:
        now = datetime.now(UTC)
        self.root = root
        self.record = terminals.Terminal(
            id=opening.id, asked_by=opening.asked_by, opened_at=now, seen_at=now
        )
        self._typed = _Typed(root, opening.id)
        self._said = _Said(root, opening.id)
        self._waiting = b""
        self._someone = time.monotonic()
        self._closing: str | None = None
        self._shell, self._screen = pty.fork()
        if self._shell == 0:
            self._become_shell()
        _resize(self._screen, opening.size)
        os.set_blocking(self._screen, False)

    def _become_shell(self) -> None:
        """In the new process: turn into the shell. Never returns."""
        try:
            os.chdir(self.root)
            folder = terminals.startup_folder(self.root, self.record.id)
            start = how_to_start(self.root, folder, _environment(self.record))
            os.execve(start.program, start.arguments, start.environment)
        finally:
            os._exit(127)

    def run(self) -> None:
        busy_at = checked_at = 0.0
        terminals.keep(self.root, self.record)
        while self._closing is None:
            now = time.monotonic()
            pause = _QUICK if now - busy_at < _CALM_AFTER else _CALM
            if self._listen(pause) or self._read_typed():
                busy_at = now
            self._type()
            if now - checked_at > _CHECK_EVERY:
                checked_at = now
                self._check(now)
        self._end()

    def _listen(self, pause: float) -> bool:
        """Pass on what the shell says, waiting up to ``pause`` for it."""
        if not select.select([self._screen], [], [], pause)[0]:
            return False
        try:
            content = os.read(self._screen, _READ_BYTES)
        except BlockingIOError:
            return False
        except OSError:
            content = b""  # Linux says it like this when the shell is gone.
        if not content:
            lived = (datetime.now(UTC) - self.record.opened_at).total_seconds()
            self._closing = "" if lived > _TOO_SHORT else "The shell ended as soon as it started."
            return False
        self._said.add(content)
        time.sleep(len(content) / _BYTES_A_SECOND)
        return True

    def _read_typed(self) -> bool:
        any_typed = False
        for line in self._typed.lines():
            self._someone = time.monotonic()
            if isinstance(text := line.get("typed"), str):
                self._waiting += text.encode()
                any_typed = True
            if "size" in line:
                with contextlib.suppress(ValidationError):
                    _resize(self._screen, terminals.Size.model_validate(line["size"]))
                    any_typed = True
            if line.get("close"):
                self._closing = ""
        return any_typed

    def _type(self) -> None:
        if self._waiting:
            with contextlib.suppress(OSError):
                self._waiting = self._waiting[os.write(self._screen, self._waiting[:1024]) :]

    def _check(self, now: float) -> None:
        self.record.seen_at = datetime.now(UTC)
        terminals.keep(self.root, self.record)
        if not terminals.are_on(self.root):
            self._closing = "Terminals were turned off."
        elif now - self._someone > terminals.ALONE_FOR.total_seconds():
            self._closing = "Nobody looked at this terminal for half an hour."

    def _end(self) -> None:
        """Hang up on the shell, as a terminal window does when it closes."""
        for word in (signal.SIGHUP, signal.SIGKILL):
            for group in (self._in_front(), self._shell):
                with contextlib.suppress(OSError):
                    os.killpg(group, word)
            if self._is_gone(within=2.0):
                break
        os.close(self._screen)
        self._said.close()
        self.record.ended_at = datetime.now(UTC)
        self.record.said = self._closing or None
        terminals.keep(self.root, self.record)

    def _in_front(self) -> int:
        """The group of what runs now. Without any it reads as 0, which would be this process."""
        with contextlib.suppress(OSError):
            return os.tcgetpgrp(self._screen) or self._shell
        return self._shell

    def _is_gone(self, within: float) -> bool:
        until = time.monotonic() + within
        while time.monotonic() < until:
            with contextlib.suppress(ChildProcessError):
                if os.waitpid(self._shell, os.WNOHANG)[0] == 0:
                    time.sleep(0.02)
                    continue
            return True
        return False


def main(arguments: list[str] | None = None) -> int:
    """Entry point of the process. The opening comes on standard input."""
    given = sys.argv[1:] if arguments is None else arguments
    root = Path(given[0]).resolve()
    opening = terminals.Opening.model_validate_json(sys.stdin.buffer.read())
    if not terminals.are_on(root):
        return 1
    (root / store.RECORDS / "terminals").mkdir(mode=0o700, parents=True, exist_ok=True)
    session = _Session(root, opening)
    logger.info("terminal_opened", terminal=opening.id, asked_by=opening.asked_by)
    session.run()
    time.sleep(_LAST_WORDS_FOR)
    terminals.forget(root, opening.id)
    logger.info("terminal_closed", terminal=opening.id, asked_by=opening.asked_by)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
