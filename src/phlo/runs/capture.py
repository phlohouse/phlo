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
from collections.abc import Callable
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
# The step the current code belongs to. Steps of one process may run side by
# side on threads, so what they write is told apart by context.
_STEP: ContextVar[_Step | None] = ContextVar("phlo_user_capture_step", default=None)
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


class _Step:
    """What one step's code wrote: an unfinished printed line and held detail."""

    def __init__(self, keeps_detail: bool) -> None:
        self.keeps_detail = keeps_detail
        self.held: deque[dict[str, Any]] = deque(maxlen=HELD_LINES)
        self.seen = 0
        self._line = ""
        self._lock = threading.Lock()

    def printed(self, text: str, stream: str) -> None:
        """Emit the lines ``text`` finishes, keeping an unfinished one."""
        with self._lock:
            *lines, self._line = (self._line + text).split("\n")
        self._emit_lines(lines, stream)

    def finish(self, stream: str) -> None:
        """Emit a last line that never got its newline."""
        with self._lock:
            rest, self._line = self._line, ""
        self._emit_lines([rest], stream)

    def _emit_lines(self, lines: list[str], stream: str) -> None:
        for line in lines:
            if line.strip():
                with contextlib.suppress(Exception):
                    _emit(line.rstrip(), level="info", stream=stream)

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


class _HeldDetail(logging.Handler):
    """Hold the records nothing else keeps, until their step is known to have failed."""

    def __init__(self, root: Path | None, routed_from: int) -> None:
        super().__init__(level=logging.DEBUG)
        self._root = root
        self._routed_from = routed_from

    def emit(self, record: logging.LogRecord) -> None:
        """Keep a record that is below every level that is already recorded."""
        step = _current_step()
        if step is None or not step.keeps_detail:
            return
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
            step.seen += 1
            step.held.append(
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


class _Tee:
    """Pass writes through to the real stream and give each step its own lines."""

    def __init__(self, stream: Any, name: str) -> None:
        self._stream = stream
        self._name = name

    def write(self, text: str) -> int:
        """Write through, then emit whole lines."""
        written = self._stream.write(text)
        step = _current_step()
        if step is not None and isinstance(text, str) and not _EMITTING.get():
            step.printed(text, self._name)
        return written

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


class _Listening:
    """The process-wide part of capturing: loggers, handlers and standard output.

    Put in place when the first step starts and taken away when the last one
    ends, however the steps in between overlap.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._steps: list[_Step] = []
        self._undo: list[Callable[[], None]] = []
        self._routed_from = logging.WARNING

    def only_step(self) -> _Step | None:
        """The running step, when there is just one."""
        steps = self._steps
        return steps[0] if len(steps) == 1 else None

    def start(self, step: _Step) -> int:
        """Begin listening for ``step``; return the level log records are normally kept from."""
        with self._lock:
            root = _project_root()
            if not self._steps:
                self._routed_from = logging.getLogger().getEffectiveLevel()
                self._attach(root)
            self._steps.append(step)
            # Also for a later step: its project modules may have loggers of their own.
            with contextlib.suppress(Exception):
                self._lower(root, detail=step.keeps_detail)
            return self._routed_from

    def stop(self, step: _Step) -> None:
        """End listening for ``step``."""
        with self._lock:
            self._steps.remove(step)
            if not self._steps:
                while self._undo:
                    self._undo.pop()()

    def _attach(self, root: Path | None) -> None:
        root_logger = logging.getLogger()
        # The lowered loggers pass their records on to the root logger's handlers.
        # Any of those with no level of its own is pinned to the configured one,
        # so nothing more reaches the console or a file.
        pinned = [(h, h.level) for h in root_logger.handlers if h.level < self._routed_from]
        for existing, _level in pinned:
            existing.setLevel(self._routed_from)
        handlers = [
            _UserLogHandler(root, routed_from=self._routed_from),
            _HeldDetail(root, self._routed_from),
        ]
        for handler in handlers:
            root_logger.addHandler(handler)
        stdout, tee = sys.stdout, _Tee(sys.stdout, "stdout")
        sys.stdout = tee

        def undo() -> None:
            if sys.stdout is tee:
                sys.stdout = stdout
            for handler in handlers:
                root_logger.removeHandler(handler)
            for existing, level in pinned:
                existing.setLevel(level)

        self._undo.append(undo)

    def _lower(self, root: Path | None, *, detail: bool) -> None:
        users = _user_loggers(root)
        wanted = [(logger, logging.INFO) for logger in users]
        if detail:
            wanted = [(logger, logging.DEBUG) for logger in _detail_loggers(users)]
        lowered = [
            (logger, logger.level, level)
            for logger, level in wanted
            if logger.getEffectiveLevel() > level
        ]
        for logger, _before, level in lowered:
            logger.setLevel(level)

        def undo() -> None:
            for logger, before, _level in reversed(lowered):
                logger.setLevel(before)

        self._undo.append(undo)


_LISTENING = _Listening()


def _current_step() -> _Step | None:
    """The step the calling code belongs to.

    A thread the project started itself carries no context; what it writes
    belongs to the running step when there is only one.
    """
    return _STEP.get() or _LISTENING.only_step()


class _Capture:
    """Context manager that captures the project's log lines and prints.

    Written as a class, not a generator: a generator-based context manager
    assigns ``__traceback__`` on the error passing through it, which fails for
    immutable exception types and would replace the step's real error.
    """

    def __init__(self) -> None:
        self._step: _Step | None = None
        self._tokens: list[tuple[ContextVar[Any], Any]] = []

    def __enter__(self) -> None:
        from phlo import telemetry

        if _CAPTURING.get() or not telemetry.enabled():
            return
        step = _Step(keeps_detail=telemetry.keeps_debug_on_failure())
        routed_from = _LISTENING.start(step)
        self._step = step
        self._tokens = [(_STEP, _STEP.set(step)), (_CAPTURING, _CAPTURING.set(True))]
        if step.keeps_detail:
            self._tokens.append((_ROUTED_FROM, _ROUTED_FROM.set(routed_from)))

    def __exit__(self, error_type: object, *_: object) -> None:
        step, self._step = self._step, None
        if step is None:
            return
        step.finish("stdout")
        while self._tokens:
            variable, token = self._tokens.pop()
            variable.reset(token)
        _LISTENING.stop(step)
        if error_type is not None:
            with contextlib.suppress(Exception):
                step.keep()


def capture_user_output() -> _Capture:
    """Capture the project's log lines and prints for the enclosed step."""
    return _Capture()


def describe_error(error: BaseException) -> dict[str, Any]:
    """What a failed step records about its error: where and what went wrong.

    A library that wraps a failure (dlt's ``PipelineStepFailed``) buries it in
    text that names a new load id each time, so the failure itself is recorded
    as the step's error: a temporary one, else the one the project's code raised.
    """
    from phlo.exceptions import temporary_cause

    described, own = _own_error(error)
    cause = temporary_cause(error) or own
    if cause is not None and cause is not error and str(cause):
        described["error_type"] = type(cause).__name__
        described["error_message"] = str(cause)
    return described


def user_error_location(error: BaseException) -> dict[str, Any]:
    """Where in the project's own code an error was raised, if it was.

    Returns ``error_file`` (relative to the project), ``error_line`` and
    ``error_function`` for the innermost project frame, following the chain
    of causes; empty when the error never passed through project code.
    """
    return _own_error(error)[0]


def _own_error(error: BaseException) -> tuple[dict[str, Any], BaseException | None]:
    """Where the project's code raised an error, and the innermost one that passed there."""
    root = _project_root()
    seen: set[int] = set()
    current: BaseException | None = error
    found: dict[str, Any] = {}
    own: BaseException | None = None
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
                own = current
                break
        # The innermost cause names the line that actually failed. dlt keeps it on
        # ``exception`` and phlo's own errors on ``cause``, chained or not.
        wrapped = getattr(current, "exception", None) or getattr(current, "cause", None)
        current = (
            wrapped
            if isinstance(wrapped, BaseException)
            else current.__cause__
            or (None if current.__suppress_context__ else current.__context__)
        )
    return found, own
