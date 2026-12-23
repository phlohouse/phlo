"""Answers that take seconds to work out, kept so that a page does not wait for each one."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Hashable
from time import monotonic


class Kept[V]:
    """The last answer to each question.

    An answer is given as it is while it is ``fresh`` seconds old, and while a
    newer one is worked out behind it until it is ``kept`` seconds old. After
    that, whoever asks waits. A question asked by many at once is worked out once.
    """

    def __init__(self, *, fresh: float, kept: float) -> None:
        self._fresh, self._kept = fresh, kept
        self._answers: dict[Hashable, tuple[float, V]] = {}
        self._working: dict[Hashable, asyncio.Task[V]] = {}

    async def get(self, key: Hashable, work: Callable[[], Awaitable[V]]) -> V:
        """The answer to ``key``, from ``work`` when the one kept is too old."""
        answer = self._answers.get(key)
        age = monotonic() - answer[0] if answer is not None else None
        if answer is not None and age is not None and age < self._fresh:
            return answer[1]
        working = self._working.get(key)
        if working is None or working.done():

            async def run() -> V:
                value = await work()
                # What was asked before `forget` may describe how things were then.
                if self._working.get(key) is asyncio.current_task():
                    self._answers[key] = (monotonic(), value)
                return value

            working = asyncio.create_task(run())
            self._working[key] = working
            # A failure nobody waited for is raised to the next one who waits.
            working.add_done_callback(lambda task: task.cancelled() or task.exception())
        if answer is not None and age is not None and age < self._kept:
            return answer[1]
        return await asyncio.shield(working)

    def forget(self) -> None:
        """Drop every answer."""
        self._answers.clear()
        self._working.clear()
