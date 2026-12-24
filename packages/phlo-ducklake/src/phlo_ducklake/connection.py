"""Open DuckDB connections with the project's DuckLake attached.

Every operation attaches the lake for itself and detaches it afterwards, so a
Dagster run, the API and a person at the CLI never hold the lake open between
operations. The DuckDB underneath is kept for the next operation: loading its
extensions takes longer than most writes, and keeps every other thread waiting.
The catalogue keeps paths relative to the data directory, and each attach names
the data directory this process sees, so the same lake opens from the host and
from inside the stack's containers.
"""

from __future__ import annotations

import os
import random
import threading
import time
from collections import deque
from collections.abc import Callable, Generator, Iterable, Mapping
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import duckdb
from phlo.cache_folders import mark_cache
from phlo.capabilities.interfaces import EngineAttachment, EngineSecret
from phlo.exceptions import redact_sensitive_text
from phlo.helpers.sql import quote_identifier

from phlo_ducklake.settings import DuckLakeSettings, get_settings

# What a version of a table carries when a person made it with SQL, and no run did.
BY_A_PERSON = '{"changed_with": "sql"}'


def quote_literal(value: str) -> str:
    """Return ``value`` as a SQL string literal."""
    return "'" + value.replace("'", "''") + "'"


def load_extensions(conn: duckdb.DuckDBPyConnection, extensions: Iterable[str]) -> None:
    """Load each extension, installing it into the extension directory on first use."""
    for name in extensions:
        try:
            conn.load_extension(name)
        except duckdb.Error:
            conn.install_extension(name)
            # All rows: a result that is still open would refuse the load below.
            [(folder,)] = conn.execute("SELECT current_setting('extension_directory')").fetchall()
            if folder:
                mark_cache(Path(folder))
            conn.load_extension(name)


def attach_options_sql(options: Mapping[str, Any]) -> str:
    """Render ``ATTACH`` options, for example ``(DATA_PATH '/lake/', READ_ONLY)``."""
    parts: list[str] = []
    for key, value in options.items():
        if value is True:
            parts.append(key.upper())
        elif value is False or value is None:
            continue
        elif isinstance(value, (int, float)):
            parts.append(f"{key.upper()} {value}")
        else:
            parts.append(f"{key.upper()} {quote_literal(str(value))}")
    return f" ({', '.join(parts)})" if parts else ""


def trust_stack_ca(conn: duckdb.DuckDBPyConnection) -> None:
    """Make DuckDB's HTTPS client trust the stack's CA when the project runs with TLS.

    DuckDB checks HTTPS against its own CA list, not ``SSL_CERT_FILE``. The
    bundle holds the stack's CA and the public roots, so a bucket outside the
    stack stays reachable.
    """

    from phlo.config import tls

    ca = tls.ca_file()
    if ca is None:
        return
    bundle = Path(ca).with_name(tls.CA_BUNDLE_FILE)
    conn.execute(f"SET ca_cert_file = {quote_literal(str(bundle if bundle.is_file() else ca))}")


def _secret_value_sql(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    return quote_literal(str(value))


def secret_sql(name: str, secret: EngineSecret) -> str:
    """Return the statement that registers ``secret`` for this connection only.

    The statement carries the credentials: run it, never log it.
    """
    parts = [f"TYPE {secret.kind}"]
    parts.extend(
        f"{key.upper()} {_secret_value_sql(value)}"
        for key, value in secret.options.items()
        if value is not None
    )
    return f"CREATE OR REPLACE TEMPORARY SECRET {quote_identifier(name)} ({', '.join(parts)})"


# Errors another writer causes for a moment: a SQLite catalogue busy with a
# concurrent commit or first-time set-up, or a DuckLake commit that lost a race
# (two runs creating the same schema). Trying again after a short wait succeeds.
_TRANSIENT_ERRORS = (
    "database is locked",
    "failed to commit ducklake transaction",
    "transaction conflict",
)
RETRY_ATTEMPTS = 8


def is_transient(exc: BaseException) -> bool:
    """Whether ``exc`` comes from a concurrent writer and is worth retrying."""
    message = str(exc).lower()
    return isinstance(exc, duckdb.Error) and any(marker in message for marker in _TRANSIENT_ERRORS)


# Tests replace this rather than the process-wide time.sleep.
_backoff_sleep = time.sleep


def retry_transient[T](operation: Callable[[], T], *, attempts: int = RETRY_ATTEMPTS) -> T:
    """Run ``operation``, retrying it with jittered backoff while it fails transiently."""
    for attempt in range(1, attempts + 1):
        try:
            return operation()
        except duckdb.Error as exc:
            if attempt == attempts or not is_transient(exc):
                raise
            _backoff_sleep(min(2.0, 0.05 * 2**attempt) * (0.5 + random.random()))
    raise AssertionError("unreachable")


def _secret_names(attachment: EngineAttachment) -> list[str]:
    return [f"phlo_{attachment.alias}_{index}" for index in range(len(attachment.secrets))]


def attach(conn: duckdb.DuckDBPyConnection, attachment: EngineAttachment) -> None:
    """Register the attachment's secrets and attach it under its alias.

    ``conn`` has the attachment's extensions loaded, and trusts the stack's CA.
    """
    for name, secret in zip(_secret_names(attachment), attachment.secrets, strict=True):
        conn.execute(secret_sql(name, secret))
    statement = (
        f"ATTACH {quote_literal(attachment.path)} AS {quote_identifier(attachment.alias)}"
        + attach_options_sql(attachment.options)
    )
    # The first attach of a new SQLite catalogue creates its tables; another
    # process doing the same holds the file for a moment.
    try:
        retry_transient(lambda: conn.execute(statement))
    except duckdb.Error as exc:
        # DuckDB repeats the whole address, with the catalogue's password in it.
        raise type(exc)(redact_sensitive_text(str(exc))) from None


def lake_attachment(
    settings: DuckLakeSettings | None = None, *, read_only: bool = False
) -> EngineAttachment:
    """Return how DuckDB attaches this project's lake."""
    settings = settings or get_settings()
    settings.refuse_data_left_on_disk()
    # Paths are stored relative to the data directory; the directory this
    # process sees (host or container) wins over the one recorded at creation.
    options: dict[str, Any] = {"data_path": settings.data_path(), "override_data_path": True}
    if metadata_schema := settings.metadata_schema():
        options["metadata_schema"] = metadata_schema
    if read_only:
        options["read_only"] = True
    secret = settings.object_store_secret()
    return EngineAttachment(
        alias=settings.ducklake_catalog_name,
        path=settings.attach_path(),
        options=options,
        extensions=settings.extensions(),
        secrets=(secret,) if secret else (),
        # An engine locked away from other files and URLs still reads the lake's own.
        locations=(settings.data_path(),),
        path_is_secret=settings.catalog_has_password(),
        turn=(lambda: _turns.take(read_only=read_only))
        if settings.catalog_is_local_file()
        else None,
        prepare=(lambda: make_lake_if_missing(settings)) if read_only else None,
        commit_note=lambda person, note: (
            f"CALL {quote_identifier(settings.ducklake_catalog_name)}.set_commit_message("
            f"{quote_literal(person)}, {quote_literal(note)}, "
            f"extra_info => {quote_literal(BY_A_PERSON)})"
        ),
    )


def new_connection(extension_directory: str) -> duckdb.DuckDBPyConnection:
    """Return an in-memory DuckDB connection using ``extension_directory``."""
    # UTC sessions export TIMESTAMPTZ columns to Arrow with a UTC zone, whatever the host's.
    # Secrets that a person saved for their own DuckDB, as `phlo connect` has them do, stay out.
    return duckdb.connect(
        config={
            "extension_directory": extension_directory,
            "TimeZone": "UTC",
            "allow_persistent_secrets": False,
        }
    )


# What a borrower can leave in the DuckDB itself, outside the lake and its own session.
# Not macros: they hold no data, and listing functions takes longer than all of this.
_LEFTOVERS = """
SELECT (SELECT count(*) FROM duckdb_databases() WHERE NOT internal AND database_name <> 'memory')
     + (SELECT count(*) FROM duckdb_schemas() WHERE NOT internal AND database_name = 'memory'
        AND schema_name <> 'main')
     + (SELECT count(*) FROM duckdb_tables() WHERE NOT internal)
     + (SELECT count(*) FROM duckdb_views() WHERE NOT internal)
     + (SELECT count(*) FROM duckdb_sequences())
     + (SELECT count(*) FROM duckdb_types() WHERE NOT internal)
     + (SELECT count(*) FROM duckdb_secrets())
"""


@dataclass
class _Engine:
    """An in-memory DuckDB with its extensions loaded, and the settings it started with."""

    root: duckdb.DuckDBPyConnection
    settings: dict[str, str | None] = field(default_factory=dict)

    def unchanged(self) -> bool:
        """Whether no borrower left a setting, table or secret for the next one.

        A read-only query, for example, shuts its DuckDB off from all files.
        Extensions that DuckDB loads by itself add settings, which is harmless.
        """
        try:
            if not self.settings.items() <= self.read_settings().items():
                return False
            return self.root.execute(_LEFTOVERS).fetchall() == [(0,)]
        except duckdb.Error:
            return False

    def read_settings(self) -> dict[str, str | None]:
        return dict(self.root.execute("SELECT name, value FROM duckdb_settings()").fetchall())

    def detach(self, attachment: EngineAttachment) -> bool:
        """Let go of the lake; return whether that worked.

        The operation is already done, so trouble here must not fail it: a
        write reported as failed would be written again.
        """
        try:
            self.root.execute(f"DETACH {quote_identifier(attachment.alias)}")
            for name in _secret_names(attachment):
                self.root.execute(f"DROP TEMPORARY SECRET {quote_identifier(name)}")
        except duckdb.Error:
            return False
        return True


# Engines between operations, with nothing attached. The key says what an engine
# was set up with, and the process it belongs to: a forked child has the
# parent's engines but none of the threads they need.
_idle: dict[tuple[int, str, tuple[str, ...]], list[_Engine]] = {}
# As many as one run builds assets at the same time. Each idle one takes about 5 MB.
MAX_IDLE = 8


@contextmanager
def _borrowed(
    extension_directory: str, attachment: EngineAttachment
) -> Generator[duckdb.DuckDBPyConnection, None, None]:
    """Attach ``attachment`` in an idle engine, or a new one, and yield a session of it.

    The session's temporary tables and registered data go with it. An engine
    whose operation raised is closed, whatever state it was left in. Only what
    needs the lake happens during its turn, not starting or checking an engine.
    """
    key = (os.getpid(), extension_directory, attachment.extensions)
    idle = _idle.setdefault(key, [])
    try:
        engine = idle.pop()
    except IndexError:
        engine = _Engine(new_connection(extension_directory))
    reusable = False
    try:
        if not engine.settings:
            load_extensions(engine.root, attachment.extensions)
            if "httpfs" in attachment.extensions:
                trust_stack_ca(engine.root)
            engine.settings = engine.read_settings()
        with attachment.turn() if attachment.turn else nullcontext():
            attach(engine.root, attachment)
            session = engine.root.cursor()
            try:
                yield session
            finally:
                session.close()
            detached = engine.detach(attachment)
        reusable = detached and engine.unchanged()
    finally:
        if reusable and len(idle) < MAX_IDLE:
            idle.append(engine)
        else:
            engine.root.close()


class _Turns:
    """Let one writer, or any number of readers, open the lake at a time.

    They go in the order they came, so neither kind can keep the other waiting
    for ever.

    A thread that has the lake open opens it again without waiting: cleaning up
    a private copy does so inside another write.
    """

    def __init__(self) -> None:
        self._changed = threading.Condition()
        self._queue: deque[object] = deque()
        self._readers = 0
        self._writing = False
        self._here = threading.local()

    @contextmanager
    def take(self, *, read_only: bool) -> Generator[None, None, None]:
        if getattr(self._here, "open", False):
            yield
            return
        place = object()
        with self._changed:
            self._queue.append(place)
            try:
                self._changed.wait_for(
                    lambda: (
                        self._queue[0] is place
                        and not self._writing
                        and (read_only or not self._readers)
                    )
                )
                if read_only:
                    self._readers += 1
                else:
                    self._writing = True
            finally:
                self._queue.remove(place)
                self._changed.notify_all()
        self._here.open = True
        try:
            yield
        finally:
            self._here.open = False
            with self._changed:
                if read_only:
                    self._readers -= 1
                else:
                    self._writing = False
                self._changed.notify_all()


# Within one process, users of a catalogue that is a file take turns. SQLite
# cannot commit while anything reads the file, and DuckDB reads it through more
# than one connection: a reader waiting for its second one and a writer waiting
# for the first to finish hold each other up until SQLite gives up, after five
# seconds, and one of them fails.
_turns = _Turns()


def _forget_parent_turns() -> None:
    global _turns
    _turns = _Turns()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_forget_parent_turns)


# What DuckLake says when a read-only ATTACH finds a catalogue without a lake in it.
_NO_LAKE_YET = "creating a new ducklake is explicitly disabled"
# The lakes this process has seen: once made, a lake is not checked again.
_made: set[tuple[str, str]] = set()


def make_lake_if_missing(settings: DuckLakeSettings) -> None:
    """Create the empty lake when nothing has written to this project yet.

    A read-only ATTACH refuses a lake that is not there, so the first read of a
    fresh project makes it, as the first write would. Without this, everything
    that only reads fails until something is loaded.
    """
    lake = (settings.attach_path(), settings.metadata_schema())
    if not settings.local_catalog_missing():
        if lake in _made:
            return
        attachment = replace(lake_attachment(settings, read_only=True), prepare=None)
        try:
            with _borrowed(settings.extension_directory(), attachment):
                pass
        except duckdb.Error as exc:
            if _NO_LAKE_YET not in str(exc).lower():
                raise
        else:
            _made.add(lake)
            return
    with lake_connection(settings):
        pass
    _made.add(lake)


@contextmanager
def lake_connection(
    settings: DuckLakeSettings | None = None, *, read_only: bool = False
) -> Generator[duckdb.DuckDBPyConnection, None, None]:
    """Yield a connection with the lake attached; let go of the lake afterwards.

    With a catalogue that is a file, one writer or several readers of this process
    have it at a time; the others wait here.
    """
    settings = settings or get_settings()
    if read_only:
        make_lake_if_missing(settings)
    else:
        settings.prepare_local_paths()
    attachment = lake_attachment(settings, read_only=read_only)
    with _borrowed(settings.extension_directory(), attachment) as conn:
        yield conn
