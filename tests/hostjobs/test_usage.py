"""The host reads the services often while someone looks at them, and now and then otherwise."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from phlo.hostjobs import pages, processes, usage
from phlo.infrastructure.container_activity import ContainerDetail
from phlo.infrastructure.container_usage import ContainerUsageSample
from phlo.plugins.compose import native
from phlo.plugins.discovery.services import ServiceDefinition

if TYPE_CHECKING:
    from pathlib import Path

TRINO = usage.ServiceUsage(service="trino", running=True, mark="ok")


def test_it_reads_often_while_someone_looks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reads = []
    monkeypatch.setattr(
        usage, "_reader", lambda _root: lambda: reads.append(1) or [TRINO.model_copy()]
    )
    watch = usage.Watch(tmp_path)
    watch.look()  # For the history, though nobody looks.
    watch._read_at -= usage._READ_EVERY
    watch.look()
    assert len(reads) == 1

    usage.someone_looks(tmp_path)
    watch.look()
    watch.look()  # The last reading is still fresh.
    seen = usage.last_seen(tmp_path)
    assert len(reads) == 2
    assert seen and [service.service for service in seen.services] == ["trino"]

    long_ago = time.time() - 3600
    os.utime(tmp_path / usage._MARK, (long_ago, long_ago))
    watch._read_at -= usage._READ_EVERY
    watch.look()
    assert len(reads) == 2
    watch._kept_at -= usage._KEEP_EVERY
    watch.look()
    assert len(reads) == 3
    # Something changed them, and took longer than a page counts as looking.
    watch.look_again()
    assert len(reads) == 4


def test_the_last_day_keeps_the_worst_and_the_most_of_each_half_hour(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime.now(UTC)
    slot = datetime.fromtimestamp(now.timestamp() // 1800 * 1800, UTC) - timedelta(hours=2)
    file = tmp_path / usage.store.RECORDS / usage._HISTORY
    readings = [
        (now - timedelta(hours=26), "bad", 9, 9.0),
        (slot, "ok", 5, None),
        (slot + timedelta(minutes=5), "bad", None, None),
        (slot + timedelta(minutes=10), "ok", 7, 30.0),
        (slot + timedelta(minutes=30), "off", None, None),
    ]
    lines = [
        json.dumps({"at": at.isoformat(), "services": {"trino": [mark, memory, cpu]}})
        for at, mark, memory, cpu in readings
    ]
    usage.store.write_private(file, "\n".join([*lines, "cut off {"]))
    points = usage.last_day(tmp_path)["trino"]
    assert [(p.at, p.mark, p.memory_bytes, p.cpu_percent) for p in points] == [
        (slot, "bad", 7, 30.0),
        (slot + timedelta(minutes=30), "off", None, None),
    ]
    # The next reading is added, and what is too old goes.
    monkeypatch.setattr(usage, "_reader", lambda _root: lambda: [TRINO.model_copy()])
    usage.Watch(tmp_path).look()
    assert len(file.read_text().splitlines()) == len(readings)
    assert usage.last_day(tmp_path)["trino"][-1].mark == "ok"


def test_a_service_that_is_close_to_its_limit_has_a_problem(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    known = {
        "superset": ServiceDefinition(
            name="superset", description="Dashboards", depends_on=["postgres", "redis"]
        ),
    }
    monkeypatch.setattr(usage.ServiceDiscovery, "discover", lambda _self: known)
    superset = usage.ServiceUsage(
        service="superset", running=True, mark="ok", memory_bytes=95, memory_limit_bytes=100
    )
    postgres = usage.ServiceUsage(service="postgres", running=True, mark="ok")
    usage._describe(
        [superset, postgres], {"superset": {"postgres", "store"}, "other": {"postgres"}}
    )
    assert (superset.mark, superset.needs, superset.about) == ("warn", ["postgres"], "Dashboards")
    assert postgres.mark == "ok"


def test_a_page_may_stop_what_runs_and_what_the_pages_do_not_need(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    known = {
        "web": ServiceDefinition(
            name="web", description="", carries_pages=True, dev={"depends_on": ["api"]}
        ),
        "api": ServiceDefinition(name="api", description="", depends_on=["store"]),
        "store": ServiceDefinition(name="store", description=""),
        "engine": ServiceDefinition(name="engine", description="", depends_on=["store"]),
    }
    monkeypatch.setattr(usage.ServiceDiscovery, "discover", lambda _self: known)
    known["api"].uses = ["files"]
    known["bucket"] = ServiceDefinition(name="bucket", description="", provides={"files": {}})
    seen = [
        usage.ServiceUsage(service=name, running=True, mark="ok", can_stop=True)
        for name in (*known, "own", "added", "beneath")
    ]
    seen.append(usage.ServiceUsage(service="job", running=False, mark="off"))
    # The project added one that the API waits for. The bucket it only uses.
    usage._describe(
        seen, {"api": {"store", "bucket", "added"}, "added": {"beneath"}, "beneath": set()}
    )
    carriers = {"web", "api", "store", "added", "beneath"}
    assert {item.service for item in seen if item.carries_pages} == carriers
    assert {item.service for item in seen if item.can_stop} == {"engine", "bucket", "own"}

    # What it cannot work without stays, also when it uses it for something else.
    known["api"].requires = ["store"]
    known["bucket"].provides["store"] = {}
    assert "bucket" in pages.carriers(known, {"api": {"bucket"}})


def test_what_someone_stopped_is_told_from_what_broke(tmp_path: Path) -> None:
    (tmp_path / ".phlo").mkdir()
    (tmp_path / ".phlo" / "native-processes.json").write_text(json.dumps({"api": {"pid": 2**30}}))
    native.note_stopped(tmp_path, ["web", "api"])
    api, web = usage.service_usage(tmp_path, usage.Processors(), [])
    assert (api.service, api.mark, api.stopped, api.can_stop) == ("api", "bad", False, False)
    assert (web.service, web.mark, web.stopped, web.can_stop) == ("web", "off", True, False)


def test_a_service_needs_what_the_project_chose_for_it_too(tmp_path: Path) -> None:
    (tmp_path / ".phlo").mkdir()
    assert pages.needs_in_containers(tmp_path) == {}
    (tmp_path / ".phlo" / "docker-compose.yml").write_text(
        "services:\n"
        "  trino: {depends_on: {minio: {condition: service_healthy}}}\n"
        "  api: {depends_on: [postgres]}\n"
        "  minio: {}\n"
    )
    assert pages.needs_in_containers(tmp_path) == {
        "trino": {"minio"},
        "api": {"postgres"},
        "minio": set(),
    }
    seen = [
        usage.ServiceUsage(service=name, running=True, mark="ok") for name in ("trino", "minio")
    ]
    usage._describe(seen, pages.needs_in_containers(tmp_path))
    assert "minio" in seen[0].needs


def test_a_reading_that_fails_does_not_end_the_helper(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(_root: Path):
        raise OSError("no container runtime")

    monkeypatch.setattr(usage, "_reader", broken)
    usage.someone_looks(tmp_path)
    usage.Watch(tmp_path).look()
    assert usage.last_seen(tmp_path) is None


@pytest.mark.skipif(os.name == "nt", reason="reads the process list with ps")
def test_a_process_and_its_children_count_as_one_service(tmp_path: Path) -> None:
    works = "while True: sum(range(1000))"
    child = f"import subprocess, sys; subprocess.run([{sys.executable!r}, '-c', {works!r}])"
    process = subprocess.Popen([sys.executable, "-c", child], start_new_session=True)
    try:
        (tmp_path / ".phlo").mkdir()
        (tmp_path / ".phlo" / "native-processes.json").write_text(
            json.dumps({"api": {"pid": process.pid, "started_at": 1_700_000_000.0}})
        )
        processors = usage.Processors()
        [first] = usage.service_usage(tmp_path, processors, processes.list_processes())
        time.sleep(1.5)
        [service] = usage.service_usage(tmp_path, processors, processes.list_processes())
    finally:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait()
    assert first.cpu_percent is None
    # It is never idle, but a busy computer may give it little.
    assert service.cpu_percent and 1 < service.cpu_percent < 250
    assert service.running and service.since == datetime.fromtimestamp(1_700_000_000, UTC)
    assert service.memory_bytes and service.memory_bytes > 1024 * 1024
    [gone] = usage.service_usage(tmp_path, processors, processes.list_processes())
    assert (gone.running, gone.since, gone.memory_bytes) == (False, None, None)
    assert gone.cpu_percent is None


@pytest.mark.parametrize(
    ("spent", "seconds"),
    [("0:01.25", 1.25), ("00:02:03", 123), ("2-01:00:00", 176_400)],
)
def test_processor_time_is_read_as_macos_and_linux_write_it(spent: str, seconds: float) -> None:
    no_such_process = 2**30
    assert processes._spent(no_such_process, spent) == seconds


def test_containers_show_their_memory_and_how_long_they_are_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def container(
        service: str, status: str, started_at: str, limit: int | None = None, policy: str = "no"
    ):
        return ContainerDetail(
            service=service,
            name=f"shop-{service}-1",
            container_id=service,
            hostname=service,
            status=status,
            started_at=started_at,
            finished_at="",
            exit_code=None,
            out_of_memory=False,
            restart_count=0,
            memory_limit=limit,
            restart_policy=policy,
        )

    up = container("trino", "running", "2026-12-23T10:00:00.123456789Z", 4 * 1024**3)
    down = container("superset", "exited", "2026-12-23T09:00:00Z", policy="unless-stopped")
    done = container("setup", "exited", "2026-12-23T09:00:00Z")

    class Runtime:
        def project_events(self, *_a, **_k): ...
        def container_output(self, *_a, **_k): ...
        def watch_events_command(self): ...
        def runtime_capacity(self): ...

        def project_container_details(self, project: str) -> list[ContainerDetail]:
            assert project == "shop"
            return [up, down, done]

        def container_usage(self, containers: list[str]) -> list[ContainerUsageSample]:
            assert containers == ["shop-trino-1"]
            return [ContainerUsageSample("shop-trino-1", 1.0, 1024, None, 0, 0, 0, 0)]

    monkeypatch.setattr(usage, "runs_without_containers", lambda _root: False)
    monkeypatch.setattr(usage, "select_project_container_backend", Runtime)
    monkeypatch.setattr(usage, "get_project_name", lambda: "shop")
    trino, superset, setup = usage._reader(tmp_path)()
    assert (trino.stopped, superset.stopped, setup.stopped) == (False, True, False)
    assert (trino.can_stop, superset.can_stop, setup.can_stop) == (True, False, False)
    assert trino.since == datetime(2026, 12, 23, 10, tzinfo=UTC)
    assert (trino.memory_bytes, trino.memory_limit_bytes) == (1024, 4 * 1024**3)
    assert (trino.cpu_percent, trino.mark, superset.mark) == (1.0, "ok", "off")
    assert (superset.running, superset.since, superset.memory_bytes) == (False, None, None)

    # Some of the services can be processes beside the containers.
    (tmp_path / ".phlo").mkdir()
    pid = os.getpid()
    state = {"superset": {"pid": pid}, "trino": {"pid": 2**30}, "api": {"pid": 2**30}}
    (tmp_path / ".phlo" / "native-processes.json").write_text(json.dumps(state))
    listed = [processes.Process(pid=pid, group=pid, memory_bytes=2048, seconds=1.0)]
    monkeypatch.setattr(usage, "list_processes", lambda: listed)
    found = {item.service: item for item in usage._reader(tmp_path)()}
    assert (found["superset"].mark, found["superset"].memory_bytes) == ("ok", 2048)
    assert found["trino"] == trino  # Its process ended, and the container took over.
    assert (found["api"].running, found["api"].mark) == (False, "bad")


TOOLS_BESIDE_PROCESSES = (
    "services:\n"
    "  postgres: {image: way}\n"  # Only leads to the process of that name.
    "  phlo-notebook-kernels-token-setup: {image: setup, restart: 'no'}\n"
    "  phlo-notebook-kernels: {image: kernels}\n"
    "  pgweb: {image: pgweb}\n"
)


def test_tools_in_containers_are_counted_beside_the_processes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "phlo.yaml").write_text("infrastructure: {container_backend: none}\n")
    (tmp_path / ".phlo").mkdir()
    monkeypatch.setattr(usage, "service_usage", lambda *_args: [TRINO])
    seen = [
        usage.ServiceUsage(service="postgres", running=True, mark="ok"),
        usage.ServiceUsage(service="phlo-notebook-kernels-token-setup", running=False, mark="off"),
        usage.ServiceUsage(service="phlo-notebook-kernels", running=True, mark="ok"),
    ]
    monkeypatch.setattr(usage, "_containers", lambda: pytest.fail("asked for containers"))
    assert usage._reader(tmp_path)() == [TRINO]

    (tmp_path / ".phlo" / "docker-compose.yml").write_text(TOOLS_BESIDE_PROCESSES)
    monkeypatch.setattr(usage, "_containers", lambda: seen)
    found = {item.service: item.mark for item in usage._reader(tmp_path)()}
    assert found == {"trino": "ok", "phlo-notebook-kernels": "ok", "pgweb": "bad"}

    def no_answer() -> list[usage.ServiceUsage]:
        raise subprocess.CalledProcessError(1, "docker")

    monkeypatch.setattr(usage, "_containers", no_answer)
    found = {item.service: item.mark for item in usage._reader(tmp_path)()}
    assert found == {"trino": "ok", "phlo-notebook-kernels": "bad", "pgweb": "bad"}


def test_a_tool_that_someone_stopped_has_no_container_left(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "phlo.yaml").write_text("infrastructure: {container_backend: none}\n")
    (tmp_path / ".phlo").mkdir()
    (tmp_path / ".phlo" / "docker-compose.yml").write_text(TOOLS_BESIDE_PROCESSES)
    monkeypatch.setattr(usage, "_containers", list)
    native.note_stopped(tmp_path, ["pgweb", "worker"])
    found = usage._reader(tmp_path)()
    assert sorted((item.service, item.mark, item.stopped) for item in found) == [
        ("pgweb", "off", True),
        ("phlo-notebook-kernels", "bad", False),
        ("worker", "off", True),
    ]


def test_what_a_password_depends_on_is_never_an_old_reading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(usage, "_WAIT_FOR_ONE", 0.5)

    def write(ago: timedelta) -> None:
        seen = usage.Usage(seen_at=datetime.now(UTC) - ago, services=[], others_can=None)
        usage.store.write_private(
            tmp_path / usage.store.RECORDS / usage._FILE, seen.model_dump_json()
        )

    def helper_is_there() -> None:
        state = usage.store.HelperState(seen_at=datetime.now(UTC), version="1", process=1)
        usage.store.write_private(
            tmp_path / usage.store.RECORDS / "helper.json", state.model_dump_json()
        )

    write(timedelta(seconds=1))
    assert usage.seen_now(tmp_path)
    assert (tmp_path / usage._MARK).exists()  # So the helper reads on, also when all is well.
    write(timedelta(minutes=4))
    assert usage.last_seen(tmp_path)
    assert usage.seen_now(tmp_path) is None  # There is no helper to wait for.
    helper_is_there()
    assert usage.seen_now(tmp_path) is None  # One that does not read in time.
    reading = threading.Timer(0.1, write, [timedelta(0)])
    reading.start()
    assert usage.seen_now(tmp_path)
    reading.join()


def test_a_reading_says_where_people_open_a_tool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "phlo.yaml").write_text("name: shop\ninfrastructure: {container_backend: none}\n")
    (tmp_path / ".phlo").mkdir()
    (tmp_path / ".phlo" / "docker-compose.yml").write_text(
        "services: {pgweb: {image: pgweb, ports: ['127.0.0.1:18081:8081']}}\n"
    )
    monkeypatch.chdir(tmp_path)
    pgweb = usage.ServiceUsage(service="pgweb", running=True, mark="ok")
    monkeypatch.setattr(usage, "_reader", lambda _root: lambda: [TRINO.model_copy(), pgweb])
    usage.Watch(tmp_path).look()

    seen = usage.last_seen(tmp_path)
    assert seen and seen.project == "shop"
    pages_of = {service.service: service.page for service in seen.services}
    assert pages_of["trino"] is None
    page = pages_of["pgweb"]
    assert page and (page.title, page.port, page.open_to_others) == ("pgweb", 18081, False)
