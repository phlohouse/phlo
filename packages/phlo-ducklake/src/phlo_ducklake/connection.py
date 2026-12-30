"""Open DuckDB connections with the project's DuckLake attached.

Every operation attaches the lakehouse for itself and detaches it afterwards, so a
Dagster run, the API and a person at the CLI never hold the lakehouse open between
operations. The DuckDB underneath is kept for the next operation: loading its
extensions takes longer than most writes, and keeps every other thread waiting.
The catalogue keeps paths relative to the data directory, and each attach names
the data directory this process sees, so the same lakehouse opens from the host and
from inside the stack's containers.
"""

from __future__ import annotations

import json
import os
import random
import threading
import time
from collections import deque
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import duckdb
from phlo.cache_folders import mark_cache
from phlo.capabilities.interfaces import EngineAttachment, EngineSecret
from phlo.exceptions import redact_sensitive_text
from phlo.helpers.sql import quote_identifier

from phlo_ducklake.settings import DuckLakeSettings, get_settings

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterable, Mapping

# What a version of a table carries when a person made it with SQL, and no run did.
CHANGED_WITH_SQL = {"changed_with": "sql"}
BY_A_PERSON = json.dumps(CHANGED_WITH_SQL)


def by_a_person(extra: object) -> bool:
    """Whether the note of a commit says that a person made it."""
    try:
        note = json.loads(str(extra or "{}"))
    except ValueError:
        return False
    return isinstance(note, dict) and all(
        note.get(key) == value for key, value in CHANGED_WITH_SQL.items()
    )


def quote_literal(value: str) -> str:
    """Return ``value`` as a SQL string literal."""
    return "'" + value.replace("'", "''") + "'"


def load_extensions(conn: duckdb.DuckDBPyConnection, extensions: Iterable[str]) -> None:
    """Load each extension, installing it into the extension directory on first use."""
    for name in extensions:
        # As SQL: `conn.load_extension` holds up every other thread of Python until it is done.
        load = f"LOAD {quote_identifier(name)}"
        try:
            conn.execute(load)
        except duckdb.Error:
            conn.execute(f"INSTALL {quote_identifier(name)}")
            conn.execute(load)
    # DuckDB can also have installed them by itself, on the load.
    [(folder,)] = conn.execute("SELECT current_setting('extension_directory')").fetchall()
    if folder and Path(folder).is_dir():
        mark_cache(Path(folder))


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


def secret_sql(name: str, secret: EngineSecret, *, kept_in: str | None = None) -> str:
    """Return the statement that registers ``secret`` for this connection only.

    With ``kept_in`` it is kept in that secret storage, such as MotherDuck's.
    The statement carries the credentials: run it, never log it.
    """
    parts = [f"TYPE {secret.kind}"]
    parts.extend(
        f"{key.upper()} {_secret_value_sql(value)}"
        for key, value in secret.options.items()
        if value is not None
    )
    kind = "PERSISTENT" if kept_in else "TEMPORARY"
    place = f" IN {kept_in}" if kept_in else ""
    return f"CREATE OR REPLACE {kind} SECRET {quote_identifier(name)}{place} ({', '.join(parts)})"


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


def apply_settings(conn: duckdb.DuckDBPyConnection, settings: Mapping[str, str]) -> None:
    """Give a new DuckDB what the attachment needs, such as MotherDuck's token.

    DuckDB takes these only before the first attach that uses them.
    """
    for name, value in settings.items():
        conn.execute(f"SET {quote_identifier(name)} = {quote_literal(value)}")


def _secret_names(attachment: EngineAttachment) -> list[str]:
    return [f"phlo_{attachment.alias}_{index}" for index in range(len(attachment.secrets))]


def attach(conn: duckdb.DuckDBPyConnection, attachment: EngineAttachment) -> None:
    """Register the attachment's secrets and attach it under its alias.

    ``conn`` has the attachment's extensions loaded and its settings applied, and trusts
    the stack's CA.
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


def attach_catalogue(
    conn: duckdb.DuckDBPyConnection,
    settings: DuckLakeSettings,
    alias: str,
    *,
    read_only: bool = False,
) -> str:
    """Attach the database with DuckLake's own tables, and return the SQL prefix of them.

    ``conn`` has the settings' ``catalogue_extensions`` and ``engine_settings``.
    """
    backend, location = settings.catalog()
    kind = {"sqlite": "TYPE sqlite", "postgres": "TYPE postgres", "mysql": "TYPE mysql"}
    options = [kind[backend]] if backend in kind else []
    if read_only:
        options.append("READ_ONLY")
    path = settings.motherduck_tables() if backend == "motherduck" else location
    rendered = f" ({', '.join(options)})" if options else ""
    try:
        conn.execute(f"ATTACH {quote_literal(path)} AS {quote_identifier(alias)}{rendered}")
    except duckdb.Error as exc:
        raise type(exc)(redact_sensitive_text(str(exc))) from None
    schema = settings.metadata_schema() or ("public" if backend == "postgres" else "main")
    return f"{quote_identifier(alias)}.{quote_identifier(schema)}"


def lake_attachment(
    settings: DuckLakeSettings | None = None, *, read_only: bool = False
) -> EngineAttachment:
    """Return how DuckDB attaches this project's lakehouse."""
    settings = (settings or get_settings()).for_one_attach()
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
        settings=settings.engine_settings(),
        secrets=(secret,) if secret else (),
        # An engine locked away from other files and URLs still reads the lakehouse's own.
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
    # Secrets that a person saved for their own DuckDB, as `phlo connect` has them do, stay out:
    # it looks where none can be. Without `allow_persistent_secrets`, DuckLake cannot attach a
    # catalogue in PostgreSQL.
    return duckdb.connect(
        config={
            "extension_directory": extension_directory,
            "TimeZone": "UTC",
            "secret_directory": f"{os.devnull}/no-secrets",
        }
    )


# What a borrower can leave in the DuckDB itself, outside the lakehouse and its own session.
# Not macros: they hold no data, and listing functions takes longer than all of this.
# MotherDuck adds a database about itself, and lists the secrets that are kept there.
_LEFTOVERS = """
SELECT (SELECT count(*) FROM duckdb_databases() WHERE NOT internal
        AND database_name NOT IN ('memory', 'md_information_schema'))
     + (SELECT count(*) FROM duckdb_schemas() WHERE NOT internal AND database_name = 'memory'
        AND schema_name <> 'main')
     + (SELECT count(*) FROM duckdb_tables() WHERE NOT internal
        AND database_name <> 'md_information_schema')
     + (SELECT count(*) FROM duckdb_views() WHERE NOT internal
        AND database_name <> 'md_information_schema')
     + (SELECT count(*) FROM duckdb_sequences() WHERE database_name <> 'md_information_schema')
     + (SELECT count(*) FROM duckdb_types() WHERE NOT internal
        AND database_name <> 'md_information_schema')
     + (SELECT count(*) FROM duckdb_secrets() WHERE storage = 'memory')
"""


@dataclass
class _Engine:
    """An in-memory DuckDB with its extensions loaded, and the settings it started with."""

    root: duckdb.DuckDBPyConnection
    ready: bool = False
    # As they are once the lakehouse was attached: the first attach can add some of its own.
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

    def attach(self, attachment: EngineAttachment) -> None:
        """Attach the lakehouse to an engine that is ready."""
        attach(self.root, attachment)
        if not self.settings:
            self.settings = self.read_settings()

    def detach(self, attachment: EngineAttachment) -> bool:
        """Let go of the lakehouse; return whether that worked.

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
_idle: dict[tuple[Any, ...], list[_Engine]] = {}
# As many as one run builds assets at the same time. Each idle one takes about 5 MB.
MAX_IDLE = 8


def _take_engine(
    extension_directory: str, attachment: EngineAttachment
) -> tuple[_Engine, list[_Engine]]:
    """Return an idle engine, or a new one, and the list it goes back to."""
    given = tuple(attachment.settings.items())
    key = (os.getpid(), extension_directory, attachment.extensions, given)
    idle = _idle.setdefault(key, [])
    try:
        return idle.pop(), idle
    except IndexError:
        return _Engine(new_connection(extension_directory)), idle


def _make_ready(engine: _Engine, attachment: EngineAttachment) -> None:
    """Load what a new engine needs; one that was used before has it."""
    if engine.ready:
        return
    load_extensions(engine.root, attachment.extensions)
    if "httpfs" in attachment.extensions:
        trust_stack_ca(engine.root)
    apply_settings(engine.root, attachment.settings)
    engine.ready = True


def _give_back(engine: _Engine, idle: list[_Engine], *, reusable: bool) -> None:
    if reusable and len(idle) < MAX_IDLE:
        idle.append(engine)
    else:
        engine.root.close()


@contextmanager
def _borrowed(
    extension_directory: str, attachment: EngineAttachment
) -> Generator[duckdb.DuckDBPyConnection, None, None]:
    """Attach ``attachment`` in an engine of its own and yield a session of it.

    The session's temporary tables and registered data go with it. An engine
    whose operation raised is closed, whatever state it was left in. Only what
    needs the lakehouse happens during its turn, not starting or checking an engine.
    """
    engine, idle = _take_engine(extension_directory, attachment)
    reusable = False
    try:
        _make_ready(engine, attachment)
        with attachment.turn() if attachment.turn else nullcontext():
            engine.attach(attachment)
            session = engine.root.cursor()
            try:
                yield session
            finally:
                session.close()
            detached = engine.detach(attachment)
        reusable = detached and engine.unchanged()
    finally:
        _give_back(engine, idle, reusable=reusable)


@dataclass(eq=False)
class _Shared:
    """An engine that everyone who reads the same lakehouse at the same time uses together.

    An engine each would take about 8 MB and 19 threads, and longer to start
    than most reads: a page of Observatory that reads many tables at once would
    leave ``MAX_IDLE`` of them behind.
    """

    process: int
    extension_directory: str
    attachment: EngineAttachment
    readers: int = 0
    # Whether a reader may have left it in a state that the next one must not see.
    spoiled: bool = False
    engine: _Engine | None = None
    idle: list[_Engine] = field(default_factory=list)
    attaching: threading.Lock = field(default_factory=threading.Lock)

    def serves(self, extension_directory: str, attachment: EngineAttachment) -> bool:
        return (
            self.process == os.getpid()
            and self.extension_directory == extension_directory
            and self.attachment == attachment
        )

    def session(self) -> duckdb.DuckDBPyConnection:
        """Return a session of the engine, which the first reader attaches."""
        with self.attaching:
            if self.engine is None:
                engine, idle = _take_engine(self.extension_directory, self.attachment)
                try:
                    _make_ready(engine, self.attachment)
                    engine.attach(self.attachment)
                except BaseException:
                    engine.root.close()
                    raise
                self.engine, self.idle = engine, idle
            return self.engine.root.cursor()


# The engines that are being read with now, and what guards the list and the counts in it.
_shared: list[_Shared] = []
_shared_lock = threading.Lock()
# Held while an engine starts for readers or comes back from the last of them, so
# that readers who come together start one. Its holder never waits for a turn.
_starting_lock = threading.Lock()


def _start_if_none(extension_directory: str, attachment: EngineAttachment) -> None:
    """Have an engine ready before a reader's turn, so that no writer waits for it to start."""
    with _starting_lock:
        with _shared_lock:
            if any(shared.serves(extension_directory, attachment) for shared in _shared):
                return
        engine, idle = _take_engine(extension_directory, attachment)
        try:
            _make_ready(engine, attachment)
        except BaseException:
            engine.root.close()
            raise
        idle.append(engine)


def _join(extension_directory: str, attachment: EngineAttachment) -> _Shared:
    # Not while someone looks for an engine: joining takes the one they are about to find.
    with _starting_lock, _shared_lock:
        for shared in _shared:
            if shared.serves(extension_directory, attachment):
                break
        else:
            shared = _Shared(os.getpid(), extension_directory, attachment)
            _shared.append(shared)
        shared.readers += 1
        return shared


def _leave(shared: _Shared, *, spoiled: bool) -> bool:
    """Stop reading with ``shared``; return whether that was its last reader."""
    with _shared_lock:
        shared.readers -= 1
        shared.spoiled = shared.spoiled or spoiled
        last = shared.readers == 0
        # Nobody joins an engine that is spoiled or about to let go of the lakehouse.
        if (last or shared.spoiled) and shared in _shared:
            _shared.remove(shared)
        return last


@contextmanager
def _reading(
    extension_directory: str, attachment: EngineAttachment
) -> Generator[duckdb.DuckDBPyConnection, None, None]:
    """Yield a session that reads ``attachment``, in one engine with whoever else reads it now.

    Each reader has its own turn, and the last one to leave lets go of the lakehouse
    before its turn is over, so a writer never finds it open. An engine that
    raised for one reader serves the others to the end, and is closed then.
    """
    _start_if_none(extension_directory, attachment)
    with attachment.turn() if attachment.turn else nullcontext():
        shared = _join(extension_directory, attachment)
        spoiled = True
        try:
            session = shared.session()
            try:
                yield session
                spoiled = False
            except LookupError:
                # The lakehouse has no such table, which is an answer.
                spoiled = False
                raise
            finally:
                session.close()
        finally:
            # Whoever comes now waits for the engine to be given back, and starts none.
            with _starting_lock:
                if _leave(shared, spoiled=spoiled) and (engine := shared.engine) is not None:
                    detached = engine.detach(attachment)
                    reusable = detached and not shared.spoiled and engine.unchanged()
                    _give_back(engine, shared.idle, reusable=reusable)


class _Turns:
    """Let one writer, or any number of readers, open the lakehouse at a time.

    They go in the order they came, so neither kind can keep the other waiting
    for ever.

    A thread that has the lakehouse open opens it again without waiting: cleaning up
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


def _forget_parent_locks() -> None:
    global _turns, _shared_lock, _starting_lock
    _turns = _Turns()
    # Another thread of the parent may have held these.
    _shared_lock = threading.Lock()
    _starting_lock = threading.Lock()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_forget_parent_locks)


# What DuckLake says when a read-only ATTACH finds a catalogue without a lakehouse in it.
_NO_LAKE_YET = "creating a new ducklake is explicitly disabled"
# The lakehouses this process has seen: once made, a lakehouse is not checked again.
_made: set[tuple[str, str]] = set()


def make_lake_if_missing(settings: DuckLakeSettings) -> None:
    """Create the empty lakehouse when nothing has written to this project yet.

    A read-only ATTACH refuses a lakehouse that is not there, so the first read of a
    fresh project makes it, as the first write would. Without this, everything
    that only reads fails until something is loaded.
    """
    lake = (settings.attach_path(), settings.metadata_schema())
    if not settings.local_catalog_missing():
        if lake in _made:
            return
        attachment = replace(lake_attachment(settings, read_only=True), prepare=None)
        try:
            with _reading(settings.extension_directory(), attachment):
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
    """Yield a connection with the lakehouse attached; let go of the lakehouse afterwards.

    With a catalogue that is a file, one writer or several readers of this process
    have it at a time; the others wait here.

    Readers at the same time share one DuckDB, each in a session with its own
    temporary tables. A setting of the whole DuckDB that one of them changes holds
    for the others until the last one is done, so only read here. SQL that a person
    wrote runs in a DuckDB of its own (``phlo_duckdb.sessions``).
    """
    settings = settings or get_settings()
    if read_only:
        make_lake_if_missing(settings)
    else:
        settings.prepare_local_paths()
    attachment = lake_attachment(settings, read_only=read_only)
    session = _reading if read_only else _borrowed
    with session(settings.extension_directory(), attachment) as conn:
        yield conn
