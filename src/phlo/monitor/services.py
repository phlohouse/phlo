"""The project's services, sampled from the container runtime.

Each sample reads every container of the project (stopped ones too) and,
when the runtime has the :class:`~phlo.infrastructure.container_usage.ContainerUsage`
capability, what each running container uses of the machine (from a kept
running :class:`~phlo.infrastructure.container_usage.UsageStream` when the
runtime has one, so a sample is quick). Two samples
in a row turn the runtime's running totals into rates and show what
changed: a service that went down, came back, turned unhealthy, restarted
or ran out of memory.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from time import monotonic
from typing import Protocol

from phlo.infrastructure.container_activity import ContainerDetail
from phlo.infrastructure.container_usage import (
    ContainerUsage,
    ContainerUsageSample,
    RuntimeCapacity,
    UsageStream,
)
from phlo.monitor.text import parse_time

HISTORY = 60
# CPU above this share of one core for a few samples in a row, after being
# below the calm level, is a spike. One busy sample is just a query or a run.
_SPIKE_PERCENT = 90.0
_CALM_PERCENT = 50.0
_SPIKE_SAMPLES = 3
SORT_KEYS = ("cpu", "memory", "network", "disk", "name")


@dataclass
class ServiceRow:
    """One service as the monitor shows it."""

    service: str
    container: str
    state: str
    health: str | None = None
    restarts: int = 0
    exit_code: int | None = None
    out_of_memory: bool = False
    started_at: str = ""
    finished_at: str = ""
    ports: tuple[str, ...] = ()
    cpu: float | None = None
    memory: int | None = None
    memory_limit: int | None = None
    net_in_rate: float | None = None
    net_out_rate: float | None = None
    disk_read_rate: float | None = None
    disk_write_rate: float | None = None
    cpu_history: deque[float] = field(default_factory=lambda: deque(maxlen=HISTORY))
    memory_history: deque[float] = field(default_factory=lambda: deque(maxlen=HISTORY))

    @property
    def status(self) -> str:
        """``up``, ``starting``, ``unhealthy``, ``done`` (a one-shot that finished) or ``down``."""
        if self.state == "running":
            if self.health == "unhealthy":
                return "unhealthy"
            if self.health == "starting":
                return "starting"
            return "up"
        if self.state in {"restarting", "created"}:
            return "starting"
        if self.state == "exited" and self.exit_code == 0 and not self.out_of_memory:
            return "done"
        return "down"

    @property
    def network_rate(self) -> float | None:
        """Bytes a second in and out."""
        if self.net_in_rate is None or self.net_out_rate is None:
            return None
        return self.net_in_rate + self.net_out_rate

    @property
    def disk_rate(self) -> float | None:
        """Bytes a second read and written."""
        if self.disk_read_rate is None or self.disk_write_rate is None:
            return None
        return self.disk_read_rate + self.disk_write_rate

    @property
    def trouble(self) -> bool:
        """Whether the service needs someone to look at it."""
        return self.status in {"down", "unhealthy"}

    def sort_value(self, key: str) -> float | str:
        """The number (or name) a ranking by ``key`` uses."""
        if key == "name":
            return self.service
        value = {
            "cpu": self.cpu,
            "memory": self.memory,
            "network": self.network_rate,
            "disk": self.disk_rate,
        }[key]
        return -(value or 0.0)


@dataclass(frozen=True)
class ServiceChange:
    """Something a service did between two samples."""

    at: datetime
    service: str
    kind: str
    message: str
    severity: str = "info"


@dataclass
class ServiceSnapshot:
    """One sample of every service."""

    at: datetime
    rows: list[ServiceRow]
    changes: list[ServiceChange]
    available: bool = True
    note: str = ""
    usage_available: bool = True
    # What the runtime does not count for any service: ``network``, ``disk``.
    not_counted: tuple[str, ...] = ()

    @property
    def cpu_total(self) -> float:
        """CPU of every service, as a share of one core."""
        return sum(row.cpu or 0.0 for row in self.rows)

    @property
    def memory_total(self) -> int:
        """Memory every service uses."""
        return sum(row.memory or 0 for row in self.rows)

    @property
    def network_total(self) -> float:
        """Bytes a second every service sends and receives."""
        return sum(row.network_rate or 0.0 for row in self.rows)

    @property
    def disk_total(self) -> float:
        """Bytes a second every service reads and writes."""
        return sum(row.disk_rate or 0.0 for row in self.rows)


class ServiceRuntime(Protocol):
    """What runs the services: a container runtime, or this computer."""

    def project_container_details(self, project_name: str, /) -> list[ContainerDetail]:
        """The present state of every service."""


class ServiceMonitor:
    """Samples a project's services and remembers enough to show change."""

    def __init__(
        self,
        runtime: ServiceRuntime,
        project_name: str,
        *,
        available: Callable[[], tuple[bool, str | None]] | None = None,
        capacity: Callable[[], RuntimeCapacity | None] | None = None,
        clock: Callable[[], float] = monotonic,
        usage_stream: UsageStream | None = None,
    ) -> None:
        self._runtime = runtime
        self._stream = usage_stream
        self._project = project_name
        self._available = available
        self._capacity = capacity
        self.capacity: RuntimeCapacity | None = None
        self._clock = clock
        self._rows: dict[str, ServiceRow] = {}
        self._totals: dict[str, tuple[float, tuple[int | None, ...]]] = {}
        self.cpu_history: deque[float] = deque(maxlen=HISTORY)
        self.memory_history: deque[float] = deque(maxlen=HISTORY)
        self.network_history: deque[float] = deque(maxlen=HISTORY)
        self.disk_history: deque[float] = deque(maxlen=HISTORY)
        self._sampled = False

    def close(self) -> None:
        """Stop the runtime's kept-running stats, if they were started."""
        if self._stream is not None:
            self._stream.close()

    def sample(self, now: datetime | None = None) -> ServiceSnapshot:
        """Read the runtime once."""
        now = now or datetime.now(UTC)
        details = self._runtime.project_container_details(self._project)
        if not details and self._available is not None:
            ok, reason = self._available()
            if not ok:
                return ServiceSnapshot(
                    at=now,
                    rows=[],
                    changes=[],
                    available=False,
                    note=reason or "The container runtime did not answer.",
                )
        if self.capacity is None and self._capacity is not None:
            self.capacity = self._capacity()
        running = [detail.name for detail in details if detail.status == "running"]
        usage: list[ContainerUsageSample] | None = None
        runtime = self._runtime
        usage_available = isinstance(runtime, ContainerUsage)
        if isinstance(runtime, ContainerUsage) and running:
            # The kept-running stats answer at once; a one-off read takes the
            # runtime about two seconds.
            if self._stream is not None:
                self._stream.revive()
            if self._stream is not None and self._stream.alive:
                usage = self._stream.latest(running)
                if usage is not None and len(usage) < len(running):
                    # The stream has nothing fresh for some services (it has
                    # not answered yet, or hangs): read them all now rather
                    # than show old numbers as current.
                    usage = None
            if usage is None:
                usage = runtime.container_usage(running)
        changes: list[ServiceChange] = []
        rows = self._fold(details, {s.container: s for s in usage or []}, now, changes)
        snapshot = ServiceSnapshot(
            at=now,
            rows=rows,
            changes=changes if self._sampled else [],
            usage_available=usage_available,
            not_counted=_not_counted(usage or []),
            note="" if usage_available else "This container runtime cannot report usage.",
        )
        self.cpu_history.append(snapshot.cpu_total)
        self.memory_history.append(float(snapshot.memory_total))
        self.network_history.append(snapshot.network_total)
        self.disk_history.append(snapshot.disk_total)
        self._sampled = True
        return snapshot

    def _fold(
        self,
        details: Iterable[ContainerDetail],
        usage: dict[str, ContainerUsageSample],
        now: datetime,
        changes: list[ServiceChange],
    ) -> list[ServiceRow]:
        moment = self._clock()
        seen: dict[str, ServiceRow] = {}
        for detail in _newest_per_service(details):
            row = self._rows.get(detail.service) or ServiceRow(
                service=detail.service, container=detail.name, state=detail.status
            )
            before = (
                (row.status, row.restarts, row.out_of_memory)
                if detail.service in self._rows
                else None
            )
            row.container = detail.name
            row.state = detail.status
            row.health = detail.health
            row.restarts = detail.restart_count
            row.exit_code = detail.exit_code
            row.out_of_memory = detail.out_of_memory
            row.started_at = detail.started_at
            row.finished_at = detail.finished_at
            row.ports = detail.ports
            row.memory_limit = detail.memory_limit
            sample = usage.get(detail.name)
            self._apply_usage(row, sample, moment)
            if before is not None:
                changes.extend(_changed(row, before, now))
            seen[detail.service] = row
        for name in self._rows.keys() - seen.keys():
            changes.append(
                ServiceChange(now, name, "removed", f"{name} was removed", severity="warning")
            )
        self._rows = seen
        return list(seen.values())

    def _apply_usage(
        self, row: ServiceRow, sample: ContainerUsageSample | None, moment: float
    ) -> None:
        if sample is None:
            row.cpu = None if row.state != "running" else row.cpu
            row.net_in_rate = row.net_out_rate = row.disk_read_rate = row.disk_write_rate = None
            if row.state != "running":
                row.memory = None
                self._totals.pop(row.container, None)
            return
        row.cpu = sample.cpu_percent
        row.memory = sample.memory_bytes
        if sample.memory_limit_bytes and not row.memory_limit:
            row.memory_limit = sample.memory_limit_bytes
        totals = (
            sample.net_rx_bytes,
            sample.net_tx_bytes,
            sample.disk_read_bytes,
            sample.disk_write_bytes,
        )
        last = self._totals.get(row.container)
        if last is not None and moment > last[0]:
            rates = _rates(totals, last[1], moment - last[0])
            if rates is not None:
                row.net_in_rate, row.net_out_rate, row.disk_read_rate, row.disk_write_rate = rates
        self._totals[row.container] = (moment, totals)
        row.cpu_history.append(sample.cpu_percent)
        row.memory_history.append(float(sample.memory_bytes))


def _not_counted(usage: Sequence[ContainerUsageSample]) -> tuple[str, ...]:
    if not usage:
        return ()
    network = any(one.net_rx_bytes is not None for one in usage)
    disk = any(one.disk_read_bytes is not None for one in usage)
    return (*(() if network else ("network",)), *(() if disk else ("disk",)))


def _rates(
    totals: Sequence[int | None], before: Sequence[int | None], seconds: float
) -> list[float | None] | None:
    """How fast each total grew, or None when one went down: the service started again."""
    pairs = [
        None if now is None or then is None else now - then
        for now, then in zip(totals, before, strict=True)
    ]
    if any(grown is not None and grown < 0 for grown in pairs):
        return None
    return [None if grown is None else grown / seconds for grown in pairs]


def _newest_per_service(details: Iterable[ContainerDetail]) -> list[ContainerDetail]:
    """One container per service: a running one, else the one that started last."""
    chosen: dict[str, ContainerDetail] = {}
    for detail in details:
        current = chosen.get(detail.service)
        if current is None or (detail.status == "running", detail.started_at) > (
            current.status == "running",
            current.started_at,
        ):
            chosen[detail.service] = detail
    return sorted(chosen.values(), key=lambda detail: detail.service)


def _changed(row: ServiceRow, before: tuple[str, int, bool], now: datetime) -> list[ServiceChange]:
    status, restarts, out_of_memory = before
    name = row.service
    found: list[ServiceChange] = []
    if row.out_of_memory and not out_of_memory:
        found.append(ServiceChange(now, name, "oom", f"{name} ran out of memory", "error"))
    if row.status != status:
        if row.status == "down":
            code = f" (exit {row.exit_code})" if row.exit_code not in (None, 0) else ""
            found.append(ServiceChange(now, name, "down", f"{name} went down{code}", "error"))
        elif row.status == "unhealthy":
            found.append(ServiceChange(now, name, "unhealthy", f"{name} is unhealthy", "warning"))
        elif row.status == "up" and status in {"down", "unhealthy", "starting"}:
            found.append(ServiceChange(now, name, "up", f"{name} is up", "ok"))
        elif row.status == "done":
            found.append(ServiceChange(now, name, "done", f"{name} finished", "info"))
    if row.restarts > restarts:
        found.append(
            ServiceChange(
                now, name, "restarted", f"{name} restarted ({row.restarts} so far)", "warning"
            )
        )
    if row.cpu is not None and _sustained_spike(list(row.cpu_history)):
        found.append(
            ServiceChange(now, name, "spike", f"{name} CPU has stayed at {row.cpu:.0f}%", "warning")
        )
    return found


def _sustained_spike(history: list[float]) -> bool:
    """True on the sample where CPU has been high for long enough, once per episode."""
    if len(history) < _SPIKE_SAMPLES + 1:
        return False
    recent, before = history[-_SPIKE_SAMPLES:], history[-_SPIKE_SAMPLES - 1]
    if any(value < _SPIKE_PERCENT for value in recent):
        return False
    # The sample before the high run was not high, so this is its first report;
    # a calm level is needed between episodes so a busy service is not repeated.
    earlier = [
        value
        for value in history[:-_SPIKE_SAMPLES]
        if value >= _SPIKE_PERCENT or value < _CALM_PERCENT
    ]
    return before < _SPIKE_PERCENT and (not earlier or earlier[-1] < _CALM_PERCENT)


def uptime(row: ServiceRow, now: datetime | None = None) -> float | None:
    """Seconds since the service's container started, when it runs."""
    started = parse_time(row.started_at)
    if row.state != "running" or started is None:
        return None
    return ((now or datetime.now(UTC)) - started).total_seconds()
