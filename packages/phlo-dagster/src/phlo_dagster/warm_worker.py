"""A warm worker that runs ``phlo materialize`` with the definitions already loaded.

Each ``phlo materialize`` used to start a fresh Python process in the Dagster
container, import Dagster, dlt and pandas and load every definition (several
seconds) before its first step ran. The warm worker does that work once: it
loads the definitions, then waits on a Unix socket. For each materialization,
``phlo_dagster.warm_run`` hands it the command line, the environment, the
working directory and its own standard streams, and the worker forks a child
that runs ``phlo_dagster.tagged_materialize`` with them. The child starts with
everything loaded and writes straight to the caller's streams; the worker sends
back its exit code.

A warm run must behave exactly like a fresh one, so the worker only serves when
nothing it loaded can differ:

* **Same inputs.** It records a fingerprint of what the definitions were
  built from: the environment (less the per-command variables listed in
  ``PER_COMMAND_VARIABLES``, which the child sets itself), the project's files
  (size and modification time, outside ``SKIPPED_DIRECTORIES``), every
  imported module's file and every import path. A request whose fingerprint
  differs is answered ``stale``: the caller runs the materialization in a
  fresh process, and the worker stops so the next one loads the new code.
* **Safe to fork.** A process may only fork while no other thread could hold
  a lock. The worker loads without the command's run-telemetry variables and
  stops run telemetry's sender thread once loaded (each child sets telemetry
  up again from the caller's environment), then refuses to serve if any
  other thread is still running.
* **Same output.** What loading printed (warnings about the project, for
  example) is printed again by each child before its run, as a fresh process
  would print it.
* **Nothing shared at run time.** Children inherit no open connection: the
  worker loads definitions and imports libraries but runs nothing.

The first ``phlo materialize`` after the worker stops (or before it starts)
runs in a fresh process as before and then starts the worker for the next one.
The worker leaves after ``PHLO_WARM_WORKER_IDLE_SECONDS`` (30 minutes by
default) without a request. ``PHLO_WARM_WORKER=false`` turns it off.

Usage: ``python -m phlo_dagster.warm_worker`` (started by ``warm_run``).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import select
import socket
import stat
import struct
import sys
import time
import warnings
from collections.abc import Iterable, Iterator, Mapping
from pathlib import Path
from typing import Any

#: Where the worker keeps its socket, lock and log (inside the container).
STATE_DIRECTORY = Path("/tmp/phlo-warm-worker")
SOCKET_NAME = "worker.sock"
LOCK_NAME = "worker.lock"
LOG_NAME = "worker.log"
#: Written when the worker refused to serve, so callers do not restart it at once.
REFUSED_NAME = "refused"
REFUSED_BACKOFF_SECONDS = 600
DEFAULT_IDLE_SECONDS = 1800

#: Variables each ``phlo materialize`` sets for itself. They describe the
#: command (its journal session, the contracts to refresh, run telemetry), not
#: the definitions, so the worker loads without them and each child gets the
#: caller's values.
PER_COMMAND_VARIABLES = frozenset(
    {
        "PHLO_RUN_SESSION",
        "PHLO_RUN_JOURNAL",
        "PHLO_RUN_KEEP_DEBUG",
        "PHLO_AUTO_REFRESH_CONTRACTS",
        "PHLO_CONTRACT_REFRESH_SELECTION",
        "PHLO_OBSERVE_PRETTY",
        "PHLO_OBSERVE_PRETTY_VERBOSE",
    }
)
#: Prefixes of telemetry and warm-worker variables, per command for the same reason.
PER_COMMAND_PREFIXES = ("OBSERVE_", "PHLO_WARM_WORKER")

#: Directories whose files never feed the definitions: version control,
#: environments, caches, build output and phlo's own runtime state.
SKIPPED_DIRECTORIES = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        "target",
        "logs",
        "dbt_packages",
        "runs",
        "contracts",
    }
)

#: Directories under the project's ``.phlo`` that hold what the stack and
#: runs write (storage, journals, logs, service state), never definition
#: inputs. Configuration there (``.env`` files, secrets, certificates,
#: authorization, overrides) still counts.
RUNTIME_STATE_DIRECTORIES = frozenset(
    {
        "audit",
        "contracts",
        "dagster",
        "logs",
        "minio",
        "nessie",
        "notebook-outputs",
        "notebook-runs",
        "observatory",
        "phlo-api",
        "query-preview",
        "runs",
        "state",
        "telemetry",
        "transform-editor",
        "trino",
        "trino-preview",
        "uploads",
        "volumes",
    }
)

#: Modules a materialization imports after the definitions; loaded up front.
PRELOADED_MODULES = (
    "dagster._cli",
    "dagster._cli.asset",
    "dagster_postgres",
    "phlo_dagster.tagged_materialize",
    "phlo_dagster.run_worker_health",
)

#: Length prefix of every message on the socket.
HEADER = struct.Struct("!Q")


def private_state_directory() -> bool:
    """Whether the state directory exists and only this user can reach it.

    A request carries the caller's environment, secrets included, and its
    standard streams, so neither side uses a directory another user could
    have made or could write to.
    """
    try:
        found = STATE_DIRECTORY.lstat()
    except OSError:
        return False
    return (
        stat.S_ISDIR(found.st_mode)
        and found.st_uid == os.getuid()
        and not found.st_mode & (stat.S_IRWXG | stat.S_IRWXO)
    )


def is_per_command(name: str) -> bool:
    """Whether an environment variable belongs to one command, not the definitions."""
    return name in PER_COMMAND_VARIABLES or name.startswith(PER_COMMAND_PREFIXES)


def loading_environment(variables: Mapping[str, str]) -> dict[str, str]:
    """The environment the worker loads definitions with: no per-command variables."""
    loaded = {name: value for name, value in variables.items() if not is_per_command(name)}
    # Refreshing contracts belongs to a command, before its run, never to the load.
    loaded["PHLO_AUTO_REFRESH_CONTRACTS"] = "0"
    return loaded


def environment_fingerprint(variables: Mapping[str, str]) -> str:
    """A digest of the variables the definitions may read."""
    digest = hashlib.sha256()
    for name, value in sorted(variables.items()):
        if not is_per_command(name):
            digest.update(f"{name}\0{value}\0".encode("utf-8", "surrogateescape"))
    return digest.hexdigest()


def _project_files(root: Path) -> Iterable[str]:
    state = str(root / ".phlo")
    stack = [str(root)]
    while stack:
        directory = stack.pop()
        try:
            entries = list(os.scandir(directory))
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=False):
                    if entry.name in SKIPPED_DIRECTORIES:
                        continue
                    if directory == state and entry.name in RUNTIME_STATE_DIRECTORIES:
                        continue
                    stack.append(entry.path)
                elif entry.is_file(follow_symlinks=False):
                    yield entry.path
            except OSError:
                continue


def files_fingerprint(root: Path, modules: Iterable[Any], import_paths: Iterable[str]) -> str:
    """A digest of the project's files, the imported modules' files and the import paths.

    Size and modification time only: reading every file would cost more than
    the load it saves. An import path's own time changes when a package is
    installed into it or removed.
    """
    paths = set(_project_files(root))
    for module in modules:
        path = getattr(module, "__file__", None)
        if isinstance(path, str):
            paths.add(path)
    paths.update(path for path in import_paths if path)
    digest = hashlib.sha256()
    for path in sorted(paths):
        stamp = _stamp(path) or "missing"
        digest.update(f"{path}\0{stamp}\0".encode("utf-8", "surrogateescape"))
    return digest.hexdigest()


def _stamp(path: str) -> str | None:
    """Modification time and size of a file, or None when it cannot be read."""
    try:
        found = Path(path).stat()
    except OSError:
        return None
    return f"{found.st_mtime_ns}:{found.st_size}"


def changed_file(root: Path, before: Mapping[str, str]) -> str | None:
    """The first project file whose stamp differs from ``before`` (for the log)."""
    for path in sorted(_project_files(root)):
        if before.get(path) != (_stamp(path) or "missing"):
            return path
    return None


def _project_stamps(root: Path) -> dict[str, str]:
    stamps = {}
    for path in _project_files(root):
        stamp = _stamp(path)
        if stamp is not None:
            stamps[path] = stamp
    return stamps


def send_message(connection: socket.socket, message: Mapping[str, Any]) -> None:
    """Send one length-prefixed JSON message."""
    body = json.dumps(message).encode()
    connection.sendall(HEADER.pack(len(body)) + body)


def _receive_exactly(connection: socket.socket, size: int) -> bytes:
    data = bytearray()
    while len(data) < size:
        chunk = connection.recv(size - len(data))
        if not chunk:
            raise ConnectionError("connection closed mid-message")
        data.extend(chunk)
    return bytes(data)


def receive_message(connection: socket.socket) -> dict[str, Any]:
    """Receive one length-prefixed JSON message."""
    (size,) = HEADER.unpack(_receive_exactly(connection, HEADER.size))
    return json.loads(_receive_exactly(connection, size))


def exit_code_of(status: int) -> int:
    """A shell-style exit code for a wait status (128 + signal for a killed child)."""
    code = os.waitstatus_to_exitcode(status)
    return 128 - code if code < 0 else code


class _Worker:
    """The serving loop: one forked child per request, exit codes sent back."""

    def __init__(
        self,
        root: Path,
        variables: Mapping[str, str],
        lock: Any = None,
        idle_seconds: float = DEFAULT_IDLE_SECONDS,
    ) -> None:
        self.root = root
        self.lock = lock
        self.environment = environment_fingerprint(variables)
        self.stamps = _project_stamps(root)
        self.files = files_fingerprint(root, list(sys.modules.values()), sys.path)
        self.children: dict[int, socket.socket] = {}
        #: What loading printed to (stdout, stderr); each child prints it again.
        self.load_output: tuple[bytes, bytes] = (b"", b"")
        #: The log records loading produced; each child routes them again.
        self.load_records: list[Any] = []
        self.listener: socket.socket | None = None
        self.last_request = time.monotonic()
        self.idle_seconds = idle_seconds

    def listen(self, path: Path) -> None:
        temporary = path.with_name(f"{path.name}.{os.getpid()}")
        temporary.unlink(missing_ok=True)
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listener.bind(str(temporary))
        temporary.chmod(0o600)
        listener.listen(16)
        # Callers connect only once everything is loaded.
        temporary.replace(path)
        self.listener = listener
        self.path = path
        self.inode = path.stat().st_ino

    def stop_listening(self) -> None:
        """Take no new requests; children already running still report back."""
        if self.listener is None:
            return
        self.listener.close()
        self.listener = None
        try:
            # A newer worker may already own the path.
            if self.path.stat().st_ino == self.inode:
                self.path.unlink()
        except OSError:
            pass
        if self.lock is not None:
            # Let the next worker load while these children finish.
            self.lock.close()
            self.lock = None

    def serve(self) -> None:
        while self.listener is not None or self.children:
            listener = self.listener
            readable: list[socket.socket] = [listener] if listener is not None else []
            ready, _, _ = select.select(readable, [], [], 0.5)
            if ready and listener is not None:
                connection, _ = listener.accept()
                self.last_request = time.monotonic()
                self._handle(connection)
            self._reap()
            if (
                self.listener is not None
                and not self.children
                and time.monotonic() - self.last_request > self.idle_seconds
            ):
                _log("idle; stopping")
                self.stop_listening()

    def _reap(self) -> None:
        while self.children:
            try:
                pid, status = os.waitpid(-1, os.WNOHANG)
            except ChildProcessError:
                return
            if pid == 0:
                return
            connection = self.children.pop(pid, None)
            if connection is None:
                continue
            with contextlib.suppress(OSError):
                send_message(connection, {"status": "exited", "code": exit_code_of(status)})
            connection.close()

    def _handle(self, connection: socket.socket) -> None:
        try:
            request, fds = _receive_request(connection)
        except (OSError, ValueError, ConnectionError) as exc:
            _log(f"bad request: {exc}")
            connection.close()
            return
        try:
            reason = self._stale_reason(request["env"])
            if reason is not None:
                _log(f"stale ({reason}); stopping")
                send_message(connection, {"status": "stale", "reason": reason})
                connection.close()
                self.stop_listening()
                return
            threads = _other_threads()
            if threads:
                # Something started a thread since loading: forking is no
                # longer safe, so this command and the next run fresh.
                reason = f"threads running: {', '.join(threads)}"
                _log(f"{reason}; stopping")
                send_message(connection, {"status": "stale", "reason": reason})
                connection.close()
                self.stop_listening()
                return
            pid = _fork_child(request, fds, connection, self)
            self.children[pid] = connection
            send_message(connection, {"status": "started", "pid": pid})
        finally:
            for fd in fds:
                os.close(fd)

    def _stale_reason(self, variables: Mapping[str, str]) -> str | None:
        if environment_fingerprint(variables) != self.environment:
            return "environment changed"
        if files_fingerprint(self.root, list(sys.modules.values()), sys.path) != self.files:
            changed = changed_file(self.root, self.stamps)
            return f"{changed} changed" if changed else "code or packages changed"
        return None


def _receive_request(connection: socket.socket) -> tuple[dict[str, Any], list[int]]:
    header, fds, _, _ = socket.recv_fds(connection, HEADER.size, 3)
    if len(header) < HEADER.size:
        header += _receive_exactly(connection, HEADER.size - len(header))
    (size,) = HEADER.unpack(header)
    request = json.loads(_receive_exactly(connection, size))
    if len(fds) != 3:
        for fd in fds:
            os.close(fd)
        raise ValueError("expected the caller's three standard streams")
    return request, list(fds)


def _fork_child(
    request: Mapping[str, Any], fds: list[int], connection: socket.socket, worker: _Worker
) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.flush()
    with warnings.catch_warnings():
        # Python warns about forking whenever the process has more than one
        # OS thread, native library threads included (jemalloc's, for
        # example). The worker has checked that no Python thread runs; and a
        # warning would go through phlo's logging to telemetry, whose sender
        # thread would make the next fork unsafe.
        warnings.simplefilter("ignore", DeprecationWarning)
        pid = os.fork()
    if pid:
        return pid
    # The child: never return into the serving loop.
    code = 1
    try:
        if worker.listener is not None:
            worker.listener.close()
        if worker.lock is not None:
            # A long run must not keep the next worker from starting.
            worker.lock.close()
        for other in worker.children.values():
            other.close()
        connection.close()
        for target, fd in enumerate(fds):
            os.dup2(fd, target)
        # A fresh process prints what loading the definitions printed (warnings
        # about the project, for example) before its run: so does this one.
        for target, printed in zip((1, 2), worker.load_output, strict=True):
            _write_all(target, printed)
        code = run_child(
            list(request["argv"]),
            dict(request["env"]),
            str(request["cwd"]),
            worker.load_records,
        )
    except BaseException:  # noqa: BLE001  # reason: a child must report, never fall back into the server
        import traceback

        traceback.print_exc()
    finally:
        os._exit(code)
    return 0  # pragma: no cover  # reason: os._exit above never returns


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        view = view[os.write(fd, view) :]


class _Capture:
    """Holds what the standard streams received while captured."""

    def __init__(self) -> None:
        self.stdout = b""
        self.stderr = b""


@contextlib.contextmanager
def _captured_output() -> Iterator[_Capture]:
    """Send file descriptors 1 and 2 to temporary files for the block."""
    import tempfile

    capture = _Capture()
    saved = [os.dup(1), os.dup(2)]
    files = [tempfile.TemporaryFile(), tempfile.TemporaryFile()]  # noqa: SIM115  # reason: closed below, after reading
    try:
        for stream in (sys.stdout, sys.stderr):
            stream.flush()
        for target, file in zip((1, 2), files, strict=True):
            os.dup2(file.fileno(), target)
        yield capture
    finally:
        for stream in (sys.stdout, sys.stderr):
            stream.flush()
        for target, fd in zip((1, 2), saved, strict=True):
            os.dup2(fd, target)
            os.close(fd)
        for file in files:
            file.seek(0)
        capture.stdout, capture.stderr = (file.read() for file in files)
        for file in files:
            file.close()
        # Keep them in the worker's own log as well.
        _write_all(1, capture.stdout)
        _write_all(1, capture.stderr)


class _RecordCapture:
    """Keeps the log records emitted while loading the definitions."""

    def __init__(self) -> None:
        import logging

        records: list[logging.LogRecord] = []

        class _Keep(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:
                records.append(record)

        self.records = records
        self._handler = _Keep()

    @contextlib.contextmanager
    def attached(self) -> Iterator[None]:
        import logging

        root = logging.getLogger()
        root.addHandler(self._handler)
        try:
            yield
        finally:
            root.removeHandler(self._handler)


def _route_load_records(records: Iterable[Any]) -> None:
    """Send the load's log records to phlo's log router, as a fresh load would.

    A fresh process logs while loading the definitions, and phlo's router
    files those records in the run journal and hands them to the log
    destinations. The worker loaded once, for no command, so each child
    routes them again for its own. Console output is replayed separately, as
    bytes, so only the router sees them here.
    """
    import logging

    from phlo.logging import LogRouterHandler

    routers = [h for h in logging.getLogger().handlers if isinstance(h, LogRouterHandler)]
    for record in records:
        for router in routers:
            if record.levelno >= router.level:
                router.handle(record)


def run_child(
    argv: list[str], environ: dict[str, str], cwd: str, load_records: Iterable[Any] = ()
) -> int:
    """Run one materialization in a forked child, as a fresh process would."""
    os.environ.clear()
    os.environ.update(environ)
    os.chdir(cwd)
    # The worker loaded with run telemetry and logging set up for no command;
    # set them up again for this one.
    from phlo import telemetry
    from phlo.logging import setup_logging

    telemetry.reset_after_fork()
    setup_logging(force=True)
    _route_load_records(load_records)

    from phlo_dagster import step_workers, tagged_materialize
    from phlo_dagster.framework import definitions
    from phlo_dagster.framework.schema_contracts import maybe_refresh_contracts
    from phlo_dagster.settings import get_settings

    # A fresh process refreshes contracts while loading the definitions; the
    # worker loaded them with refreshing off, so the child refreshes here,
    # before its run, when this command asked for it.
    maybe_refresh_contracts(Path(get_settings().workflows_path), definitions.logger)
    # The worker served only after checking that these definitions fork
    # safely, so step workers may start with them loaded as well.
    step_workers.preload_definitions_in_workers()
    try:
        returned = tagged_materialize.main(argv)
    except SystemExit as exit_:
        returned = tagged_materialize._exit_code(exit_.code)
    tagged_materialize._exit_now(returned)
    return returned  # pragma: no cover  # reason: _exit_now never returns


def _log(message: str) -> None:
    print(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} warm worker {os.getpid()}: {message}", flush=True)


def _other_threads() -> list[str]:
    import threading

    return [
        thread.name for thread in threading.enumerate() if thread is not threading.main_thread()
    ]


def _refuse(reason: str) -> int:
    _log(f"not serving: {reason}")
    (STATE_DIRECTORY / REFUSED_NAME).write_text(reason + "\n")
    return 0


def configured_idle_seconds() -> float:
    """``PHLO_WARM_WORKER_IDLE_SECONDS`` from this process's environment."""
    from phlo_dagster.settings import get_process_settings

    return get_process_settings().phlo_warm_worker_idle_seconds


def main() -> int:
    """Load the definitions, check they are safe to fork from, then serve."""
    import fcntl

    STATE_DIRECTORY.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not private_state_directory():
        _log(f"not serving: {STATE_DIRECTORY} is not private to this user")
        return 0
    lock = (STATE_DIRECTORY / LOCK_NAME).open("w")  # noqa: SIM115  # reason: held for the process lifetime
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return 0  # another worker is loading or serving
    # Read before loading strips the worker's own variables from the environment.
    idle = configured_idle_seconds()
    caller_environment = dict(os.environ)
    os.environ.clear()
    os.environ.update(loading_environment(caller_environment))
    started = time.monotonic()

    from phlo_dagster import startup_gc

    startup_gc.pause()
    import importlib

    records = _RecordCapture()
    with _captured_output() as load_output, records.attached():
        import phlo_dagster.framework.definitions  # noqa: F401  # reason: loading it is the point

        for name in PRELOADED_MODULES:
            importlib.import_module(name)
    startup_gc.resume()
    from phlo import telemetry

    # Logging while loading may have started run telemetry's sender thread.
    telemetry.release_for_fork()
    import gc

    gc.freeze()
    threads = _other_threads()
    if threads:
        return _refuse(f"loading left threads running: {', '.join(threads)}")
    worker = _Worker(Path.cwd(), caller_environment, lock, idle_seconds=idle)
    worker.load_output = (load_output.stdout, load_output.stderr)
    worker.load_records = records.records
    (STATE_DIRECTORY / REFUSED_NAME).unlink(missing_ok=True)
    worker.listen(STATE_DIRECTORY / SOCKET_NAME)
    _log(f"serving after {time.monotonic() - started:.1f} s")
    worker.serve()
    _log("stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
