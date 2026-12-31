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
from collections.abc import Callable, Collection, Generator
from contextlib import contextmanager
from typing import Any

from phlo.exceptions import redact_sensitive_text

GRACE_SECONDS = 10.0
# How long a failure waits for the launch to say whether a stop signal came.
VERDICT_SECONDS = 2.0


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
    # Whether the call failed by itself, which leaves nothing to interrupt.
    failed = False
    # How long it waited for something that is not its own, and since when it does.
    waited = 0.0
    waits_since: float | None = None

    def __init__(self, calls: Calls | None = None, **options: Any) -> None:
        super().__init__(**options)
        self.calls = calls


def stoppable(work: Callable[[], Any]) -> Any:
    """Run ``work``; when the call around it is stopped, fail with the reason.

    Whatever fails while the launch is ending counts as stopped too, see
    :meth:`Calls.ending`.
    """
    thread = threading.current_thread()
    try:
        return work()
    except Interrupted:
        raise _why_stopped(thread) from None
    except Exception:
        if isinstance(thread, _CallThread) and thread.calls is not None:
            thread.failed = True
            if thread.calls.ended_by_signal():
                raise _why_stopped(thread) from None
        raise


def _why_stopped(thread: threading.Thread) -> StepFailed:
    return getattr(thread, "stopped_because", None) or LaunchStopped("its launch was stopped")


@contextmanager
def not_counted() -> Generator[None]:
    """Leave the time that the block takes out of the running call's time limit."""
    thread = threading.current_thread()
    if not isinstance(thread, _CallThread):
        yield
        return
    since = thread.waits_since = time.monotonic()
    try:
        yield
    finally:
        thread.waited += time.monotonic() - since
        thread.waits_since = None


def _join(thread: _CallThread, limit: float | None) -> None:
    """Wait for the call to end, or until it has worked for ``limit`` seconds."""
    if limit is None:
        thread.join()
        return
    began = time.monotonic()
    while thread.is_alive():
        if thread.waits_since is not None:
            thread.join(0.2)
            continue
        left = limit + thread.waited - (time.monotonic() - began)
        if left <= 0:
            return
        thread.join(left)


def _interrupt(thread: _CallThread, reason: StepFailed) -> None:
    thread.stopped_because = reason
    if thread.ident is None or not thread.is_alive() or thread.failed:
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
            except BaseException as error:  # reason: whoever asked reads it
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
    """The project calls of one launch.

    ``signals`` are the stop signals that this process has had, as they come in.
    """

    def __init__(self, signals: Collection[int] = ()) -> None:
        self._signals = signals
        self._running: set[_CallThread] = set()
        self._guard = threading.Lock()
        self._asking: list[threading.Event] = []
        self._watched = False
        self._news = threading.Event()
        self.stopping = threading.Event()

    def ending(self) -> bool:
        """Whether the launch is stopping, or is about to because a signal came.

        Ctrl-C in a terminal reaches the tools that the project's code runs too. One
        that dies of it fails its call before the launch gets round to stopping.
        """
        return self.stopping.is_set() or bool(self._signals)

    def ended_by_signal(self) -> bool:
        """Whether a call that just failed did so while the launch was ending.

        Python handles signals in the main thread only, and on a busy machine a tool
        can die and its call fail before that thread gets to run. So the call waits
        until the main thread has looked, see :meth:`watch`.
        """
        if self.ending():
            return True
        looked = threading.Event()
        with self._guard:
            if not self._watched:
                return self.ending()
            self._asking.append(looked)
        self._news.set()
        looked.wait(VERDICT_SECONDS)
        return self.ending()

    def will_watch(self) -> None:
        """Say that :meth:`watch` is about to run, so that calls failing before then wait for it."""
        with self._guard:
            self._watched = True

    def watch(self, ended: threading.Event, look: Callable[[], None], *, every: float) -> None:
        """Until ``ended``, call ``look`` every so often and tell failed calls to go on.

        Runs in the thread that handles signals: once it is here, a signal that came
        before a call failed has been noted. Set ``ended`` through :meth:`end`.
        """
        self.will_watch()
        try:
            while not ended.is_set():
                self._news.wait(every)
                self._news.clear()
                self._answer()
                if not ended.is_set():
                    look()
        finally:
            with self._guard:
                self._watched = False
            self._answer()

    def end(self, ended: threading.Event) -> None:
        """Set ``ended`` and let :meth:`watch` see it at once."""
        ended.set()
        self._news.set()

    def _answer(self) -> None:
        with self._guard:
            asking, self._asking = self._asking, []
        for looked in asking:
            looked.set()

    def pause(self, seconds: float = 0.0) -> None:
        """Wait a moment, and for good once the launch is stopping.

        A thread that runs project code never waits for good: it is interrupted instead.
        """
        if self.stopping.is_set() and not isinstance(threading.current_thread(), _CallThread):
            self.park()
        time.sleep(seconds)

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
                except BaseException as error:  # reason: raised again by the caller
                    result["error"] = error
            except Interrupted:  # the interrupt landed just after the call ended
                pass

        thread = _CallThread(self, target=target, name=name, daemon=True)
        with self._guard:
            stopping = self.ending()
            if not stopping:
                thread.start()
                self._running.add(thread)
        if stopping:
            self.park()
        try:
            _join(thread, limit)
            overran = thread.is_alive()
            if overran:
                _interrupt(
                    thread,
                    TimeLimitExceeded(f"it ran longer than its limit of {limit:g} seconds"),
                )
                thread.join(GRACE_SECONDS)
            if "value" in result:
                return result["value"]
            if self.ending():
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
        self._answer()
        for thread in running:
            _interrupt(thread, LaunchStopped("its launch was stopped"))
        deadline = time.monotonic() + GRACE_SECONDS
        for thread in running:
            thread.join(max(0.0, deadline - time.monotonic()))
