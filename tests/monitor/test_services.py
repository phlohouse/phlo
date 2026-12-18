"""Sampling services: rows, rates, statuses and what changed between samples."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from itertools import count
from typing import Any

import pytest

from phlo.monitor.services import ServiceMonitor, ServiceRow, uptime
from tests.monitor.fakes import FakeRuntime, StateOnlyRuntime, detail

NOW = datetime(2026, 12, 17, 15, 0, tzinfo=UTC)


def _monitor(runtime: Any, **kwargs: Any) -> ServiceMonitor:
    ticks = count(start=100, step=2)
    return ServiceMonitor(runtime, "fresh", clock=lambda: float(next(ticks)), **kwargs)


def test_usage_becomes_rates_after_two_samples() -> None:
    runtime = FakeRuntime([detail("trino"), detail("minio-setup", status="exited")])
    monitor = _monitor(runtime, capacity=runtime.runtime_capacity)
    first = monitor.sample(NOW)
    assert runtime.asked == [["fresh-trino-1"]]
    trino = next(row for row in first.rows if row.service == "trino")
    assert trino.cpu == 10.0 and trino.network_rate is None
    second = monitor.sample(NOW + timedelta(seconds=2))
    trino = next(row for row in second.rows if row.service == "trino")
    assert trino.network_rate == pytest.approx(2000.0)
    assert trino.disk_rate == pytest.approx(4000.0)
    assert list(trino.cpu_history) == [10.0, 10.0]
    assert second.cpu_total == 10.0
    assert second.memory_total == 512 * 1024**2
    assert list(monitor.cpu_history) == [10.0, 10.0]
    assert monitor.capacity is not None and monitor.capacity.cpus == 4
    setup = next(row for row in second.rows if row.service == "minio-setup")
    assert setup.status == "done" and not setup.trouble


@pytest.mark.parametrize(
    ("changes", "status"),
    [
        ({}, "up"),
        ({"health": "unhealthy"}, "unhealthy"),
        ({"health": "starting"}, "starting"),
        ({"status": "restarting"}, "starting"),
        ({"status": "exited", "exit_code": 0}, "done"),
        ({"status": "exited", "exit_code": 137}, "down"),
        ({"status": "exited", "exit_code": 0, "out_of_memory": True}, "down"),
        ({"status": "dead"}, "down"),
    ],
)
def test_status_reads_state_health_and_exit(changes: dict, status: str) -> None:
    row = ServiceRow(
        service="x",
        container="x",
        state=str(changes.get("status", "running")),
        health=changes.get("health"),
        exit_code=changes.get("exit_code"),
        out_of_memory=bool(changes.get("out_of_memory")),
    )
    assert row.status == status


def test_changes_between_samples_are_reported() -> None:
    runtime = FakeRuntime([detail("trino"), detail("nessie"), detail("minio")], cpu=5.0)
    monitor = _monitor(runtime)
    assert monitor.sample(NOW).changes == []
    runtime.details = [
        detail("trino", status="exited", exit_code=137, out_of_memory=True),
        detail("nessie", health="unhealthy", restart_count=2),
    ]
    runtime.cpu = 95.0
    changes = monitor.sample(NOW).changes
    kinds = {(change.service, change.kind) for change in changes}
    assert {("trino", "oom"), ("trino", "down"), ("nessie", "unhealthy")} <= kinds
    assert ("nessie", "restarted") in kinds
    assert ("minio", "removed") in kinds
    runtime.details = [detail("trino"), detail("nessie", restart_count=2)]
    later = {(c.service, c.kind) for c in monitor.sample(NOW).changes}
    assert {("trino", "up"), ("nessie", "up")} <= later


@pytest.mark.parametrize(
    ("cpu", "spikes"),
    [
        ([5, 95, 5, 95, 5], 0),  # busy for one sample at a time: a query, not a spike
        ([5, 95, 95, 95, 95, 95], 1),  # reported once, not on every busy sample
        ([5, 95, 95, 95, 70, 95, 95, 95], 1),  # never calm in between: one episode
        ([5, 95, 95, 95, 10, 95, 95, 95], 2),
    ],
)
def test_a_spike_is_cpu_that_stays_high(cpu: list[float], spikes: int) -> None:
    runtime = FakeRuntime([detail("trino")], cpu=cpu[0])
    monitor = _monitor(runtime)
    monitor.sample(NOW)
    found = []
    for value in cpu[1:]:
        runtime.cpu = value
        found += [c for c in monitor.sample(NOW).changes if c.kind == "spike"]
    assert len(found) == spikes


def test_one_row_per_service_prefers_the_running_container() -> None:
    runtime = FakeRuntime(
        [
            detail("dagster", name="old", status="exited", started_at="2026-12-17T15:00:00Z"),
            detail("dagster", name="new", started_at="2026-12-17T14:00:00Z"),
        ]
    )
    rows = _monitor(runtime).sample(NOW).rows
    assert [(row.service, row.container) for row in rows] == [("dagster", "new")]


def test_a_runtime_that_does_not_answer_says_so() -> None:
    runtime = FakeRuntime([])
    snapshot = _monitor(runtime, available=lambda: (False, "Docker is not running.")).sample(NOW)
    assert not snapshot.available
    assert snapshot.note == "Docker is not running."
    empty = _monitor(runtime, available=lambda: (True, None)).sample(NOW)
    assert empty.available and empty.rows == []


def test_a_runtime_without_usage_says_so_and_keeps_state() -> None:
    snapshot = _monitor(StateOnlyRuntime([detail("trino")])).sample(NOW)
    assert not snapshot.usage_available
    assert "cannot report usage" in snapshot.note
    assert snapshot.rows[0].cpu is None and snapshot.rows[0].status == "up"


def test_a_stopped_service_loses_its_usage() -> None:
    runtime = FakeRuntime([detail("trino")])
    monitor = _monitor(runtime)
    monitor.sample(NOW)
    runtime.details = [detail("trino", status="exited", exit_code=1)]
    row = monitor.sample(NOW).rows[0]
    assert row.cpu is None and row.memory is None and row.network_rate is None


def test_sort_values_and_uptime() -> None:
    row = ServiceRow(service="trino", container="c", state="running", cpu=12.0, memory=5)
    assert row.sort_value("name") == "trino"
    assert row.sort_value("cpu") == -12.0
    assert row.sort_value("disk") == 0.0
    row.started_at = "2026-12-17T14:00:00.123456789Z"
    assert uptime(row, NOW) == pytest.approx(3600 - 0.123456, abs=1e-3)
    row.state = "exited"
    assert uptime(row, NOW) is None


class _Stream:
    """A kept-running stats stream with a fixed answer."""

    def __init__(self, alive: bool = True, fresh: int | None = None) -> None:
        self.alive = alive
        self.closed = False
        self.revived = False
        self.fresh = fresh  # how many containers have a fresh reading; all when None

    def latest(self, containers: list[str]) -> list[Any]:
        from phlo.infrastructure.container_usage import ContainerUsageSample

        named = containers if self.fresh is None else containers[: self.fresh]
        return [ContainerUsageSample(name, 42.0, 1024, None, 0, 0, 0, 0) for name in named]

    def revive(self) -> None:
        self.revived = True

    def close(self) -> None:
        self.closed = True


def test_a_kept_running_stats_stream_answers_instead_of_a_one_off_read() -> None:
    runtime = FakeRuntime([detail("trino")])
    stream = _Stream()
    monitor = _monitor(runtime, usage_stream=stream)

    [row] = monitor.sample(NOW).rows

    assert row.cpu == 42.0 and runtime.asked == []
    monitor.close()
    assert stream.closed


def test_a_stopped_stream_falls_back_to_a_one_off_read() -> None:
    runtime = FakeRuntime([detail("trino")])
    stream = _Stream(alive=False)
    monitor = _monitor(runtime, usage_stream=stream)

    [row] = monitor.sample(NOW).rows

    assert row.cpu == 10.0 and runtime.asked == [["fresh-trino-1"]]
    assert stream.revived, "a stopped stream is asked to start again"


def test_a_stream_with_nothing_fresh_falls_back_to_a_one_off_read() -> None:
    runtime = FakeRuntime([detail("trino")])
    monitor = _monitor(runtime, usage_stream=_Stream(fresh=0))

    [row] = monitor.sample(NOW).rows

    assert row.cpu == 10.0 and runtime.asked == [["fresh-trino-1"]]
