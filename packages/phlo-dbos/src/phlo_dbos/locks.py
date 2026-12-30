"""Locks that end with the process holding them.

A launch's runner holds the launch's lock for as long as it lives, so a free
lock on an unfinished launch means its runner is gone and the launch can be
resumed: no heartbeat to tune, no stale-run timeout. An asset's lock keeps two
runs from writing one table at the same time. SQLite implies one machine, so
there the locks are files; on Postgres they are session advisory locks, which
work across machines.
"""

from __future__ import annotations

import errno
import hashlib
import os
import threading
import time
from typing import TYPE_CHECKING, Any, Protocol

import sqlalchemy as sa
import sqlalchemy.exc
from phlo.logging import get_logger

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

logger = get_logger(__name__)

PING_SECONDS = 5.0


class Locks(Protocol):
    """Named locks held by this process."""

    def acquire(self, name: str) -> bool:
        """Take ``name`` now; False when anyone (this process included) holds it."""
        ...

    def release(self, name: str) -> None:
        """Give ``name`` back."""
        ...

    def close(self) -> None:
        """Give every lock back."""
        ...


def acquire_within(locks: Locks, name: str, seconds: float) -> bool:
    """Take ``name``, trying for up to ``seconds`` (a probe may hold it for an instant)."""
    deadline = time.monotonic() + seconds
    while not locks.acquire(name):
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.05)
    return True


def is_free(locks: Locks, name: str) -> bool:
    """Whether nobody holds ``name``."""
    if not locks.acquire(name):
        return False
    locks.release(name)
    return True


if os.name == "nt":

    def _try_lock(fd: int) -> bool:
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EDEADLK):
                return False
            raise
        return True

else:

    def _try_lock(fd: int) -> bool:
        import fcntl

        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        return True


class FileLocks:
    """Locks on files in one folder, for processes of one machine."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self._held: dict[str, int] = {}
        self._guard = threading.Lock()

    def _path(self, name: str) -> Path:
        return self._folder / f"{hashlib.sha256(name.encode()).hexdigest()[:32]}.lock"

    def acquire(self, name: str) -> bool:
        with self._guard:
            if name in self._held:
                return False
            self._folder.mkdir(parents=True, exist_ok=True)
            fd = os.open(self._path(name), os.O_RDWR | os.O_CREAT, 0o600)
            try:
                locked = _try_lock(fd)
            except BaseException:
                os.close(fd)
                raise
            if not locked:
                os.close(fd)
                return False
            self._held[name] = fd
            return True

    def release(self, name: str) -> None:
        with self._guard:
            fd = self._held.pop(name, None)
        if fd is not None:
            os.close(fd)

    def close(self) -> None:
        for name in list(self._held):
            self.release(name)

    def forget(self, name: str) -> None:
        """Remove the file of a lock nobody will take again."""
        self._path(name).unlink(missing_ok=True)


class PostgresLocks:
    """Session advisory locks on one connection kept open for them.

    Postgres drops the locks with the connection. Another process may then take
    over what they protected, so losing the connection calls ``on_lost``, which
    must stop this process's work at once.
    """

    def __init__(self, engine: sa.Engine, scope: str, on_lost: Callable[[], None]) -> None:
        self._scope = scope
        self._connection = engine.connect().execution_options(isolation_level="AUTOCOMMIT")
        self._held: set[str] = set()
        self._guard = threading.Lock()
        self._closed = threading.Event()
        self._on_lost = on_lost
        self._watch = threading.Thread(target=self._ping, name="phlo-dbos-locks", daemon=True)
        self._watch.start()

    def _key(self, name: str) -> int:
        digest = hashlib.sha256(f"phlo:{self._scope}:{name}".encode()).digest()
        return int.from_bytes(digest[:8], "big", signed=True)

    def _call(self, function: str, name: str) -> Any:
        return self._connection.execute(
            sa.text(f"SELECT {function}(:key)"), {"key": self._key(name)}
        ).scalar()

    def _ping(self) -> None:
        while not self._closed.wait(PING_SECONDS):
            try:
                with self._guard:
                    if not self._closed.is_set():
                        self._connection.execute(sa.text("SELECT 1"))
            except sqlalchemy.exc.SQLAlchemyError as exc:
                logger.error("dbos_lock_connection_lost", error=str(exc))
                if self._held:
                    self._on_lost()
                return

    def acquire(self, name: str) -> bool:
        with self._guard:
            if name in self._held or not self._call("pg_try_advisory_lock", name):
                return False
            self._held.add(name)
            return True

    def release(self, name: str) -> None:
        with self._guard:
            if name in self._held:
                self._held.discard(name)
                self._call("pg_advisory_unlock", name)

    def close(self) -> None:
        with self._guard:
            self._closed.set()
            self._held.clear()
            # Really end the session: a pooled connection would keep the locks.
            self._connection.invalidate()
            self._connection.close()
