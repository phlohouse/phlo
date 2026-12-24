"""Reading what containers use of the machine, and their published ports and health."""

from __future__ import annotations

import subprocess
import time

import pytest

from phlo.infrastructure import container_usage
from phlo.infrastructure.container_activity import parse_detail
from phlo.infrastructure.container_usage import (
    RuntimeCapacity,
    parse_size,
    parse_usage_line,
    read_capacity,
    read_usage,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("0B", 0),
        ("12kB", 12_000),
        ("1.5MiB", 1_572_864),
        ("2GiB", 2 * 1024**3),
        ("1,024B", 1024),
        ("--", None),
        ("3 parsecs", None),
    ],
)
def test_sizes_read_as_bytes(text: str, expected: int | None) -> None:
    assert parse_size(text) == expected


def test_a_stats_line_becomes_a_sample() -> None:
    sample = parse_usage_line("abc\t/fresh-trino-1\t153.20%\t1.5GiB / 4GiB\t1kB / 2kB\t3MB / 4MB")
    assert sample is not None
    assert sample.container == "fresh-trino-1"
    assert sample.cpu_percent == pytest.approx(153.2)
    assert sample.memory_bytes == int(1.5 * 1024**3)
    assert sample.memory_limit_bytes == 4 * 1024**3
    assert (sample.net_rx_bytes, sample.net_tx_bytes) == (1000, 2000)
    assert (sample.disk_read_bytes, sample.disk_write_bytes) == (3_000_000, 4_000_000)


def test_what_the_runtime_does_not_count_is_not_zero() -> None:
    sample = parse_usage_line("abc\ttrino\t1%\t1MB / 4MB\t-- / --\t0B / 0B")
    assert sample is not None
    assert (sample.net_rx_bytes, sample.net_tx_bytes) == (None, None)
    assert (sample.disk_read_bytes, sample.disk_write_bytes) == (0, 0)


@pytest.mark.parametrize(
    "line",
    [
        "abc\tfresh-trino-1\t--\t-- / --\t-- / --\t-- / --",
        "only\ttwo",
        "abc\t\t1%\t1B / 2B\t0B / 0B\t0B / 0B",
    ],
)
def test_lines_that_are_not_samples_are_skipped(line: str) -> None:
    assert parse_usage_line(line) is None


def _completed(stdout: str, returncode: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], returncode, stdout=stdout, stderr="")


def test_usage_is_read_once_for_every_container(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []

    def run(command, **_kwargs):
        seen.append(command)
        return _completed("a\tone\t1%\t1MiB / 2MiB\t0B / 0B\t0B / 0B\nbad line\n")

    monkeypatch.setattr(container_usage.subprocess, "run", run)
    samples = read_usage("podman", ["one", "two"])
    assert [sample.container for sample in samples or []] == ["one"]
    assert seen[0][:3] == ["podman", "stats", "--no-stream"]
    assert seen[0][-2:] == ["one", "two"]


def test_no_containers_needs_no_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(container_usage.subprocess, "run", pytest.fail)
    assert read_usage("docker", []) == []


def test_a_runtime_that_does_not_answer_is_not_an_empty_sample(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(container_usage.subprocess, "run", lambda *a, **k: _completed("", 1))
    assert read_usage("docker", ["one"]) is None

    def broken(*_args, **_kwargs):
        raise OSError("no docker")

    monkeypatch.setattr(container_usage.subprocess, "run", broken)
    assert read_usage("docker", ["one"]) is None
    assert read_capacity("docker") is None


def test_capacity_is_read_from_runtime_info(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []

    def run(command, **_kwargs):
        seen.append(command)
        return _completed("8 16777216000\n")

    monkeypatch.setattr(container_usage.subprocess, "run", run)
    assert read_capacity("podman") == RuntimeCapacity(cpus=8, memory_bytes=16777216000)
    assert "{{.Host.CPUs}}" in seen[0][-1]
    assert read_capacity("nerdctl") is None
    monkeypatch.setattr(container_usage.subprocess, "run", lambda *a, **k: _completed("x y"))
    assert read_capacity("docker") is None
    monkeypatch.setattr(container_usage.subprocess, "run", lambda *a, **k: _completed("0 0"))
    assert read_capacity("docker") is None


def test_inspect_gives_health_and_published_ports() -> None:
    detail = parse_detail(
        {
            "Id": "abc",
            "Name": "/fresh-postgres-1",
            "Config": {"Labels": {"com.docker.compose.service": "postgres"}, "Hostname": "pg"},
            "State": {"Status": "running", "Health": {"Status": "healthy"}},
            "HostConfig": {"Memory": 0},
            "NetworkSettings": {
                "Ports": {
                    "5432/tcp": [
                        {"HostIp": "127.0.0.1", "HostPort": "5432"},
                        {"HostIp": "::1", "HostPort": "5432"},
                    ],
                    "9000/tcp": None,
                }
            },
        }
    )
    assert detail is not None
    assert detail.health == "healthy"
    assert detail.ports == ("5432->5432/tcp",)


class _FakeStats:
    """A kept-running ``stats`` process whose output the test writes."""

    def __init__(self, lines: list[str]) -> None:
        self.stdout = iter(lines)
        self.returncode: int | None = None
        self.terminated = False

    def poll(self) -> int | None:
        return self.returncode

    def terminate(self) -> None:
        self.terminated = True
        self.returncode = -15

    def wait(self, timeout: float | None = None) -> int | None:
        return self.returncode


def _stream(lines: list[str], now: list[float]) -> tuple[container_usage.UsageStream, _FakeStats]:
    process = _FakeStats(lines)
    stream = container_usage.UsageStream(
        ["docker", "stats"], popen=lambda *a, **k: process, clock=lambda: now[0]
    )
    for _ in range(200):  # the reader thread drains the fake output almost at once
        if stream.latest(["fresh-trino-1"]):
            break
        time.sleep(0.01)
    return stream, process


def test_a_kept_running_stats_holds_the_latest_sample_of_each_container() -> None:
    now = [100.0]
    first = "\x1b[2J\x1b[Habc\tfresh-trino-1\t10.00%\t1GiB / 4GiB\t1kB / 2kB\t0B / 0B\x1b[K\n"
    second = "abc\tfresh-trino-1\t30.00%\t1GiB / 4GiB\t1kB / 2kB\t0B / 0B\n"
    other = "def\tsomeone-else-1\t50.00%\t1GiB / 4GiB\t1kB / 2kB\t0B / 0B\n"
    stream, _ = _stream([first, second, other], now)

    [sample] = stream.latest(["fresh-trino-1", "fresh-minio-1"])

    assert (sample.container, sample.cpu_percent) == ("fresh-trino-1", 30.0)


def test_a_stale_sample_is_dropped_and_a_stopped_stream_answers_none() -> None:
    now = [100.0]
    line = "abc\tfresh-trino-1\t10.00%\t1GiB / 4GiB\t1kB / 2kB\t0B / 0B\n"
    stream, process = _stream([line], now)

    now[0] += container_usage.STREAM_MAX_AGE_SECONDS + 1
    assert stream.latest(["fresh-trino-1"]) == []
    stream.close()
    assert process.terminated
    assert stream.latest(["fresh-trino-1"]) is None


def test_a_runtime_that_cannot_start_stats_has_no_stream() -> None:
    def refuse(*args: object, **kwargs: object) -> subprocess.Popen[str]:
        raise OSError("no docker")

    stream = container_usage.UsageStream(["docker", "stats"], popen=refuse)
    assert not stream.alive and stream.latest(["fresh-trino-1"]) is None


def test_docker_and_podman_keep_stats_running_in_the_shared_template() -> None:
    from phlo.infrastructure.container_backend import DockerBackend, PodmanBackend

    docker = DockerBackend().usage_stream_command()
    podman = PodmanBackend().usage_stream_command()
    assert docker[:2] == ["docker", "stats"] and "--no-stream" not in docker
    assert podman[:2] == ["podman", "stats"] and podman[-2:] == ["--interval", "1"]
    assert isinstance(DockerBackend(), container_usage.ContainerUsageStream)


def test_a_stream_that_stopped_starts_again_after_a_while() -> None:
    now = [100.0]
    started: list[_FakeStats] = []

    def popen(*args: object, **kwargs: object) -> _FakeStats:
        started.append(_FakeStats([]))
        return started[-1]

    stream = container_usage.UsageStream(["docker", "stats"], popen=popen, clock=lambda: now[0])
    started[0].returncode = 1  # the runtime went away

    stream.revive()
    assert len(started) == 1, "a stream is not restarted at once"
    now[0] += container_usage.STREAM_RESTART_SECONDS
    stream.revive()
    assert len(started) == 2 and stream.alive
