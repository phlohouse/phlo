"""Capture what user code says while a step runs.

Inside a step, three things a project's own code writes become events filed
under the step (and the stage) they were written in:

- ``phlo.log("...")``;
- records from the project's own ``logging`` loggers, from INFO up (phlo and
  library loggers keep the configured level);
- ``print`` output.

Nothing is taken away: lines still reach the console and the orchestrator's
own log capture exactly as before.
"""

from __future__ import annotations

import contextlib
import logging
import sys
import threading
import traceback
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from phlo.config.env import resolve_project_root
from phlo.exceptions import redact_sensitive_text

_CAPTURING: ContextVar[bool] = ContextVar("phlo_user_capture", default=False)
_EMITTING: ContextVar[bool] = ContextVar("phlo_user_capture_emitting", default=False)
_SEVERITY = {"warning": "warn", "fatal": "critical"}
_NOT_USER_PARTS = {"site-packages", "dist-packages", ".venv", "node_modules"}
_MAX_MESSAGE = 4000


def _project_root() -> Path | None:
    try:
        return resolve_project_root()
    except (OSError, ValueError):
        return None


def is_user_path(path: str | None, root: Path | None) -> bool:
    """Whether a source file belongs to the project (not an installed package)."""
    if not path or root is None:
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
    if _CAPTURING.get() and numeric < logger.getEffectiveLevel():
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

    def __enter__(self) -> None:
        from phlo import telemetry

        if _CAPTURING.get() or not telemetry.enabled():
            return
        root = _project_root()
        root_logger = logging.getLogger()
        handler = _UserLogHandler(root, routed_from=root_logger.getEffectiveLevel())
        lowered = [
            logger for logger in _user_loggers(root) if logger.getEffectiveLevel() > logging.INFO
        ]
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

    def __exit__(self, *_: object) -> None:
        while self._undo:
            self._undo.pop()()


def capture_user_output() -> _Capture:
    """Capture the project's log lines and prints for the enclosed step."""
    return _Capture()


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
