"""A page hands out a shell or a password only while nobody at another computer can open it."""

from __future__ import annotations

import json
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from phlo.hostjobs import reach
from phlo.infrastructure.container_activity import ContainerDetail, parse_detail

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

_LISTEN = (
    "import socket, sys\n"
    "one = socket.create_server((sys.argv[1], 0), family=socket.AF_INET6 if ':' in sys.argv[1]"
    " else socket.AF_INET)\n"
    "print('here', flush=True)\n"
    "sys.stdin.read()\n"
)


@pytest.fixture
def listens(tmp_path: Path) -> Iterator:
    """Starts a service of a project without containers that listens at an address."""
    (tmp_path / ".phlo").mkdir()
    (tmp_path / "phlo.yaml").write_text("name: shop\nstack: puddle\n")
    started: dict[str, subprocess.Popen[str]] = {}

    def start(name: str, address: str) -> None:
        process = subprocess.Popen(
            [sys.executable, "-c", _LISTEN, address],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        started[name] = process
        assert process.stdout and process.stdout.readline() == "here\n"
        state = {name: {"pid": process.pid} for name, process in started.items()}
        (tmp_path / ".phlo/native-processes.json").write_text(json.dumps(state))

    yield start
    for process in started.values():
        process.communicate("")


@pytest.fixture(autouse=True)
def _without_containers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reach, "runs_without_containers", lambda _root: True)


def test_services_that_listen_here_only_are_out_of_reach(listens, tmp_path: Path) -> None:
    listens("phlo-api", "127.0.0.1")
    listens("observatory", "127.0.0.1")
    assert reach.why_others_can(tmp_path) is None


def test_one_service_that_listens_to_others_is_named(listens, tmp_path: Path) -> None:
    listens("phlo-api", "127.0.0.1")
    listens("observatory", "0.0.0.0")
    assert reach.why_others_can(tmp_path) == "Other computers can reach observatory."


def test_an_address_of_ipv6_counts_too(listens, tmp_path: Path) -> None:
    try:
        listens("observatory", "::")
    except AssertionError:
        # reason: some containers and machines have IPv6 switched off
        pytest.skip("This computer has no IPv6.")
    assert reach.why_others_can(tmp_path) == "Other computers can reach observatory."


def test_what_cannot_be_seen_is_not_taken_for_safe(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / ".phlo").mkdir()
    assert reach.why_others_can(tmp_path) == reach.UNKNOWN

    class Silent:
        def project_events(self, *_a, **_k): ...
        def container_output(self, *_a, **_k): ...
        def watch_events_command(self): ...
        def list_project_containers(self, _project: str) -> list:
            return []

        def project_container_details(self, _project: str) -> list:
            return []

    monkeypatch.setattr(reach, "runs_without_containers", lambda _root: False)
    monkeypatch.setattr(reach, "get_project_name", lambda: "shop")
    monkeypatch.setattr(reach, "select_project_container_backend", Silent)
    assert reach.why_others_can(tmp_path) == reach.UNKNOWN


@pytest.mark.parametrize(
    ("network", "address", "others"),
    [
        ("shop_default", "127.0.0.1", False),
        ("shop_default", "::1", False),
        ("shop_default", "0.0.0.0", True),
        ("shop_default", "192.168.1.20", True),
        # Podman writes nothing for every address.
        ("shop_default", "", True),
        ("host", None, True),
        # A port that is not published.
        ("shop_default", None, False),
    ],
)
def test_a_container_is_in_reach_where_its_ports_are(
    tmp_path: Path, monkeypatch, network: str, address: str | None, others: bool
) -> None:
    bindings = None if address is None else [{"HostIp": address, "HostPort": "3001"}]
    detail = parse_detail(
        {
            "Name": "/shop-observatory-1",
            "Config": {"Labels": {"com.docker.compose.service": "observatory"}},
            "State": {"Status": "running"},
            "HostConfig": {"NetworkMode": network},
            "NetworkSettings": {"Ports": {"3000/tcp": bindings}},
        }
    )

    class Runtime:
        def project_events(self, *_a, **_k): ...
        def container_output(self, *_a, **_k): ...
        def watch_events_command(self): ...
        def list_project_containers(self, _project: str) -> list:
            return [detail]

        def project_container_details(self, _project: str) -> list:
            return [detail]

    monkeypatch.setattr(reach, "runs_without_containers", lambda _root: False)
    monkeypatch.setattr(reach, "get_project_name", lambda: "shop")
    monkeypatch.setattr(reach, "select_project_container_backend", Runtime)
    assert (reach.why_others_can(tmp_path) is not None) is others


def _tool(address: str) -> ContainerDetail:
    return parse_detail(
        {
            "Name": "/shop-pgweb-1",
            "Config": {"Labels": {"com.docker.compose.service": "pgweb"}},
            "State": {"Status": "running"},
            "HostConfig": {"NetworkMode": "shop_default"},
            "NetworkSettings": {"Ports": {"8081/tcp": [{"HostIp": address, "HostPort": "8081"}]}},
        }
    )


@pytest.mark.parametrize(
    ("containers", "answer"),
    [
        ([_tool("0.0.0.0")], "Other computers can reach pgweb."),
        ([_tool("127.0.0.1")], None),
        ([], None),  # The tool is stopped.
        (None, reach.UNKNOWN),  # The engine does not answer.
    ],
)
def test_a_tool_in_a_container_beside_processes_counts_too(
    listens, tmp_path: Path, monkeypatch, containers: list | None, answer: str | None
) -> None:
    class Runtime:
        def project_events(self, *_a, **_k): ...
        def container_output(self, *_a, **_k): ...
        def watch_events_command(self): ...

        def list_project_containers(self, _project: str) -> list:
            if containers is None:
                raise OSError("Cannot connect to the Docker daemon")
            return containers

        def project_container_details(self, _project: str) -> list:
            return containers or []

    listens("phlo-api", "127.0.0.1")
    (tmp_path / "phlo.yaml").write_text("name: shop\ninfrastructure: {container_backend: none}\n")
    (tmp_path / ".phlo" / "docker-compose.yml").write_text(
        "services:\n  postgres: {image: way}\n  pgweb: {image: pgweb}\n"
    )
    monkeypatch.setattr(reach, "get_project_name", lambda: "shop")
    monkeypatch.setattr(reach, "select_project_container_backend", Runtime)
    assert reach.why_others_can(tmp_path) == answer


@pytest.mark.parametrize(
    ("said", "error", "answer"),
    [
        ("p7\nf3\nn127.0.0.1:4000\nn[::1]:4000\n", "", None),
        ("p7\nf3\nn*:3001\n", "", "Other computers can reach observatory."),
        ("", "lsof: no permission", reach.UNKNOWN),
    ],
)
def test_it_reads_where_macos_says_a_service_listens(
    listens, tmp_path: Path, monkeypatch, said: str, error: str, answer: str | None
) -> None:
    listens("observatory", "127.0.0.1")

    def listening(processes) -> set[str]:
        done = subprocess.CompletedProcess([], 1 if error else 0, said, error)
        with monkeypatch.context() as here:
            here.setattr(reach.Path, "exists", lambda _path: False)
            here.setattr(reach.subprocess, "run", lambda *_a, **_k: done)
            return found(processes)

    found = reach._listening
    monkeypatch.setattr(reach, "_listening", listening)
    assert reach.why_others_can(tmp_path) == answer


@pytest.mark.parametrize(
    ("host", "only"),
    [
        ("localhost", True),
        ("observatory.phlo.localhost", True),
        ("127.0.0.1", True),
        ("[::1]", True),
        ("::ffff:127.0.0.1", True),
        ("192.168.1.20", False),
        ("0.0.0.0", False),
        ("nas.local", False),
        ("localhost.elsewhere.example", False),
        ("*", False),
        ("", False),
    ],
)
def test_only_some_names_always_mean_this_computer(host: str, only: bool) -> None:
    assert reach.is_this_computer(host) is only
