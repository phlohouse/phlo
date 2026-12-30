"""Make pyiceberg's shared worker pool safe for concurrent commits in one process.

pyiceberg runs manifest work on one process-wide ``ThreadPoolExecutor``
(``pyiceberg.utils.concurrent.ExecutorFactory``) and some of those tasks
submit more tasks to the same pool and wait for them (a delete or overwrite
commit writes each manifest in a task that reads entries in nested tasks).
With several tables committing at once, as when phlo runs a run's steps on
threads, every worker can end up waiting on a nested task that no free worker
will ever pick up, and the process hangs.

:func:`install` replaces that pool with one that runs a task submitted from
one of its own workers in the submitting thread instead of queueing it. The
nested work still happens, in the same order; it just can never wait for pool
capacity, so the pool cannot deadlock however many commits run at once.
"""

from __future__ import annotations

import os
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from collections.abc import Callable

_installed = False
_lock = threading.Lock()


class InlineNestedThreadPool(ThreadPoolExecutor):
    """A thread pool that runs work submitted by its own workers inline."""

    def __init__(self, max_workers: int | None = None) -> None:
        self._local = threading.local()
        super().__init__(
            max_workers=max_workers, thread_name_prefix="pyiceberg", initializer=self._mark_worker
        )

    def _mark_worker(self) -> None:
        self._local.worker = True

    def submit(self, fn: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Future[Any]:
        if getattr(self._local, "worker", False):
            future: Future[Any] = Future()
            try:
                future.set_result(fn(*args, **kwargs))
            except BaseException as error:  # noqa: BLE001  # reason: delivered through the future
                future.set_exception(error)
            return future
        return super().submit(fn, *args, **kwargs)


def install() -> None:
    """Use :class:`InlineNestedThreadPool` as pyiceberg's shared pool (idempotent)."""
    global _installed
    with _lock:
        if _installed:
            return
        from pyiceberg.utils.concurrent import ExecutorFactory

        def get_or_create() -> Any:
            if ExecutorFactory._instance_pid != os.getpid():
                ExecutorFactory._instance_pid = os.getpid()
                ExecutorFactory._instance = None
            if ExecutorFactory._instance is None:
                ExecutorFactory._instance = InlineNestedThreadPool(ExecutorFactory.max_workers())
            return ExecutorFactory._instance

        cast(Any, ExecutorFactory).get_or_create = staticmethod(get_or_create)
        _installed = True
