"""A DuckDB session for SQL that a person wrote: locked, bounded and able to be stopped.

The read-only path and the path for changes both run on it. The session sees
the lakehouse and nothing else: no files, no other databases, no settings.
"""

from __future__ import annotations

import asyncio
import contextlib
import threading
import time
from typing import TYPE_CHECKING

import duckdb
from phlo.capabilities.read_only_query import (
    ReadOnlyQueryLimitExceeded,
    ReadOnlyQueryRejected,
    ReadOnlyQueryUnavailable,
)
from phlo.exceptions import PhloConfigError, redact_sensitive_text

from phlo_duckdb import access_policies, engine, ready
from phlo_duckdb.engine import open_store, quote_literal, take_turn

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

    from phlo.capabilities.interfaces import EngineAttachment
    from phlo.security.access_policy import AccessPolicies

_MAX_REASON = 300
_REPEAT_STOP_SECONDS = 0.05


class Session:
    """The connection that a statement runs on, so another thread can stop it.

    DuckDB forgets an interrupt that arrives while no statement runs, so a stop
    is remembered and repeated until the work is over.
    """

    def __init__(self) -> None:
        self._conn: duckdb.DuckDBPyConnection | None = None
        self._lock = threading.Lock()
        self._over = threading.Event()
        self._stopped = False

    def opened(self, conn: duckdb.DuckDBPyConnection) -> None:
        """Let ``stop`` reach the connection. Raises when the work is stopped already."""
        with self._lock:
            self._conn = conn
        self.check()

    def check(self) -> None:
        """Raise when the work was stopped."""
        if self._stopped:
            raise duckdb.InterruptException("The statement was stopped.")

    def committing(self) -> None:
        """Say that the outcome is decided now: a stop comes before this, or too late."""
        with self._lock:
            self.check()
            self._conn = None

    def ended(self) -> None:
        """Let go of whoever stops a statement that is over."""
        with self._lock:
            self._conn = None
        self._over.set()

    def stop(self) -> None:
        """Stop the statement. Work that has yet to open its connection is refused there."""
        with self._lock:
            if self._stopped:
                return
            self._stopped = True
            if self._conn is None:
                # Work that was cancelled before it began never ends, so nor would the thread.
                return
        threading.Thread(target=self._interrupt, name="duckdb-stop", daemon=True).start()

    def _interrupt(self) -> None:
        while not self._over.is_set():
            with self._lock:
                if self._conn is not None:
                    # Best effort; the connection closes anyway.
                    with contextlib.suppress(Exception):
                        self._conn.interrupt()
            self._over.wait(_REPEAT_STOP_SECONDS)


async def bounded[T](
    work: Callable[[Session], T],
    *,
    seconds: float,
    should_cancel: Callable[[], bool] | None,
    settle: float = 0,
) -> T:
    """Run ``work`` in a thread, and stop it when it takes too long or is cancelled.

    ``settle`` is how long to wait for a stopped statement to end. A change that
    was already made by then is reported as made.
    """
    session = Session()

    def run() -> T:
        try:
            return work(session)
        finally:
            session.ended()

    task = asyncio.create_task(asyncio.to_thread(run))
    deadline = time.monotonic() + seconds
    try:
        while not task.done():
            cancelled = should_cancel is not None and should_cancel()
            if cancelled or time.monotonic() >= deadline:
                session.stop()
                if settle:
                    await asyncio.wait({task}, timeout=settle)
                    if task.done() and task.exception() is None:
                        break
                if cancelled:
                    raise ReadOnlyQueryUnavailable("The query was cancelled.")
                raise ReadOnlyQueryLimitExceeded("The query exceeded its execution time budget.")
            await asyncio.wait({task}, timeout=0.25)
        return task.result()
    finally:
        if not task.done():
            task.cancel()


def policies_in_force() -> AccessPolicies | None:
    """What is hidden from whoever reads now. Nothing is served while they are invalid."""
    try:
        return access_policies.configured_policies()
    except ValueError as exc:
        raise ReadOnlyQueryUnavailable(
            f"access_policies are invalid, so nothing is served: {exc}"
        ) from exc


@contextlib.contextmanager
def open_lake(
    session: Session, *, read_only: bool
) -> Generator[tuple[EngineAttachment, duckdb.DuckDBPyConnection]]:
    """Attach the lakehouse for as long as this lasts, in a session that sees nothing else."""
    with contextlib.ExitStack() as opened:
        try:
            attachment = engine.table_store_attachment(read_only=read_only)
            # Before the turn: the first start downloads the extensions.
            conn = ready.take(attachment)
            # Runs last, after this one is closed.
            opened.callback(ready.start_next, attachment)
            try:
                opened.enter_context(take_turn(attachment))
            finally:
                # Closed before the turn is over, or without one.
                opened.callback(conn.close)
            open_store(conn, attachment)
        except Exception as exc:
            why = redact_sensitive_text(str(exc))
            if isinstance(exc, PhloConfigError):
                # DuckDB reads some stores that it cannot write, such as Iceberg.
                raise ReadOnlyQueryUnavailable(why) from exc
            raise ReadOnlyQueryUnavailable(
                f"The DuckDB lakehouse could not be opened. {why}"
            ) from exc
        # Before the connection closes, so that nothing interrupts a closed one.
        opened.callback(session.ended)
        session.opened(conn)
        lock_down(conn, attachment)
        yield attachment, conn


def lock_down(conn: duckdb.DuckDBPyConnection, attachment: EngineAttachment) -> None:
    """Close every file and URL to the session but the lakehouse's own, and lock its settings."""
    if attachment.locations:
        # The store's own locations: its catalogue and its table files.
        listed = ", ".join(quote_literal(location) for location in attachment.locations)
        conn.execute(f"SET allowed_directories = [{listed}]")
        _allow_certificates(conn)
    conn.execute("SET enable_external_access = false")
    conn.execute("SET lock_configuration = true")


# Where DuckDB looks for the roots it trusts when ``ca_cert_file`` is not set.
_CERTIFICATES = (
    "/etc/ssl/certs/ca-certificates.crt",
    "/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem",
    "/etc/pki/tls/certs/ca-bundle.crt",
    "/etc/ssl/ca-bundle.pem",
    "/etc/ssl/cert.pem",
)


def _allow_certificates(conn: duckdb.DuckDBPyConnection) -> None:
    """Let DuckDB read the certificates that it checks an HTTPS bucket against."""
    chosen = conn.execute(
        "SELECT value FROM duckdb_settings() WHERE name = 'ca_cert_file' AND value <> ''"
    ).fetchall()
    listed = ", ".join(
        quote_literal(path) for path in (*(row[0] for row in chosen), *_CERTIFICATES)
    )
    conn.execute(f"SET allowed_paths = [{listed}]")


def rejected(exc: Exception, policies: AccessPolicies | None, what: str) -> ReadOnlyQueryRejected:
    """Say why DuckDB turned SQL down, as far as the person may know.

    A message can repeat a value from a row (``Could not convert 'ann@...'``), so
    where any column or row is hidden from people, only the kind of error is said.
    """
    name = type(exc).__name__
    lines = redact_sensitive_text(str(exc)).strip().splitlines()
    if policies is None and lines:
        message = f"DuckDB rejected the {what}: {lines[0][:_MAX_REASON]}"
    else:
        message = f"DuckDB rejected the {what} ({name})."
    return ReadOnlyQueryRejected(message, error_name=name)
