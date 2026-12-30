"""Deliver events to remote drains on their own thread.

The observe runtime hands each batch of events to its drains one after the
other, on one delivery thread. A remote drain (the observer's HTTP endpoint,
say) that cannot be reached retries with back-off and timeouts for tens of
seconds, and every drain after it waits: the run journal and the terminal
view received nothing while it did. A short run then ended before its steps
were delivered anywhere, so ``phlo logs --run`` said no steps were recorded.

:class:`DetachedDrain` stands in for a remote drain in the runtime's drain
list. It takes each batch at once and delivers it to the real drain on a
thread of its own, through the runtime's own delivery rules, so failed
critical events are still spooled and the spool is still replayed. Local
drains never wait on the network.
"""

from __future__ import annotations

import contextlib
import threading
import time
from collections import deque
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Sequence

# Events held for a remote drain that is behind. Past this the oldest are
# given up (critical ones go to the spool), so an unreachable observer can
# never grow the process without bound.
MAX_PENDING_EVENTS = 10_000
# How long ``close`` waits for held events to reach the remote drain. The
# process is ending; critical events still held after this are spooled.
CLOSE_WAIT_SECONDS = 2.0


class DetachedDrain:
    """A remote drain delivered from its own thread.

    ``is_remote`` is False: the runtime must not spool for it or replay
    through it, because this wrapper does both for the drain it holds.
    """

    is_remote = False

    def __init__(self, drain: Any, delivery: Any, *, critical: Any = None) -> None:
        self.drain = drain
        self.name = str(getattr(drain, "name", type(drain).__name__))
        self._delivery = delivery
        self._critical = critical
        self._pending: deque[Any] = deque()
        self._condition = threading.Condition()
        self._busy = False
        self._closed = False
        self._thread = threading.Thread(
            target=self._run, name=f"phlo-observe-{self.name}", daemon=True
        )
        self._thread.start()

    # -- Drain protocol --------------------------------------------------------

    def emit_batch(self, events: Sequence[Any]) -> None:
        """Hold the batch for the remote drain and return at once."""
        if not events:
            return
        overflow: list[Any] = []
        with self._condition:
            if self._closed:
                overflow = list(events)
            else:
                self._pending.extend(events)
                while len(self._pending) > MAX_PENDING_EVENTS:
                    overflow.append(self._pending.popleft())
                self._condition.notify_all()
        self._give_up(overflow)

    def emit_raw(self, payloads: Sequence[bytes]) -> None:
        """Pass pre-serialized events straight through (spool replay)."""
        self.drain.emit_raw(payloads)

    def flush(self) -> None:
        """Flush the remote drain's own buffers; never waits on the network."""
        return

    def close(self) -> None:
        """Deliver what is held for a short while, spool the rest, close."""
        deadline = time.monotonic() + CLOSE_WAIT_SECONDS
        with self._condition:
            self._closed = True
            self._condition.notify_all()
            while (self._pending or self._busy) and time.monotonic() < deadline:
                self._condition.wait(max(0.0, deadline - time.monotonic()))
            left = list(self._pending)
            self._pending.clear()
        self._give_up(left)
        if not self._busy:
            with contextlib.suppress(Exception):
                self.drain.close()

    # -- delivery thread -------------------------------------------------------

    def _run(self) -> None:
        while True:
            with self._condition:
                while not self._pending and not self._closed:
                    self._condition.wait(timeout=1.0)
                    if not self._pending:
                        break
                if not self._pending:
                    if self._closed:
                        return
                    batch: list[Any] = []
                else:
                    batch = list(self._pending)
                    self._pending.clear()
                    self._busy = True
            try:
                if batch:
                    self._delivery.deliver(batch)
                    with contextlib.suppress(Exception):
                        self.drain.flush()
                self._delivery.maybe_replay()
            except Exception:  # noqa: BLE001  # reason: the delivery thread must outlive any failure
                pass
            finally:
                with self._condition:
                    self._busy = False
                    self._condition.notify_all()

    def _give_up(self, events: list[Any]) -> None:
        """Events the remote drain will not get: spool the critical ones."""
        for event in events:
            if self._critical is not None and getattr(event, "delivery", None) == self._critical:
                with contextlib.suppress(Exception):
                    self._delivery.spool_event(event, self.drain)


def detach_remote_drains(runtime: Any) -> int:
    """Move each remote drain of an observe runtime onto its own thread.

    Returns how many drains were moved. A runtime without the expected shape
    (an older or newer SDK) is left exactly as it was.
    """
    drains = getattr(runtime, "drains", None)
    if not isinstance(drains, list):
        return 0
    try:
        from observe_core.backends import DrainDelivery
        from observe_core.models import Delivery
    except Exception:  # noqa: BLE001  # reason: an SDK without these keeps its own delivery
        return 0
    settings = getattr(runtime, "settings", None)
    moved = 0
    for index, drain in enumerate(list(drains)):
        if isinstance(drain, DetachedDrain) or not getattr(drain, "is_remote", False):
            continue
        try:
            delivery = DrainDelivery(
                [drain],
                runtime.stats,
                getattr(runtime, "spool", None),
                replay_interval_s=float(getattr(settings, "spool_replay_interval_s", 30.0)),
            )
        except Exception:  # noqa: BLE001  # reason: keep the drain as the SDK built it
            continue
        drains[index] = DetachedDrain(drain, delivery, critical=Delivery.CRITICAL)
        moved += 1
    return moved
