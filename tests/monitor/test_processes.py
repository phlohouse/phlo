"""The monitor shows the processes of a stack without containers as its services."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from phlo.infrastructure.container_activity import ContainerDetail, ContainerLine
from phlo.infrastructure.container_usage import ContainerUsageSample
from phlo.monitor import processes
from phlo.monitor.lakehouse import ApiTarget, resolve_target
from phlo.monitor.processes import ProcessRuntime
from phlo.monitor.services import ServiceMonitor

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = pytest.mark.skipif(os.name == "nt", reason="reads the process list with ps")


@pytest.fixture
def project(tmp_path: Path) -> Iterator[Path]:
    process = subprocess.Popen(
        [sys.executable, "-c", "while True: sum(range(1000))"], start_new_session=True
    )
    (tmp_path / ".phlo" / "native-logs").mkdir(parents=True)
    (tmp_path / "phlo.yaml").write_text("infrastructure: {container_backend: none}\n")
    (tmp_path / ".phlo" / "native-processes.json").write_text(
        json.dumps({"api": {"pid": process.pid, "started_at": time.time() - 60}})
    )
    yield tmp_path
    if process.poll() is None:
        os.killpg(process.pid, signal.SIGKILL)
    process.wait()


def test_each_process_is_a_service_with_what_it_uses(project: Path) -> None:
    runtime = ProcessRuntime(project)
    monitor = ServiceMonitor(runtime, "shop", capacity=runtime.runtime_capacity)
    monitor.sample()
    time.sleep(1)
    snapshot = monitor.sample()
    [row] = snapshot.rows
    assert (row.service, row.status) == ("api", "up")
    assert row.cpu and row.cpu > 1 and row.memory and row.memory > 1024 * 1024
    # No system counts the network by process, and that is not the same as no traffic.
    assert row.network_rate is None and "network" in snapshot.not_counted
    assert ("disk" in snapshot.not_counted) is not Path("/proc/self/io").exists()
    assert monitor.capacity and monitor.capacity.cpus == os.cpu_count()

    state = json.loads((project / ".phlo" / "native-processes.json").read_text())
    pid = state["api"]["pid"]
    os.killpg(pid, signal.SIGKILL)
    os.waitpid(pid, 0)
    after = monitor.sample()
    assert after.rows[0].status == "down"
    assert [change.kind for change in after.changes] == ["down"]


def test_the_last_lines_of_a_service_are_its_output(project: Path) -> None:
    log = project / ".phlo" / "native-logs" / "api.log"
    log.write_text("".join(f"line {number}\n" for number in range(500)))
    (log.parent / "other.log").write_text("not a service here\n")
    runtime = ProcessRuntime(project)
    assert runtime.last_output("api", 2) == ["line 498", "line 499"]
    assert runtime.last_output("other", 2) == []


def test_the_api_is_on_this_computer(project: Path) -> None:
    def no_compose() -> dict:
        raise AssertionError("there is no Compose here")

    found = resolve_target(project, api_url=None, env="dev", compose_services=no_compose)
    assert found == ApiTarget(url="http://127.0.0.1:4000", env="dev")


def test_a_runtime_that_counts_everything_leaves_nothing_out() -> None:
    from phlo.monitor.services import _not_counted

    assert _not_counted([]) == ()
    assert _not_counted([ContainerUsageSample("a", 1, 1, None, 0, 0, 0, 0)]) == ()


def test_a_tool_in_a_container_is_shown_beside_the_processes(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (project / ".phlo" / "docker-compose.yml").write_text(
        "services:\n  postgres: {image: way}\n  pgweb: {image: pgweb}\n"
    )

    def container(service: str) -> ContainerDetail:
        return ContainerDetail(
            service=service,
            name=f"shop-{service}-1",
            container_id=service,
            hostname=service,
            status="running",
            started_at="",
            finished_at="",
            exit_code=None,
            out_of_memory=False,
            restart_count=0,
            memory_limit=None,
        )

    class Engine:
        def project_events(self, *_a, **_k): ...
        def watch_events_command(self): ...
        def runtime_capacity(self): ...

        def project_container_details(self, _project: str) -> list[ContainerDetail]:
            return [container("postgres"), container("pgweb")]

        def container_usage(self, containers: list[str]) -> list[ContainerUsageSample]:
            return [ContainerUsageSample(name, 1.0, 1024, None, 0, 0, 0, 0) for name in containers]

        def container_output(self, name: str, **_kwargs) -> list[ContainerLine]:
            return [ContainerLine("", f"{name} wrote this")]

    monkeypatch.setattr(processes, "select_project_container_backend", Engine)
    monkeypatch.setattr(processes, "get_project_name", lambda: "shop")
    runtime = ProcessRuntime(project)
    names = [detail.name for detail in runtime.project_container_details("shop")]
    assert names == ["api", "shop-pgweb-1"]
    samples = runtime.container_usage(names)
    assert samples and [sample.container for sample in samples] == names
    assert runtime.last_output("shop-pgweb-1", 5) == ["shop-pgweb-1 wrote this"]
