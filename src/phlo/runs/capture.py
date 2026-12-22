"""Capture what user code says while a step runs.

Inside a step, three things a project's own code writes become events filed
under the step (and the stage) they were written in:

- ``phlo.log("...")``;
- records from the project's own ``logging`` loggers, from INFO up (phlo and
  library loggers keep the configured level);
- ``print`` output.

Nothing is taken away: lines still reach the console and the orchestrator's
own log capture exactly as before.

A step also holds its debug detail: every log record of the project's and of
phlo's below the level that is normally kept stays in memory while the step
runs. If the step succeeds it is thrown away. If the step fails it is
written to the run journal, each line with the time and the stage it was
written in, so the failed run can be read in full without running it again
with debug switched on.
"""

from __future__ import annotations

import contextlib
import logging
import sys
import threading
import traceback
import uuid
from collections import deque
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from phlo.config.env import resolve_project_root
from phlo.exceptions import redact_sensitive_text

_CAPTURING: ContextVar[bool] = ContextVar("phlo_user_capture", default=False)
_EMITTING: ContextVar[bool] = ContextVar("phlo_user_capture_emitting", default=False)
# The level log records are normally kept from, while debug detail is held.
_ROUTED_FROM: ContextVar[int | None] = ContextVar("phlo_user_capture_routed", default=None)
_SEVERITY = {"warning": "warn", "fatal": "critical"}
_NOT_USER_PARTS = {"site-packages", "dist-packages", ".venv", "node_modules"}
_MAX_MESSAGE = 4000
# Debug detail held per step; the newest lines win.
HELD_LINES = 2000
_HELD_MESSAGE = 2000


def _project_root() -> Path | None:
    try:
        return resolve_project_root()
    except (OSError, ValueError):
        return None


def is_user_path(path: str | None, root: Path | None) -> bool:
    """Whether a source file belongs to the project (not an installed package)."""
    if not path or root is None or path.startswith("<"):
        # "<string>" and "<frozen os>" are Python's own generated code, not files.
        return False
    try:
        relative = Path(path).resolve().relative_to(root)
    except (OSError, ValueError):
        return False
    return not _NOT_USER_PARTS.intersection(relative.parts)


def _relative(path: str, root: Path | None) -> str:
    if root is None:
        return path
    try:
        return str(Path(path).resolve().relative_to(root))
    except (OSError, ValueError):
        return path


def _emit(message: str, *, level: str, **attributes: Any) -> None:
    """Send one user line as an ``application.log`` event."""
    if _EMITTING.get():
        return
    token = _EMITTING.set(True)
    try:
        from phlo import telemetry

        telemetry.emit(
            "application.log",
            category="application",
            delivery="telemetry",
            severity=_SEVERITY.get(level, level),
            outcome="failure" if level in {"error", "critical", "fatal"} else None,
            attributes={
                "message": redact_sensitive_text(message)[:_MAX_MESSAGE],
                "level": level.upper(),
                "origin": "user",
                **{key: value for key, value in attributes.items() if value is not None},
            },
        )
    finally:
        _EMITTING.reset(token)


def log(message: object, *, level: str = "info", **fields: Any) -> None:
    """Write a line into the run you are in.

    ``phlo.log("fetched page", page=3, rows=500)`` shows up under the step and
    stage that wrote it in ``phlo logs --run``. Outside a run it is an
    ordinary log line.
    """
    text = str(message)
    normalized = level.strip().lower()
    if fields:
        rendered = " ".join(f"{key}={value}" for key, value in fields.items())
        text = f"{text}  {rendered}"
    logger = logging.getLogger("phlo.user")
    numeric = logging.getLevelNamesMapping().get(normalized.upper(), logging.INFO)
    routed_from = _ROUTED_FROM.get()
    if _CAPTURING.get() and numeric < (
        routed_from if routed_from is not None else logger.getEffectiveLevel()
    ):
        # Below the console level the stdlib logger would drop the line; the
        # run still gets it.
        _emit(text, level=normalized, logger="phlo.log")
        return
    # At or above the console level the line is routed like any other log
    # record, marked as the project's own.
    logger.log(numeric, text, extra={"origin": "user"})


class _UserLogHandler(logging.Handler):
    """Emit records written by the project's code below the routed level."""

    def __init__(self, root: Path | None, routed_from: int) -> None:
        super().__init__(level=logging.INFO)
        self._root = root
        self._routed_from = routed_from

    def emit(self, record: logging.LogRecord) -> None:
        """Forward a user record; records at the routed level are already sent."""
        if _EMITTING.get() or record.levelno >= self._routed_from:
            return
        if not is_user_path(record.pathname, self._root):
            return
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001  # reason: a bad format string is the user's line as written
            message = str(record.msg)
        with contextlib.suppress(Exception):
            _emit(
                message,
                level=record.levelname.lower(),
                logger=record.name,
                file=_relative(record.pathname, self._root),
                line=record.lineno,
            )


# Fields every structured line carries, which the run view already shows.
_NOT_DETAIL = {"logger", "level", "timestamp", "service", "tags", "origin", "standing"}


def _held_message(record: logging.LogRecord) -> str:
    """A record as one line: its message, then the fields logged with it."""
    from phlo.logging import _extract_message_and_extra

    try:
        message, fields = _extract_message_and_extra(record)
    except Exception:  # noqa: BLE001  # reason: a bad format string is the line as written
        return str(record.msg)
    shown = [
        f"{key}={value}"
        for key, value in fields.items()
        if key not in _NOT_DETAIL
        and value is not None
        and isinstance(value, str | int | float | bool)
    ]
    return "  ".join(part for part in (message or "", " ".join(shown)) if part)


class _HeldDetail(logging.Handler):
    """Hold the records nothing else keeps, until the step is known to have failed."""

    def __init__(self, root: Path | None, routed_from: int) -> None:
        super().__init__(level=logging.DEBUG)
        self._root = root
        self._routed_from = routed_from
        self.held: deque[dict[str, Any]] = deque(maxlen=HELD_LINES)
        self.seen = 0

    def emit(self, record: logging.LogRecord) -> None:
        """Keep a record that is below every level that is already recorded."""
        if _EMITTING.get() or record.levelno >= self._routed_from:
            return
        user = is_user_path(record.pathname, self._root)
        if user and record.levelno >= logging.INFO:
            # The project's own lines from INFO up are already part of the run.
            return
        try:
            from phlo import telemetry

            correlation = telemetry.current_correlation()
            if not correlation:
                return
            message = _held_message(record)
            if not message:
                return
            attributes: dict[str, Any] = {
                "message": redact_sensitive_text(message)[:_HELD_MESSAGE],
                "level": record.levelname.upper(),
                "logger": record.name,
                "kept": "on_failure",
            }
            if user:
                attributes["origin"] = "user"
                attributes["file"] = _relative(record.pathname, self._root)
                attributes["line"] = record.lineno
            at = datetime.fromtimestamp(record.created, UTC)
            self.seen += 1
            self.held.append(
                {
                    "schema_version": "2.0",
                    "event_id": uuid.uuid4().hex,
                    "event": "application.log",
                    "category": "application",
                    "outcome": "success",
                    "severity": _SEVERITY.get(record.levelname.lower(), record.levelname.lower()),
                    "observed_at": at.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                    "correlation": correlation,
                    "attributes": attributes,
                }
            )
        except Exception:  # noqa: BLE001  # reason: holding detail must never fail the step
            return

    def keep(self) -> int:
        """Write what is held to the run journal; return how many lines."""
        from phlo import telemetry

        records = list(self.held)
        self.held.clear()
        if records and self.seen > len(records):
            # Say so when the step wrote more than is held.
            records[0]["attributes"]["earlier_lines_dropped"] = self.seen - len(records)
        telemetry.write_to_journal(records)
        return len(records)


def _detail_loggers(users: list[logging.Logger]) -> list[logging.Logger]:
    """Loggers whose debug lines are worth holding: phlo's own and the project's.

    Third-party libraries are left at their level. Their debug output is
    heavy enough to slow a step, and a step pays for it whether or not it
    fails.
    """
    found = {
        name.split(".")[0]
        for name in logging.root.manager.loggerDict
        if name.split(".")[0] == "phlo" or name.startswith("phlo_")
    }
    loggers = [logging.getLogger(name) for name in sorted(found | {"phlo"})]
    return [*loggers, *users]


def _hold_detail(
    root: Path | None, root_logger: logging.Logger, users: list[logging.Logger]
) -> tuple[Any, Any] | None:
    """Start holding debug detail; return the handler and how to stop."""
    from phlo import telemetry

    routed_from = root_logger.getEffectiveLevel()
    if not telemetry.keeps_debug_on_failure():
        return None
    lowered = [
        (logger, logger.level)
        for logger in _detail_loggers(users)
        if logger.getEffectiveLevel() > logging.DEBUG
    ]
    if not lowered:
        return None
    handler = _HeldDetail(root, routed_from)
    # The lowered loggers pass their records on to the root logger's handlers.
    # Any of those with no level of its own is pinned to the configured one,
    # so nothing more reaches the console or a file. The handler that puts the
    # project's own lines in the run is left alone: it has its own, lower bar.
    pinned = [
        h
        for h in root_logger.handlers
        if h.level < routed_from and not isinstance(h, _UserLogHandler)
    ]
    levels = [h.level for h in pinned]
    for existing in pinned:
        existing.setLevel(routed_from)
    root_logger.addHandler(handler)
    for logger, _level in lowered:
        logger.setLevel(logging.DEBUG)
    token = _ROUTED_FROM.set(routed_from)

    def undo() -> None:
        _ROUTED_FROM.reset(token)
        for logger, level in lowered:
            logger.setLevel(level)
        root_logger.removeHandler(handler)
        for existing, level in zip(pinned, levels, strict=True):
            existing.setLevel(level)

    return handler, undo


class _Tee:
    """Pass writes through to the real stream and emit each finished line."""

    def __init__(self, stream: Any, name: str) -> None:
        self._stream = stream
        self._name = name
        self._buffer = ""
        self._lock = threading.Lock()

    def write(self, text: str) -> int:
        """Write through, then emit whole lines."""
        written = self._stream.write(text)
        if not isinstance(text, str) or _EMITTING.get():
            return written
        with self._lock:
            self._buffer += text
            *lines, self._buffer = self._buffer.split("\n")
        for line in lines:
            if line.strip():
                with contextlib.suppress(Exception):
                    _emit(line.rstrip(), level="info", stream=self._name)
        return written

    def finish(self) -> None:
        """Emit a last line that never got its newline."""
        with self._lock:
            rest, self._buffer = self._buffer, ""
        if rest.strip():
            with contextlib.suppress(Exception):
                _emit(rest.rstrip(), level="info", stream=self._name)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._stream, name)


def _user_loggers(root: Path | None) -> list[logging.Logger]:
    """Loggers named after project modules that still inherit their level."""
    found: list[logging.Logger] = []
    for name, logger in list(logging.root.manager.loggerDict.items()):
        if not isinstance(logger, logging.Logger) or logger.level != logging.NOTSET:
            continue
        module = sys.modules.get(name)
        if is_user_path(getattr(module, "__file__", None), root):
            found.append(logger)
    return found


class _Capture:
    """Context manager that captures the project's log lines and prints.

    Written as a class, not a generator: a generator-based context manager
    assigns ``__traceback__`` on the error passing through it, which fails for
    immutable exception types and would replace the step's real error.
    """

    def __init__(self) -> None:
        self._undo: list[Any] = []
        self._held: _HeldDetail | None = None

    def __enter__(self) -> None:
        from phlo import telemetry

        if _CAPTURING.get() or not telemetry.enabled():
            return
        root = _project_root()
        root_logger = logging.getLogger()
        handler = _UserLogHandler(root, routed_from=root_logger.getEffectiveLevel())
        users = _user_loggers(root)
        lowered = [logger for logger in users if logger.getEffectiveLevel() > logging.INFO]
        stdout, tee = sys.stdout, _Tee(sys.stdout, "stdout")
        token = _CAPTURING.set(True)
        root_logger.addHandler(handler)
        for logger in lowered:
            logger.setLevel(logging.INFO)
        sys.stdout = tee

        def undo() -> None:
            if sys.stdout is tee:
                sys.stdout = stdout
            tee.finish()
            for logger in lowered:
                logger.setLevel(logging.NOTSET)
            root_logger.removeHandler(handler)
            _CAPTURING.reset(token)

        self._undo.append(undo)
        with contextlib.suppress(Exception):
            holding = _hold_detail(root, root_logger, users)
            if holding is not None:
                self._held, stop = holding
                self._undo.append(stop)

    def __exit__(self, error_type: object, *_: object) -> None:
        while self._undo:
            self._undo.pop()()
        held, self._held = self._held, None
        if held is not None and error_type is not None:
            with contextlib.suppress(Exception):
                held.keep()


def capture_user_output() -> _Capture:
    """Capture the project's log lines and prints for the enclosed step."""
    return _Capture()


def describe_error(error: BaseException) -> dict[str, Any]:
    """What a failed step records about its error: where and what went wrong.

    A library that wraps a temporary failure (dlt's ``PipelineStepFailed``)
    buries it in text that names a new load id each time, so the failure
    itself is recorded as the step's error.
    """
    from phlo.exceptions import temporary_cause

    described = user_error_location(error)
    temporary = temporary_cause(error)
    if temporary is not None and temporary is not error and str(temporary):
        described["error_type"] = type(temporary).__name__
        described["error_message"] = str(temporary)
    return described


def user_error_location(error: BaseException) -> dict[str, Any]:
    """Where in the project's own code an error was raised, if it was.

    Returns ``error_file`` (relative to the project), ``error_line`` and
    ``error_function`` for the innermost project frame, following the chain
    of causes; empty when the error never passed through project code.
    """
    root = _project_root()
    seen: set[int] = set()
    current: BaseException | None = error
    found: dict[str, Any] = {}
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        for frame in reversed(traceback.extract_tb(current.__traceback__)):
            if is_user_path(frame.filename, root):
                found = {
                    "error_file": _relative(frame.filename, root),
                    "error_line": frame.lineno,
                    "error_function": frame.name,
                    "error_type": type(current).__name__,
                }
                break
        # The innermost cause names the line that actually failed.
        current = current.__cause__ or (
            None if current.__suppress_context__ else current.__context__
        )
    return found
