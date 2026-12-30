"""Run project code so that it can be stopped: at its time limit, or with its launch.

Each call gets a thread of its own. Python cannot kill a thread, but it can
raise an error inside one, which stops Python code at once. Code blocked in a
call that does not return is given :data:`GRACE_SECONDS` and then left behind
for the process exit to end.
"""

from __future__ import annotations

import contextvars
import ctypes
import re
import threading
import time
from typing import TYPE_CHECKING, Any

from phlo.exceptions import redact_sensitive_text

if TYPE_CHECKING:
    from collections.abc import Callable

GRACE_SECONDS = 10.0


# Colour codes in the output of a tool, such as dbt's, that became an error message.
_COLOUR = re.compile(r"\x1b\[[0-9;]*m")


class Interrupted(BaseException):
    """Raised inside project code to stop it (no ``except Exception`` swallows it)."""


class StepFailed(RuntimeError):
    """A step's failure, in words, and whether trying again could help.

    DBOS stores a step's error, so the project's own exception (which may hold
    anything) stays in the process and only its text is kept.
    """

    def __init__(self, message: str, retryable: bool = True) -> None:
        message = redact_sensitive_text(_COLOUR.sub("", message)).strip()
        # Bytes that no database stores: PostgreSQL refuses NUL, and halves of a
        # character come from file names and tools that do not write UTF-8.
        message = message.replace("\0", "").encode("utf-8", "replace").decode("utf-8")
        super().__init__(message, retryable)
        self.message = message
        self.retryable = retryable
        # What assets that failed had reported: writes that happened, and check results.
        self.reported: list[dict[str, Any]] = []

    def __str__(self) -> str:
        return self.message


class GroupFailed(StepFailed):
    """Some of a provider group's assets failed; the others were built or left out."""

    # Set after creation: DBOS restores an error from its two arguments and attributes.
    built: list[dict[str, Any]]
    failed: dict[str, str]

    @classmethod
    def of(cls, message: str, built: list[dict[str, Any]], failed: dict[str, str]) -> GroupFailed:
        """The failure of a group that built ``built``, with each failed asset's reason."""
        error = cls(message)
        error.built, error.failed = built, failed
        return error


class TimeLimitExceeded(StepFailed):
    """The project's code ran longer than the asset allows."""


class LaunchStopped(StepFailed):
    """The launch around the project's code was stopped."""


class _CallThread(threading.Thread):
    """A thread running project code, and why it was stopped, if it was."""

    stopped_because: StepFailed | None = None


def stoppable(work: Callable[[], Any]) -> Any:
    """Run ``work``; when the call around it is stopped, fail with the reason."""
    try:
        return work()
    except Interrupted:
        raise _why_stopped(threading.current_thread()) from None


def _why_stopped(thread: threading.Thread) -> StepFailed:
    return getattr(thread, "stopped_because", None) or LaunchStopped("its launch was stopped")


def _interrupt(thread: _CallThread, reason: StepFailed) -> None:
    thread.stopped_because = reason
    if thread.ident is None or not thread.is_alive():
        return
    ident = ctypes.c_ulong(thread.ident)
    hit = ctypes.pythonapi.PyThreadState_SetAsyncExc(ident, ctypes.py_object(Interrupted))
    if hit > 1:  # never expected: undo rather than interrupt other threads
        ctypes.pythonapi.PyThreadState_SetAsyncExc(ident, None)


class Poll:
    """One look at a watched source, on a thread of its own so that a slow one delays nothing."""

    def __init__(self, look: Callable[[], str | None], *, name: str) -> None:
        self.change: str | None = None
        self.error: BaseException | None = None
        self.began = time.monotonic()

        def target() -> None:
            try:
                self.change = look()
            except BaseException as error:  # noqa: BLE001  # reason: whoever asked reads it
                self.error = error

        self._thread = _CallThread(target=target, name=name, daemon=True)
        self._thread.start()

    def done(self) -> bool:
        """Whether the look has ended, with a change, without one or with an error."""
        return not self._thread.is_alive()

    def abandon(self) -> None:
        """Stop the look, or leave it behind when it is blocked in a call that does not return."""
        _interrupt(self._thread, LaunchStopped("it took too long"))


class Calls:
    """The project calls of one launch."""

    def __init__(self) -> None:
        self._running: set[_CallThread] = set()
        self._guard = threading.Lock()
        self.stopping = threading.Event()

    def park(self) -> None:
        """Wait for the process to exit, once the launch is stopping.

        A pipeline that raised instead would be recorded as failed; one that
        never returns stays unfinished, which is what lets it resume.
        """
        while True:
            time.sleep(3600)

    def run(self, call: Callable[[], Any], *, name: str, limit: float | None = None) -> Any:
        """Run ``call`` and return its result, stopping it after ``limit`` seconds."""
        result: dict[str, Any] = {}
        context = contextvars.copy_context()

        def target() -> None:
            try:
                try:
                    result["value"] = context.run(call)
                except BaseException as error:  # noqa: BLE001  # reason: raised again by the caller
                    result["error"] = error
            except Interrupted:  # the interrupt landed just after the call ended
                pass

        thread = _CallThread(target=target, name=name, daemon=True)
        with self._guard:
            stopping = self.stopping.is_set()
            if not stopping:
                thread.start()
                self._running.add(thread)
        if stopping:
            self.park()
        try:
            thread.join(limit)
            overran = thread.is_alive()
            if overran:
                _interrupt(
                    thread,
                    TimeLimitExceeded(f"it ran longer than its limit of {limit:g} seconds"),
                )
                thread.join(GRACE_SECONDS)
            if "value" in result:
                return result["value"]
            if self.stopping.is_set():
                self.park()
            if thread.is_alive():
                raise TimeLimitExceeded(
                    f"it ran longer than its limit of {limit:g} seconds and could not be "
                    "stopped, so it is not tried again",
                    retryable=False,
                )
            error = result.get("error")
            if error is None or isinstance(error, Interrupted):
                # Stopped outside the project's code, between it and phlo's.
                raise _why_stopped(thread)
            raise error
        finally:
            with self._guard:
                self._running.discard(thread)

    def stop(self) -> None:
        """Interrupt every running call and wait for them, up to the grace period."""
        with self._guard:
            self.stopping.set()
            running = list(self._running)
        for thread in running:
            _interrupt(thread, LaunchStopped("its launch was stopped"))
        deadline = time.monotonic() + GRACE_SECONDS
        for thread in running:
            thread.join(max(0.0, deadline - time.monotonic()))
