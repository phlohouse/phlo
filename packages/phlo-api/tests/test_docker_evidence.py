"""What Docker says about the services: over its socket, through its program, and when it won't."""

from __future__ import annotations

import http.server
import json
import socketserver
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from phlo_api.observatory_api import observatory_services as services
from phlo_api.observatory_api.service_payloads import DockerPayloadError

if TYPE_CHECKING:
    from collections.abc import Iterator


def container(name: str, state: str = "running", status: str = "Up", **labels: str) -> dict:
    return {
        "Id": f"id-{name}",
        "Names": [f"/{name}"],
        "State": state,
        "Status": status,
        "Labels": {
            "com.docker.compose.project": labels.pop("project", "lake"),
            **({"com.docker.compose.service": labels["service"]} if "service" in labels else {}),
        },
    }


class Engine:
    """A Docker engine behind a Unix socket, which answers each path as a test sets it."""

    def __init__(self, path: Path) -> None:
        self.answers: dict[str, tuple[int, bytes]] = {}
        self.asked: list[str] = []
        engine = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self) -> None:
                engine.asked.append(self.path)
                path = self.path.partition("?")[0]
                status, body = engine.answers.get(path, (404, b"{}"))
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def address_string(self) -> str:
                return "socket"

            def log_message(self, *_args: Any) -> None:
                pass

        self.server = socketserver.ThreadingUnixStreamServer(str(path), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, args=(0.01,))
        self.thread.start()

    def say(self, path: str, body: Any, status: int = 200) -> None:
        self.answers[path] = (
            status,
            body if isinstance(body, bytes) else json.dumps(body).encode(),
        )

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()


@pytest.fixture
def path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    # A Unix socket's path may hold only about 100 characters, so it is named from its folder.
    monkeypatch.chdir(tmp_path)
    return Path("docker.sock")


@pytest.fixture
def engine(path: Path) -> Iterator[Engine]:
    engine = Engine(path)
    yield engine
    engine.close()


@pytest.fixture(autouse=True)
def alone(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """No Docker of the computer that runs the tests, and none given up on by another test."""
    monkeypatch.setattr(services, "_DOCKER_CLI_DISABLED", False)
    monkeypatch.setattr(services, "docker_cli_path", lambda: None)
    monkeypatch.setattr(services, "DOCKER_SOCKET", str(tmp_path / "none.sock"))
    monkeypatch.setenv("HOME", str(tmp_path))
    for name in ("DOCKER_HOST", "COMPOSE_PROJECT_NAME", "PHLO_COMPOSE_PROJECT", "HOSTNAME"):
        monkeypatch.delenv(name, raising=False)


class Program:
    """The ``docker`` program, which prints what a test sets."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.ran: list[list[str]] = []
        self.answer: Any = (0, "")
        monkeypatch.setattr(services, "docker_cli_path", lambda: "/bin/docker")
        monkeypatch.setattr(services, "docker_context_socket", lambda: None)
        monkeypatch.setattr(services.subprocess, "run", self._run)

    def _run(self, command: list[str], **options: Any) -> Any:
        assert options["timeout"] == services.DOCKER_PS_TIMEOUT_SECONDS
        self.ran.append(command)
        if isinstance(self.answer, Exception):
            raise self.answer
        code, said = self.answer
        return SimpleNamespace(
            returncode=code, stdout=said if isinstance(said, str) else json.dumps(said)
        )


@pytest.fixture
def program(monkeypatch: pytest.MonkeyPatch) -> Program:
    return Program(monkeypatch)


# -- the socket ----------------------------------------------------------------------------------------


def test_containers_are_listed_over_the_socket_that_docker_host_names(
    engine: Engine, path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DOCKER_HOST", f"unix://{path}")
    engine.say("/containers/json", [container("lake-trino-1", service="trino")])
    [found] = services.load_docker_containers("lake")
    assert (found.name, found.state) == ("lake-trino-1", "running")
    [asked] = engine.asked
    assert asked.startswith("/containers/json?all=1&filters=")
    assert "com.docker.compose.project%3Dlake" in asked
    services.load_docker_containers()
    assert engine.asked[1] == "/containers/json?all=1"


@pytest.mark.parametrize(
    ("status", "body", "raised"),
    [(200, b"{}", "must be an array"), (200, b"<html>", "invalid JSON"), (500, b"[1]", None)],
)
def test_a_list_that_is_no_list_is_not_an_empty_one(
    engine: Engine,
    path: Path,
    monkeypatch: pytest.MonkeyPatch,
    status: int,
    body: bytes,
    raised: Any,
) -> None:
    monkeypatch.setenv("DOCKER_HOST", f"unix://{path}")
    engine.say("/containers/json", body, status)
    if raised is None:
        assert services.load_docker_containers() == []
        return
    with pytest.raises(DockerPayloadError, match=raised):
        services.load_docker_containers()


def test_a_socket_that_says_nothing_has_no_answer(engine: Engine, path: Path) -> None:
    engine.say("/empty", b"")
    assert services.docker_socket_json("/empty", str(path)) is None
    engine.say("/one", {"a": 1}, 399)
    assert services.docker_socket_json("/one", str(path)) == {"a": 1}
    engine.say("/one", {"a": 1}, 400)
    assert services.docker_socket_json("/one", str(path)) is None
    assert services.docker_socket_json("/one", str(path) + ".gone") is None


def test_each_socket_is_named_once(path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path.touch()
    monkeypatch.setattr(services, "DOCKER_SOCKET", str(path))
    monkeypatch.setenv("DOCKER_HOST", f"unix://{path}")
    assert services.docker_socket_candidates() == [str(path)]
    monkeypatch.setenv("DOCKER_HOST", "unix://")
    assert services.docker_socket_candidates() == [str(path)]
    monkeypatch.setenv("DOCKER_HOST", "tcp://remote:2375")
    assert services.docker_socket_candidates() == [str(path)]


def test_containers_are_inspected_over_one_socket(engine: Engine, path: Path) -> None:
    engine.say("/containers/a%2Fb/json", {"RestartCount": 3, "State": {"Status": "running"}})
    found = services.docker_socket_inspect(str(path), ["a/b", "gone"])
    assert found is not None
    assert {name: item.restart_count for name, item in found.items()} == {"a/b": 3}
    engine.say("/containers/c/json", {}, 500)
    assert services.docker_socket_inspect(str(path), ["a/b", "c"]) is None
    engine.say("/containers/c/json", b"half")
    with pytest.raises(DockerPayloadError, match="invalid JSON"):
        services.docker_socket_inspect(str(path), ["c"])
    assert services.docker_socket_inspect(str(path) + ".gone", ["c"]) is None


def test_the_project_of_the_container_that_phlo_runs_in_is_found(
    engine: Engine, path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ours = container("lake-api-1", service="api")
    assert services.current_compose_project([ours]) is None
    monkeypatch.setenv("HOSTNAME", "id-lake")
    assert services.current_compose_project([ours]) == "lake"
    # One that is not in the list is asked about.
    ask = services.docker_socket_json
    monkeypatch.setattr(services, "docker_socket_json", lambda asked: ask(asked, str(path)))
    engine.say(
        "/containers/id-lake/json",
        {"Config": {"Labels": {"com.docker.compose.project": "pond"}}, "State": {}},
    )
    assert services.current_compose_project([]) == "pond"
    engine.answers.clear()
    assert services.current_compose_project([]) is None


# -- the program ---------------------------------------------------------------------------------------


def test_the_program_is_not_waited_for_twice(program: Program) -> None:
    program.answer = subprocess.TimeoutExpired("docker", 10)
    assert services.docker_ps_containers() is None
    assert services.docker_ps_containers() is None
    assert len(program.ran) == 1


@pytest.mark.parametrize("answer", [OSError("gone"), (1, "[]")])
def test_a_program_that_fails_is_asked_again(program: Program, answer: Any) -> None:
    program.answer = answer
    assert services.docker_ps_containers("label=a") is None
    program.answer = (
        0,
        '\n{"ID": "1", "Names": "lake-trino-1", "State": "running", "Labels": "a=b"}\n  \n',
    )
    found = services.docker_ps_containers("label=a")
    assert found is not None
    assert [(item.id, item.labels) for item in found] == [("1", {"a": "b"})]
    assert program.ran[1] == [
        "/bin/docker",
        "ps",
        "-a",
        "--filter",
        "label=a",
        "--format",
        "{{json .}}",
    ]
    program.answer = (0, "not json")
    with pytest.raises(DockerPayloadError, match="invalid JSON"):
        services.docker_ps_containers()


@pytest.mark.parametrize(
    "answer", [OSError("gone"), subprocess.TimeoutExpired("docker", 10), (1, ""), (1, " \n")]
)
def test_containers_that_cannot_be_inspected_are_left_out(program: Program, answer: Any) -> None:
    program.answer = answer
    assert services.docker_inspect_containers(["a"]) == {}


@pytest.mark.parametrize(
    ("answer", "said"),
    [
        ((0, "half"), "invalid JSON"),
        ((0, {"Id": "a"}), "one entry for each"),
        ((0, [{"Id": "a"}]), "one entry for each"),
        ((0, [{"Id": "a"}] * 3), "one entry for each"),
    ],
)
def test_an_inspection_that_does_not_add_up_is_refused(
    program: Program, answer: Any, said: str
) -> None:
    program.answer = answer
    with pytest.raises(DockerPayloadError, match=said):
        services.docker_inspect_containers(["a", "b"])


def test_a_container_that_went_meanwhile_does_not_shift_the_others(program: Program) -> None:
    program.answer = (1, [{"Id": "bbb", "RestartCount": 2, "State": {}}])
    found = services.docker_inspect_containers(["a", "b", "b", ""])
    assert {name: item.restart_count for name, item in found.items()} == {"b": 2}
    assert program.ran == [["/bin/docker", "inspect", "--type", "container", "a", "b"]]
    program.ran.clear()
    assert services.docker_inspect_containers(["", ""]) == {}
    assert program.ran == []


def test_without_docker_nothing_is_known() -> None:
    assert services.docker_inspect_containers(["a"]) == {}
    assert services.docker_ps_containers() is None
    assert services.load_docker_containers() == []


def test_the_program_is_looked_for_beside_the_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.undo()
    monkeypatch.setattr(services.shutil, "which", lambda name: None)
    here = tmp_path / "docker"
    monkeypatch.setattr(services, "DOCKER_CLI_CANDIDATES", ("docker", str(here)))
    assert services.docker_cli_path() is None
    here.touch()
    assert services.docker_cli_path() == str(here)
    monkeypatch.setattr(services.shutil, "which", lambda name: f"/path/{name}")
    assert services.docker_cli_path() == "/path/docker"


# -- what it means --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("state", "said", "status", "health"),
    [
        ("running", "Up 2 hours (healthy)", "running", "ok"),
        ("running", "Up 2 hours", "running", "unknown"),
        ("running", "Up 2 hours (unhealthy)", "unhealthy", "error"),
        ("running", "Up 2 seconds (health: starting)", "starting", "warning"),
        ("created", "", "starting", "warning"),
        ("restarting", "Restarting (1)", "starting", "warning"),
        ("exited", "Exited (0) 2 hours ago", "stopped", "ok"),
        ("exited", "Exited (1) 2 hours ago", "stopped", "warning"),
        ("dead", "", "stopped", "warning"),
        ("paused", "", "unknown", "unknown"),
    ],
)
def test_every_state_of_a_container_has_its_status(
    state: str, said: str, status: str, health: str
) -> None:
    found, seen = services.docker_status_from_container(container("a", state, said))
    assert (found, seen.state) == (status, health)
    assert seen.message == (said or (None if state == "paused" else state))


@pytest.mark.parametrize(
    ("health", "evidence", "state", "message"),
    [
        ("ok", {}, "ok", "Up"),
        ("ok", {"restart_count": 0}, "ok", "Up"),
        ("ok", {"restart_count": 1}, "warning", "Up; restarted 1 times."),
        ("unknown", {"restart_count": 1}, "unknown", "Up"),
        ("ok", {"exit_code": 137}, "warning", "Up; recent container kill detected."),
        (
            "unknown",
            {"recent_health_exit_codes": [1, 137]},
            "warning",
            "Up; recent container kill detected.",
        ),
        ("error", {"exit_code": 137, "restart_count": 4}, "error", "Up"),
    ],
)
def test_kills_and_restarts_show_in_the_health(
    health: Any, evidence: dict[str, Any], state: str, message: str
) -> None:
    seen = services.health_with_runtime_evidence(
        services.ObservatoryHealth(state=health, message="Up"), evidence
    )
    assert (seen.state, seen.message) == (state, message)


def test_a_service_shows_the_evidence_of_the_container_that_it_shows(
    program: Program, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COMPOSE_PROJECT_NAME", "lake")
    containers = [
        container("lake-trino-1", status="Up (healthy)", service="trino"),
        container("lake-trino-2", "exited", "Exited (1)", service="trino"),
        container("pond-trino-1", status="Up (unhealthy)", service="trino", project="pond"),
    ]
    program.answer = (
        0,
        [
            {"Id": "id-lake-trino-1", "RestartCount": 0, "State": {"ExitCode": 0}},
            {"Id": "id-lake-trino-2", "RestartCount": 9, "State": {"ExitCode": 1}},
        ],
    )
    [trino] = [item for item in services.load_services(tmp_path, containers) if item.id == "trino"]
    assert (trino.status, trino.health.state) == ("running", "ok")
    assert (trino.metadata["exit_code"], trino.metadata["restart_count"]) == (0, 0)


@pytest.mark.parametrize(
    ("name", "found"),
    [("lake-phlo-api-1", "phlo-api"), ("api", "api"), ("lake-api-2", None), ("xapi-1", None)],
)
def test_a_name_belongs_to_the_longest_service_in_it(name: str, found: str | None) -> None:
    assert services.service_name_from_container(name, {"api", "phlo-api"}) == found


@pytest.mark.parametrize(
    ("port", "link"),
    [
        ("8080:80", ":8080"),
        ("127.0.0.1:8080:80", ":8080"),
        ("0.0.0.0:8080:80", ":8080"),
        ("${WEB_PORT:-8081}:80", ":8081"),
        ("127.0.0.1:${WEB_PORT:-8081}:80", ":8081"),
        ("${WEB_PORT}:80", None),
        ("80", None),
        (80, None),
    ],
)
def test_a_published_port_gets_a_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, port: Any, link: str | None
) -> None:
    monkeypatch.setattr(services, "load_project_env", dict)
    (tmp_path / ".phlo").mkdir()
    (tmp_path / ".phlo/docker-compose.yml").write_text(
        json.dumps({"services": {"web": {"ports": [port]}}})
    )
    from_file = services.service_links_from_compose(tmp_path, "web")
    from_definition = services.service_links_from_definition(
        SimpleNamespace(compose={"ports": [port]})
    )
    assert from_file == from_definition
    assert [item.label for item in from_file] == ([link] if link else [])


@pytest.mark.parametrize("text", ["- a", "services: [a]", "services: {a", "", "a: 1"])
def test_a_compose_file_that_names_no_services_configures_none(tmp_path: Path, text: str) -> None:
    assert services.configured_compose_services(tmp_path) == set()
    (tmp_path / ".phlo").mkdir()
    (tmp_path / ".phlo/docker-compose.yml").write_text(text)
    assert services.configured_compose_services(tmp_path) == set()
    assert services.service_links_from_compose(tmp_path, "a") == []


@pytest.mark.parametrize(
    ("folder", "name", "project"),
    [
        ("shop", None, "shop"),
        ("My_Shop", None, "my-shop"),
        ("shop", "lake", "lake"),
        ("shop", "My Lakehouse", "my-lakehouse"),
    ],
)
def test_the_stack_is_looked_for_under_the_name_that_it_was_started_with(
    tmp_path: Path, folder: str, name: str | None, project: str
) -> None:
    root = tmp_path / folder
    (root / ".phlo").mkdir(parents=True)
    if name:
        (root / "phlo.yaml").write_text(f"name: {name}\n")
    # Without a stack there is nothing to name.
    assert services.project_compose_name(root) is None
    assert services.project_compose_name(None) is None
    (root / ".phlo/docker-compose.yml").write_text("services: {}")
    assert services.project_compose_name(root) == project
