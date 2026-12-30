"""Everything `phlo services ports`, `list` and `status` print, compared whole."""

from __future__ import annotations

import errno
import json
import os
import socket
from collections.abc import Callable
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from phlo.cli.commands.services import containerless, ports, processes, status, tool_containers
from phlo.cli.commands.services import list as listing
from phlo.cli.commands.services.list import list_cmd
from phlo.cli.commands.services.ports import PortMapping, ports_cmd
from phlo.cli.commands.services.status import status_cmd
from phlo.plugins.discovery.services import ServiceDefinition

if TYPE_CHECKING:
    from pathlib import Path

Shown = Callable[..., str]


def service(name: str, *published: Any, **more: Any) -> ServiceDefinition:
    compose = {"ports": list(published), "labels": more.pop("labels", {})}
    return ServiceDefinition(name=name, description=f"The {name}", compose=compose, **more)


def routed(name: str, port: str, host: str | None = None) -> dict[str, str]:
    host = host or f"{name}.${{TRAEFIK_DOMAIN:-phlo.localhost}}"
    return {
        "traefik.enable": "true",
        f"traefik.http.routers.{name}.rule": f"Host(`{host}`)",
        f"traefik.http.services.{name}.loadbalancer.server.port": port,
    }


@pytest.fixture
def stack(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """What is installed, and the containers that the engine reports."""
    (tmp_path / ".phlo").mkdir()
    for name in ("TRAEFIK_DOMAIN", "TRAEFIK_PORT", "WEB_PORT", "PHLO_TLS"):
        monkeypatch.delenv(name, raising=False)
    state = SimpleNamespace(services=[], containers=[], problem=None, asked=[])

    class Discovery:
        def discover(self) -> dict[str, ServiceDefinition]:
            return {one.name: one for one in state.services}

    def containers(_project: str) -> list[SimpleNamespace]:
        if state.problem:
            raise state.problem
        return [
            SimpleNamespace(service=name, state=how, ports=published)
            for name, how, published in state.containers
        ]

    def backend(*, cli_backend: str | None) -> SimpleNamespace:
        state.asked.append(cli_backend)
        return SimpleNamespace(list_project_containers=containers)

    for module in (ports, listing):
        monkeypatch.setattr(module, "ServiceDiscovery", Discovery)
        monkeypatch.setattr(module, "select_project_container_backend", backend)
    return state


def test_ports(shown: Shown, stack: SimpleNamespace, tmp_path: Path) -> None:
    stack.services = [
        service("web", "${WEB_PORT:-3000}:3000", "9999", "4000-4010:4000-4010"),
        service("db", "5432:5432"),
        service("asleep", "7000:7000"),
        service("out", "7001:7001"),
        service("quiet"),
    ]
    stack.containers = [
        ("web", "running", ""),
        ("db", "running", "0.0.0.0:3000->5432/tcp, [::]:3000->5432/tcp"),
        ("out", "running", ""),
    ]
    (tmp_path / "phlo.yaml").write_text("name: shop\nservices:\n  disabled: [out]\n")
    assert (
        shown(ports_cmd)
        == """\
[0]
Service              Host Port    Container Port   Source     Status
----------------------------------------------------------------------
⚠ db                 3000         5432             runtime    Running
⚠ web                3000         3000             default    Running

⚠ Port conflict: web and db both map to host port 3000
"""
    )
    assert (
        shown(ports_cmd, "--all", "--json", "--backend", "podman")
        == """\
[0]
exit_code = 0
reason_code = null
status = "success"
data.0 = {"container_port": 3000, "env_var": null, "host_port": 3000, "service": "web", "source": "default", "status": "running", "url": null}
data.1 = {"container_port": 5432, "env_var": null, "host_port": 3000, "service": "db", "source": "runtime", "status": "running", "url": null}
data.2 = {"container_port": 7000, "env_var": null, "host_port": 7000, "service": "asleep", "source": "compose", "status": "stopped", "url": null}
"""
    )
    assert stack.asked == [None, "podman"]
    stack.containers = []
    assert shown(ports_cmd) == "[0]\nNo port mappings found.\n"
    assert (
        shown(ports_cmd, "--all")
        == """\
[0]
Service              Host Port    Container Port   Source     Status
----------------------------------------------------------------------
  asleep             7000         7000             compose    Stopped
  db                 5432         5432             compose    Stopped
  web                3000         3000             default    Stopped
"""
    )


def test_ports_behind_a_proxy(
    shown: Shown, stack: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    dashboard = {
        "traefik.enable": "true",
        "traefik.http.routers.dash.rule": "Host(`traefik.${TRAEFIK_DOMAIN:-phlo.localhost}`)",
        "traefik.http.routers.dash.service": "api@internal",
    }
    stack.services = [
        service("traefik", "8000-8001:8000-8001", "443:443", "8080:80", labels=dashboard),
        service("web", "3000:3000", "3001:3001", labels=routed("web", "3001")),
        service("hidden", "3002:3002", labels={**routed("x", "3002"), "traefik.enable": "false"}),
    ]
    stack.containers = [(one.name, "running", "") for one in stack.services]
    assert (
        shown(ports_cmd)
        == """\
[0]
Service              Host Port    Container Port   URL                                 Source     Status
---------------------------------------------------------------------------------------------------------
  hidden             3002         3002                                                 compose    Running
  traefik            443          443                                                  compose    Running
  traefik            8080         80               http://traefik.phlo.localhost:8080  compose    Running
  web                3000         3000                                                 compose    Running
  web                3001         3001             http://web.phlo.localhost:8080      compose    Running
"""
    )
    monkeypatch.setenv("TRAEFIK_DOMAIN", "lake.example")
    assert "http://web.lake.example:8080" in shown(ports_cmd)


def test_ports_of_a_stack_with_certificates(
    shown: Shown, stack: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ports, "tls_enabled", lambda _env: True)
    assert (
        shown(ports_cmd)
        == """\
[0]
No port mappings found.

Internal TLS is on: Trino (HTTPS), MinIO (HTTPS), Nessie (HTTPS) and PostgreSQL
(TLS) use certificates signed by the project CA at PROJECT/.phlo/certs/ca.crt.
  curl --cacert PROJECT/.phlo/certs/ca.crt https://localhost:<trino port>/v1/info
  psql "host=localhost port=<postgres port> sslmode=verify-full sslrootcert=PROJECT/.phlo/certs/ca.crt ..."
  Import the CA into your OS or browser trust store to open the MinIO console.
"""
    )
    assert "certificates" not in shown(ports_cmd, "--json")


def test_ports_when_something_does_not_answer(
    shown: Shown, stack: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    stack.services = [service("db", "5432:5432")]
    stack.problem = RuntimeError("no engine")
    assert shown(ports_cmd) == "[0]\nNo port mappings found.\n"
    monkeypatch.setattr(ports, "ServiceDiscovery", None)
    assert shown(ports_cmd) == (
        "[1]\n! Error: Failed to discover services. Check that the packages are installed.\n"
    )
    (tmp_path / "phlo.yaml").write_text("name: [")
    assert shown(ports_cmd) == "[1]\n! Error: Failed to read PROJECT/phlo.yaml.\n"


@pytest.mark.parametrize(
    ("said", "found"),
    [
        ("", []),
        ("5432/tcp", []),
        ("0.0.0.0:1->2/tcp", [("0.0.0.0", "1", "2/tcp")]),
        ("[::]:1->2/tcp, 3->4/udp, 5/tcp", [("[::]", "1", "2/tcp"), ("0.0.0.0", "3", "4/udp")]),
        ("127.0.0.1:1->2->3", [("127.0.0.1", "1", "2->3")]),
    ],
)
def test_ports_as_the_engine_says_them(said: str, found: list[tuple[str, str, str]]) -> None:
    assert [
        (one["host_ip"], one["host_port"], one["container_port"])
        for one in ports._parse_ports_string(said)
    ] == found


@pytest.mark.parametrize(
    ("published", "port"),
    [
        ([], None),
        ([{"container_port": "81/tcp", "host_port": "1"}], None),
        ([{"container_port": "80/tcp", "host_port": ""}], None),
        ([{"container_port": "80/tcp", "host_port": "a"}], None),
        ([{"container_port": "80/tcp"}, {"container_port": "80/udp", "host_port": "2"}], 2),
        ([{"container_port": 80, "host_port": 3}, {"container_port": 80, "host_port": 4}], 3),
    ],
)
def test_the_live_port(published: list[dict[str, Any]], port: int | None) -> None:
    assert ports._get_runtime_host_port({"web": {"ports": published}}, "web", 80) == port
    assert ports._get_runtime_host_port({"db": {"ports": published}}, "web", 80) is None


def test_ports_that_a_start_would_ask_for() -> None:
    services = {
        "up": {"ports": ["1:1"]},
        "bare": {},
        "web": {"ports": ["${WEB:-3000}:3000", "4000-4001:4000-4001", "9", "x:y", "5000:5000"]},
        "db": {"ports": ["${DB:-5432}:5432", "${CACHE}:6379", "${GONE}:1", "7:7"]},
    }
    env = {"WEB": "8000", "DB": "many", "CACHE": ""}
    assert ports._requested_host_ports(services, {"up": {}}, env) == (
        [("web", "x:y", None, "x:y"), ("db", "${DB:-5432}:5432", "DB", "many")],
        [("web", 8000, "WEB"), ("web", 5000, None), ("db", 7, None)],
    )


def test_ports_that_two_services_share() -> None:
    def one(name: str, port: int, how: str = "Running") -> PortMapping:
        return PortMapping(name, port, 80, "default", how)

    mapped = [
        one("a", 1),
        one("a", 1),
        one("b", 1),
        one("c", 1),
        one("d", 2),
        one("e", 1, "Stopped"),
    ]
    assert ports._detect_conflicts(mapped) == [("a", "b", 1), ("a", "c", 1), ("b", "c", 1)]


class FakeSocket:
    """A computer whose bind answers with an error number for an address family."""

    def __init__(self, answers: dict[int, int], options: list[tuple[int, ...]]) -> None:
        self.answers, self.options = answers, options

    def __call__(self, family: int, _kind: int) -> FakeSocket:
        self.family = family
        return self

    def __enter__(self) -> FakeSocket:
        return self

    def __exit__(self, *_error: object) -> None: ...

    def setsockopt(self, *option: int) -> None:
        self.options.append((self.family, *option))

    def bind(self, _address: tuple[str, int]) -> None:
        if problem := self.answers.get(self.family):
            raise OSError(problem, os.strerror(problem))


@pytest.mark.parametrize(
    ("answers", "free"),
    [
        ({}, True),
        ({socket.AF_INET: errno.EADDRINUSE}, False),
        ({socket.AF_INET6: errno.EADDRINUSE}, False),
        ({socket.AF_INET6: errno.EAFNOSUPPORT}, True),
        ({socket.AF_INET6: errno.EADDRNOTAVAIL}, True),
        ({socket.AF_INET: errno.EADDRNOTAVAIL}, False),
    ],
)
def test_a_port_is_free(
    monkeypatch: pytest.MonkeyPatch, answers: dict[int, int], free: bool
) -> None:
    options: list[tuple[int, ...]] = []
    monkeypatch.setattr(ports.socket, "socket", FakeSocket(answers, options))
    assert ports._is_host_port_available(5432) is free
    if free:
        # Without this the IPv6 socket also takes the IPv4 port, and every port looks taken.
        assert (socket.AF_INET6, socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1) in options


def test_list(shown: Shown, stack: SimpleNamespace, tmp_path: Path) -> None:
    stack.services = [
        service("web", "9000-9001:9000-9001", "3000:3000", default=True, profile="ui"),
        service("db", {"target": "all"}, {"target": 5432}),
        service("core", core=True),
        service("extra", profile="more"),
        service("wanted", profile="more"),
        service("up", profile="more"),
        service("out", core=True, profile="more"),
        service("paused"),
        service("odd"),
    ]
    stack.containers = [
        ("web", "running", "0.0.0.0:9000->9000/tcp, 0.0.0.0:80->3000/tcp"),
        ("db", "running", "[::]:15432->5432/tcp"),
        ("up", "running", "9000/tcp"),
        ("out", "running", "0.0.0.0:1->1/tcp"),
        ("paused", "paused", "0.0.0.0:1->1/tcp, 0.0.0.0:2->2/tcp"),
        ("odd", "", ""),
        ("mine", "exited", ""),
    ]
    (tmp_path / "phlo.yaml").write_text(
        "name: shop\nservices:\n  disabled: [out]\n  enabled: [wanted]\n"
        "  zed: {type: inline, image: zed, description: A tool}\n"
        "  mine: {type: inline, image: mine}\n  web: {environment: {A: b}}\n"
    )
    assert (
        shown(list_cmd)
        == """\
[0]

Package Services (installed):
  ✓ db                 Running    :15432  The db
  ✗ odd                Unknown            The odd
  ✗ out                Disabled           The out (disabled in phlo.yaml)
  ✗ paused             Paused     :1      The paused
  ✓ up                 Running            The up
    wanted             Stopped            The wanted
  ✓ web                Running    :80     The web

Custom Services (phlo.yaml):
  ✗ mine               Exited             Custom service: mine (inline)
    zed                Stopped            A tool (inline)

"""
    )
    assert shown(list_cmd, "--all").count("\n") == shown(list_cmd).count("\n") + 1
    assert stack.asked == [None] * 3


def test_list_as_json(shown: Shown, stack: SimpleNamespace, tmp_path: Path) -> None:
    stack.services = [
        service("web", "80:3000", default=True, depends_on=["db"]),
        service("db", core=True),
        service("out"),
    ]
    stack.containers = [("web", "running", ""), ("mine", "exited", "")]
    (tmp_path / "phlo.yaml").write_text(
        "name: shop\nservices:\n  disabled: [out]\n  mine: {type: inline, image: mine}\n"
    )
    assert (
        shown(list_cmd, "--json", "--backend", "docker")
        == """\
[0]
exit_code = 0
reason_code = null
status = "success"
data.0 = {"category": "core", "compose": {"labels": {}, "ports": []}, "core": false, "default": false, "depends_on": [], "description": "The out", "disabled": true, "env_vars": {}, "external": false, "inline": false, "name": "out", "profile": null, "running": false, "state": "stopped"}
data.1 = {"category": "core", "compose": {"labels": {}, "ports": ["80:3000"]}, "core": false, "default": true, "depends_on": ["db"], "description": "The web", "disabled": false, "env_vars": {}, "external": false, "inline": false, "name": "web", "profile": null, "running": true, "state": "running"}
data.2 = {"category": "custom", "compose": {}, "core": false, "default": true, "depends_on": [], "description": "Custom service: mine", "disabled": false, "env_vars": {}, "external": false, "inline": true, "name": "mine", "profile": null, "running": false, "state": "exited"}
"""
    )
    stack.problem = OSError("no engine")
    said = shown(list_cmd, "--json")
    assert 'status = "partial"\n' in said
    assert 'reason_code = "runtime_status_unavailable"\n' in said
    assert '"running": null, "state": "unknown"' in said


def test_list_without_an_engine(shown: Shown, stack: SimpleNamespace) -> None:
    stack.services = [service("web"), service("a-service-with-a-long-name")]
    stack.problem = OSError("no engine")
    assert (
        shown(list_cmd)
        == """\
[1]

Package Services (installed):
    a-service-with-a-long-name Unknown            The a-service-with-a-long-name
    web                        Unknown            The web

! Warning: Runtime status unavailable. Check your container backend and retry.
"""
    )


def test_list_without_services(shown: Shown, stack: SimpleNamespace) -> None:
    assert shown(list_cmd) == "[0]\n\n"
    stack.services = [service("core", core=True)]
    assert shown(list_cmd) == "[0]\n\n"


@pytest.mark.parametrize(
    ("published", "preferred", "port"),
    [
        ("", "80", ""),
        ("80/tcp", "80", ""),
        ("0.0.0.0:1->80/tcp", None, "1"),
        ("0.0.0.0:1->8080/tcp, [::]:2->80/tcp", "80", "2"),
        ("0.0.0.0:1->8080/tcp, [::]:2->80/tcp", "81", "1"),
        ("90/tcp, 3->4/tcp", None, "3"),
    ],
)
def test_the_port_that_a_list_shows(published: str, preferred: str | None, port: str) -> None:
    assert listing._external_port_for_container(published, preferred) == port


@pytest.fixture
def compose(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> SimpleNamespace:
    """What Compose answers about the stack, and the processes beside it."""
    state = SimpleNamespace(stdout="", returncode=0, asked=[], native={}, engine=True)

    def run(cmd: list[str], **_options: Any) -> SimpleNamespace:
        state.asked.append(cmd)
        return state

    def answers(_backend: str | None, _project: str) -> bool:
        return state.engine

    monkeypatch.setattr(status, "ensure_compose_project", lambda: tmp_path / ".phlo")
    monkeypatch.setattr(status, "require_container_backend", lambda _backend: None)
    monkeypatch.setattr(status, "_container_backend_available", answers)
    monkeypatch.setattr(status, "compose_base_cmd", lambda **_options: ["compose"])
    monkeypatch.setattr(status, "run_compose", run)
    monkeypatch.setattr(status, "_load_native_state", lambda _root: state.native)
    monkeypatch.setattr(status, "_pid_running", lambda pid: pid in (11, 22))
    return state


def test_status(shown: Shown, compose: SimpleNamespace) -> None:
    compose.stdout = "SERVICE\tSTATUS\tPORTS\n"
    assert (
        shown(status_cmd)
        == """\
[0]
SERVICE	STATUS	PORTS

No services are running.
Run: phlo services start
"""
    )
    compose.stdout += "db\tUp 2 hours\t5432/tcp\n"
    assert shown(status_cmd, "--service", "db,web") == "[0]\n" + compose.stdout
    compose.native = {"web": {"pid": 22}, "api": {"pid": 11}, "gone": {"pid": 3}, "odd": "x"}
    assert (
        shown(status_cmd)
        == """\
[0]
SERVICE	STATUS	PORTS
db	Up 2 hours	5432/tcp
api	Up (native, pid 11)
web	Up (native, pid 22)
"""
    )
    compose.stdout = ""
    assert (
        shown(status_cmd)
        == """\
[0]
SERVICE	STATUS
api	Up (native, pid 11)
web	Up (native, pid 22)
"""
    )
    table = ["--format", "table {{.Service}}\t{{.Status}}\t{{.Ports}}"]
    assert compose.asked[0] == ["compose", "ps", *table]
    assert compose.asked[1] == ["compose", "ps", "db", "web", *table]
    compose.returncode = 1
    assert (
        shown(status_cmd)
        == """\
[1]
! Error: Could not check service status.
!
! Run: phlo services status
"""
    )


def test_status_as_json(shown: Shown, compose: SimpleNamespace) -> None:
    assert (
        shown(status_cmd, "--json")
        == """\
[0]
exit_code = 0
next_steps = [{"command": "phlo services start", "when": "No services are running"}]
reason_code = null
status = "success"
"""
    )
    db = {"Service": "db", "Name": "shop-db-1", "State": "running", "Status": "Up", "Ports": "1"}
    compose.stdout = json.dumps(db)
    compose.native = {"web": {"pid": 22}}
    assert (
        shown(status_cmd, "--json")
        == """\
[0]
exit_code = 0
reason_code = null
status = "success"
data.0 = {"name": "shop-db-1", "ports": "1", "service": "db", "state": "running", "status": "Up"}
data.1 = {"name": "native pid 22", "native": true, "ports": [], "service": "web", "state": "running", "status": "Up (native, pid 22)"}
"""
    )
    assert compose.asked[0] == ["compose", "ps", "--format", "json"]
    compose.stdout = "3"
    assert '"errors": ["Could not parse container status output."]' in shown(status_cmd, "--json")


def test_status_without_an_engine(shown: Shown, compose: SimpleNamespace) -> None:
    compose.engine = False
    compose.native = {"web": {"pid": 22}, "api": {"pid": 11}}
    assert (
        shown(status_cmd)
        == """\
[0]
SERVICE	STATUS
api	Up (native, pid 11)
web	Up (native, pid 22)
"""
    )
    assert (
        shown(status_cmd, "--service", "web") == "[0]\nSERVICE\tSTATUS\nweb\tUp (native, pid 22)\n"
    )
    assert compose.asked == []
    compose.stdout = "db\tUp\n"
    # A service that is no process here is asked of the engine, not left out.
    assert "db\tUp\n" in shown(status_cmd, "--service", "web,db")


@pytest.mark.parametrize(
    ("said", "read"),
    [
        (" ", []),
        ("[]", []),
        ('{"Name": "a", "Ports": "80"}', [("a", "a", None, None, "80")]),
        ('{"service": "a", "name": "b", "state": "c", "status": "d"}', [("a", "b", "c", "d", [])]),
        (
            '{"Service": "a", "Container": "x", "Publishers": [1]}\n\n{"Service": "b"}',
            [("a", "x", None, None, [1]), ("b", None, None, None, [])],
        ),
    ],
)
def test_status_as_each_compose_says_it(said: str, read: list[tuple[Any, ...]]) -> None:
    assert [tuple(row.values()) for row in status._parse_compose_json_status(said)] == read


@pytest.mark.parametrize("said", ["3", "[1]", "nothing"])
def test_status_that_is_no_answer(said: str) -> None:
    with pytest.raises(json.JSONDecodeError):
        status._parse_compose_json_status(said)


@pytest.fixture
def without_containers(
    compose: SimpleNamespace, stack: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> SimpleNamespace:
    state = SimpleNamespace(in_containers=["trino"], stopped=["dagster"])
    for module in (ports, listing, status):
        monkeypatch.setattr(module, "runs_without_containers", lambda _root: True)
    compose.native = {"web": {"pid": 22}}
    monkeypatch.setattr(tool_containers, "running", lambda _root: state.in_containers)
    monkeypatch.setattr(containerless, "stopped", lambda _asked: state.stopped)
    monkeypatch.setattr(processes, "running", lambda _root: ["web"])
    extra = [service("web", "3000:3000", profile="more"), service("trino", "8080:8080")]
    monkeypatch.setattr(processes, "runnable", lambda: {one.name: one for one in extra})
    return state


def test_a_project_without_containers(
    shown: Shown, without_containers: SimpleNamespace, compose: SimpleNamespace
) -> None:
    assert (
        shown(status_cmd)
        == """\
[0]
SERVICE	STATUS
web	Up (native, pid 22)
trino	Up (in a container)
dagster	Stopped
"""
    )
    assert (
        shown(status_cmd, "--json")
        == """\
[0]
exit_code = 0
reason_code = null
status = "success"
data.0 = {"name": "native pid 22", "native": true, "ports": [], "service": "web", "state": "running", "status": "Up (native, pid 22)"}
data.1 = {"name": "trino", "ports": [], "service": "trino", "state": "running", "status": "Up (in a container)"}
data.2 = {"name": "dagster", "ports": [], "service": "dagster", "state": "exited", "status": "Stopped"}
"""
    )
    without_containers.stopped = []
    assert (
        shown(status_cmd, "--service", "trino")
        == """\
[0]
SERVICE	STATUS
trino	Up (in a container)
"""
    )
    assert (
        shown(list_cmd)
        == """\
[0]

Package Services (installed):
  ✓ trino              Running            The trino
  ✓ web                Running            The web

"""
    )
    assert (
        shown(ports_cmd)
        == """\
[0]
Service              Host Port    Container Port   Source     Status
----------------------------------------------------------------------
  trino              8080         8080             compose    Running
  web                3000         3000             compose    Running
"""
    )
    without_containers.in_containers, compose.native = [], {}
    assert (
        shown(status_cmd)
        == """\
[0]
This project has no services. Add one with: phlo services add observatory
"""
    )
    assert compose.asked == []
