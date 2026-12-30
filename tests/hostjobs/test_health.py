"""How full the computer is, and the machine of the containers when that is another one."""

from __future__ import annotations

import subprocess
from collections import namedtuple
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import TYPE_CHECKING

import psutil
import pytest

from phlo.hostjobs import health, usage
from phlo.infrastructure.container_activity import ContainerDetail
from phlo.infrastructure.container_machine import MachineReading
from phlo.infrastructure.container_usage import RuntimeCapacity

if TYPE_CHECKING:
    from pathlib import Path

GB = 1024**3
Times = namedtuple("Times", "user system idle")


def _container(name: str, status: str = "running") -> ContainerDetail:
    return ContainerDetail(
        service=name,
        name=name,
        container_id=name,
        hostname=name,
        status=status,
        started_at="",
        finished_at="",
        exit_code=None,
        out_of_memory=False,
        restart_count=0,
        memory_limit=None,
    )


class Runtime:
    """Containers of which only some can be asked."""

    def __init__(self) -> None:
        self.details = [_container("gone", "exited"), _container("trino"), _container("postgres")]
        self.answers: dict[str, MachineReading] = {}
        self.asked: list[str] = []
        self.capacity: RuntimeCapacity | None = None

    def project_container_details(self, _project: str) -> list[ContainerDetail]:
        return self.details

    def runtime_capacity(self) -> RuntimeCapacity | None:
        return self.capacity

    def project_events(self, *_a, **_k): ...
    def container_output(self, *_a, **_k): ...
    def watch_events_command(self): ...
    def container_usage(self, _containers): ...


SEEN = MachineReading(
    boot_id="here",
    cores=2,
    memory_total=8 * GB,
    memory_available=GB // 2,
    ticks=1000,
    idle_ticks=900,
    disk_total=60 * GB,
    disk_free=GB,
)


@pytest.fixture()
def runtime(monkeypatch: pytest.MonkeyPatch) -> Runtime:
    """A computer with 16 GB and a disk of 500 GB, whose own start is called ``here``."""
    runtime = Runtime()

    def read(_backend: object, name: str) -> MachineReading | None:
        runtime.asked.append(name)
        return runtime.answers.get(name)

    monkeypatch.setattr(health, "runs_without_containers", lambda _root: False)
    monkeypatch.setattr(health, "select_project_container_backend", lambda: runtime)
    monkeypatch.setattr(health, "get_project_name", lambda: "shop")
    monkeypatch.setattr(health, "read_machine", read)
    monkeypatch.setattr(health, "own_boot_id", lambda: "here")
    monkeypatch.setattr(
        psutil,
        "virtual_memory",
        lambda: SimpleNamespace(total=16 * GB, available=10 * GB),
    )
    monkeypatch.setattr(psutil, "cpu_count", lambda: 8)
    monkeypatch.setattr(psutil, "cpu_times", lambda: Times(10.0, 10.0, 80.0))
    monkeypatch.setattr(health.shutil, "disk_usage", lambda _path: (500 * GB, 200 * GB, 300 * GB))
    return runtime


@pytest.mark.parametrize(
    ("free", "total", "mark"),
    [
        (300, 500, "ok"),
        (40, 500, "warn"),
        (9, 500, "bad"),
        # A twentieth of a very large disk is still plenty.
        (200, 4000, "ok"),
        # A small disk goes by its share.
        (3, 20, "ok"),
        (1, 20, "warn"),
        (0, 20, "bad"),
    ],
)
def test_when_a_disk_is_getting_full(free: int, total: int, mark: str) -> None:
    assert health.disk_mark(free * GB, total * GB) == mark


def test_without_containers_there_is_one_machine(
    tmp_path: Path, runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(health, "runs_without_containers", lambda _root: True)
    machines = health.Machines(tmp_path)
    [first] = machines.read()
    assert (first.id, first.cores, first.mark) == ("computer", 8, "ok")
    assert (first.memory.used_bytes, first.memory.mark) == (6 * GB, "ok")
    assert [(disk.id, disk.free_bytes) for disk in first.disks] == [("project", 300 * GB)]
    assert first.processor.percent is None

    monkeypatch.setattr(psutil, "cpu_times", lambda: Times(12.0, 11.0, 81.0))
    [second] = machines.read()
    assert (second.processor.percent, second.mark) == (75.0, "ok")
    assert runtime.asked == []


def test_a_puddle_with_a_tool_in_a_container_shows_their_machine_too(
    tmp_path: Path, runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(health, "runs_without_containers", lambda _root: True)
    monkeypatch.setattr(health.beside_processes, "rendered", lambda _root: {"pgweb": {}})
    runtime.answers = {"trino": replace(SEEN, boot_id="there")}
    machines = health.Machines(tmp_path)
    assert [machine.id for machine in machines.read()] == ["computer", "containers"]

    def off(_project: str) -> list[ContainerDetail]:
        raise subprocess.CalledProcessError(1, ["docker"])

    # A stopped engine, whose tools nobody needs now, does not hide the computer.
    runtime.answers = {}
    monkeypatch.setattr(runtime, "project_container_details", off)
    assert [machine.id for machine in machines.read()] == ["computer"]


def test_containers_on_the_computer_itself_add_only_a_disk_of_their_own(
    tmp_path: Path, runtime: Runtime
) -> None:
    runtime.answers["postgres"] = SEEN
    [computer] = health.Machines(tmp_path).read()
    assert computer.memory.total_bytes == 16 * GB
    assert [(disk.id, disk.mark) for disk in computer.disks] == [
        ("project", "ok"),
        ("containers", "bad"),
    ]
    # The same disk is there once, though it changed a little in between.
    runtime.answers["postgres"] = replace(SEEN, disk_total=500 * GB, disk_free=299 * GB)
    [computer] = health.Machines(tmp_path).read()
    assert [disk.id for disk in computer.disks] == ["project"]


def test_containers_in_a_virtual_machine_have_memory_and_a_disk_of_their_own(
    tmp_path: Path, runtime: Runtime
) -> None:
    runtime.answers["postgres"] = replace(SEEN, boot_id="colima")
    machines = health.Machines(tmp_path)
    computer, inside = machines.read()
    assert (computer.id, [disk.id for disk in computer.disks]) == ("computer", ["project"])
    assert (inside.id, inside.cores, inside.mark) == ("containers", 2, "bad")
    assert (inside.memory.total_bytes, inside.memory.mark) == (8 * GB, "warn")
    assert [(disk.id, disk.free_bytes, disk.mark) for disk in inside.disks] == [
        ("containers", GB, "bad")
    ]
    runtime.answers["postgres"] = replace(
        SEEN, boot_id="colima", ticks=1100, idle_ticks=940, disk_free=30 * GB
    )
    _, inside = machines.read()
    assert (inside.processor.percent, inside.disks[0].mark) == (60.0, "ok")
    # The one that answered is asked first from then on.
    assert runtime.asked == ["trino", "postgres", "postgres"]


def test_what_no_container_can_tell_is_not_known(tmp_path: Path, runtime: Runtime) -> None:
    assert len(health.Machines(tmp_path).read()) == 1
    runtime.capacity = RuntimeCapacity(cpus=4, memory_bytes=6 * GB)
    _, inside = health.Machines(tmp_path).read()
    assert (inside.cores, inside.memory.total_bytes, inside.memory.used_bytes) == (4, 6 * GB, None)
    assert (inside.mark, inside.disks[0].free_bytes) == ("unknown", None)


def test_the_computer_is_still_read_when_the_services_are_not(
    tmp_path: Path, runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(_root: Path):
        raise OSError("no container runtime")

    monkeypatch.setattr(usage, "_reader", broken)
    runtime.answers["postgres"] = replace(SEEN, boot_id="colima")
    usage.Watch(tmp_path).look()
    assert usage.last_seen(tmp_path) is None
    seen = health.last_health(tmp_path)
    assert seen and [machine.id for machine in seen.machines] == ["computer", "containers"]
    [point] = usage.machines_last_day(tmp_path)["containers"]
    assert (point.memory_bytes, point.free_bytes) == (
        SEEN.memory_total - GB // 2,
        {"containers": GB},
    )


def test_the_last_day_keeps_the_most_used_and_the_least_left(tmp_path: Path) -> None:
    slot = datetime.fromtimestamp(datetime.now(UTC).timestamp() // 1800 * 1800, UTC)
    slot -= timedelta(hours=1)
    readings = [
        usage._Kept(
            at=slot + timedelta(minutes=minute),
            machines={
                "computer": usage.MachinePoint(
                    at=slot, memory_bytes=memory, cpu_percent=cpu, free_bytes={"project": free}
                )
            },
        )
        for minute, memory, cpu, free in [(1, 5, None, 90), (6, 9, 40.0, 70), (11, 7, 20.0, 80)]
    ]
    usage.store.write_private(
        tmp_path / usage.store.RECORDS / usage._HISTORY,
        "\n".join(reading.model_dump_json() for reading in readings),
    )
    [point] = usage.machines_last_day(tmp_path)["computer"]
    assert (point.at, point.memory_bytes, point.cpu_percent) == (slot, 9, 40.0)
    assert point.free_bytes == {"project": 70}


@pytest.mark.parametrize(("before", "mark"), [([95.0] * 6, "warn"), ([95.0] * 5 + [10.0], "ok")])
def test_a_processor_that_is_at_work_all_the_time_is_marked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, before: list[float], mark: str
) -> None:
    now = datetime.now(UTC)
    readings = [
        usage._Kept(
            at=now - timedelta(minutes=5 * index + 1),
            machines={"computer": usage.MachinePoint(at=now, cpu_percent=percent)},
        )
        for index, percent in enumerate(before)
    ]
    usage.store.write_private(
        tmp_path / usage.store.RECORDS / usage._HISTORY,
        "\n".join(reading.model_dump_json() for reading in readings),
    )
    watch = usage.Watch(tmp_path)
    machine = health.Machine(
        id="computer",
        memory=health.Memory(),
        processor=health.Processor(percent=99.0, mark="ok"),
        disks=[],
    )
    monkeypatch.setattr(watch, "_machines", SimpleNamespace(read=lambda: [machine]))
    watch._look_at_machines()
    seen = health.last_health(tmp_path)
    assert seen and seen.machines[0].processor.mark == mark
