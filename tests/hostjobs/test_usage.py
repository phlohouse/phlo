"""The host reads the services only while someone looks at them."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest

from phlo.hostjobs import usage
from phlo.infrastructure.container_activity import ContainerDetail
from phlo.infrastructure.container_usage import ContainerUsageSample


def test_it_reads_while_someone_looks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    reads = []

    def reader(_root: Path):
        return lambda: reads.append(1) or [usage.ServiceUsage(service="trino", running=True)]

    monkeypatch.setattr(usage, "_reader", reader)
    watch = usage.Watch(tmp_path)
    watch.look()
    assert not reads and usage.last_seen(tmp_path) is None

    usage.someone_looks(tmp_path)
    watch.look()
    watch.look()  # The last reading is still fresh.
    seen = usage.last_seen(tmp_path)
    assert len(reads) == 1
    assert seen and [service.service for service in seen.services] == ["trino"]

    long_ago = time.time() - 3600
    os.utime(tmp_path / usage._MARK, (long_ago, long_ago))
    watch._read_at = 0.0
    watch.look()
    assert len(reads) == 1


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
    child = f"import subprocess, sys; subprocess.run([{sys.executable!r}, '-c', 'input()'])"
    process = subprocess.Popen(
        [sys.executable, "-c", child], stdin=subprocess.PIPE, start_new_session=True
    )
    try:
        (tmp_path / ".phlo").mkdir()
        (tmp_path / ".phlo" / "native-processes.json").write_text(
            json.dumps({"api": {"pid": process.pid, "started_at": 1_700_000_000.0}})
        )
        [service] = usage._processes(tmp_path)
    finally:
        process.communicate(b"\n")
    assert service.running and service.since == datetime.fromtimestamp(1_700_000_000, UTC)
    assert service.memory_bytes and service.memory_bytes > 1024 * 1024
    [gone] = usage._processes(tmp_path)
    assert (gone.running, gone.since, gone.memory_bytes) == (False, None, None)


def test_containers_show_their_memory_and_how_long_they_are_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def container(service: str, status: str, started_at: str, limit: int | None = None):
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
        )

    up = container("trino", "running", "2026-12-23T10:00:00.123456789Z", 4 * 1024**3)
    down = container("superset", "exited", "2026-12-23T09:00:00Z")

    class Runtime:
        def project_events(self, *_a, **_k): ...
        def container_output(self, *_a, **_k): ...
        def watch_events_command(self): ...
        def runtime_capacity(self): ...

        def project_container_details(self, project: str) -> list[ContainerDetail]:
            assert project == "shop"
            return [up, down]

        def container_usage(self, containers: list[str]) -> list[ContainerUsageSample]:
            assert containers == ["shop-trino-1"]
            return [ContainerUsageSample("shop-trino-1", 1.0, 1024, None, 0, 0, 0, 0)]

    monkeypatch.setattr(usage, "runs_without_containers", lambda _root: False)
    monkeypatch.setattr(usage, "select_project_container_backend", Runtime)
    monkeypatch.setattr(usage, "get_project_name", lambda: "shop")
    trino, superset = usage._reader(tmp_path)()
    assert trino.since == datetime(2026, 12, 23, 10, tzinfo=UTC)
    assert (trino.memory_bytes, trino.memory_limit_bytes) == (1024, 4 * 1024**3)
    assert (superset.running, superset.since, superset.memory_bytes) == (False, None, None)
