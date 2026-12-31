"""``phlo services`` in a project that runs its services without containers.

The services here are small Python programs, so that starting, stopping and restarting
them is the real thing.
"""

from __future__ import annotations

import asyncio
import json
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import click
import httpx
import pytest
import yaml
from click.testing import CliRunner, Result
from phlo_testing.live import free_port

from phlo.backup.stack import StackError
from phlo.capabilities.registry import clear_capabilities
from phlo.cli.commands.services import (
    container_tools,
    containerless,
    first_start,
    processes,
    project_before,
    tool_containers,
)
from phlo.cli.commands.services import utils as service_utils
from phlo.cli.main import cli
from phlo.config.project import clear_config_cache, runs_without_containers
from phlo.config.project_secrets import read_project_secrets
from phlo.plugins.compose import native
from phlo.plugins.discovery.services import ServiceDefinition, ServiceDiscovery

pytestmark = pytest.mark.usefixtures("installed_once")

# Answers every request with the password it was started with, and notes being asked to stop.
_SERVER = """
import http.server, os, signal, sys
def stop(*_):
    print("asked to stop", flush=True)
    sys.exit(0)
signal.signal(signal.SIGTERM, stop)
class Answer(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers()
        self.wfile.write(os.environ.get("STORE_PASSWORD", "").encode())
    def log_message(self, *args): pass
print("serving", flush=True)
http.server.HTTPServer(("127.0.0.1", int(sys.argv[1])), Answer).serve_forever()
"""


def _service(name: str, port: str = "", **more: Any) -> ServiceDefinition:
    dev = {"cwd": "{project_root}", **more.pop("dev", {})}
    if port:
        dev["command"] = [sys.executable, "-c", _SERVER, f"${{{port}}}"]
        dev["health_check"] = f"http://127.0.0.1:${{{port}}}/"
    data = {"name": name, "description": name, "category": "core", "dev": dev, **more}
    return ServiceDefinition.from_dict(data, None)


@pytest.fixture
def services() -> dict[str, ServiceDefinition]:
    store_variables = {
        "STORE_PORT": {"default": str(free_port())},
        "STORE_PASSWORD": {"secret": True, "rotate": {"apply": "nowhere:nothing"}},
    }
    found = [
        _service(
            "store",
            "STORE_PORT",
            env_vars=store_variables,
            compose={"ports": ["${STORE_PORT}:5432"]},
            dev={"sets_at_start": ["STORE_PASSWORD"]},
        ),
        _service(
            "screen",
            "SCREEN_PORT",
            env_vars={"SCREEN_PORT": {"default": str(free_port())}},
            client_of=["orchestrator"],
            dev={"depends_on": ["store"]},
        ),
        _service(
            "runner",
            "RUNNER_PORT",
            orchestrator="dbos",
            env_vars={"RUNNER_PORT": {"default": str(free_port())}},
        ),
        _service("other-runner", "RUNNER_PORT", orchestrator="dagster"),
        _service("boxed"),
        _service("needs-boxed", "RUNNER_PORT", dev={"depends_on": ["boxed"]}),
    ]
    return {service.name: service for service in found}


async def _look_again_soon(_seconds: float, _sleep=asyncio.sleep) -> None:
    await _sleep(0.01)


@pytest.fixture
def project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, services: dict[str, ServiceDefinition]
) -> Iterator[Path]:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setattr(ServiceDiscovery, "discover", lambda self: dict(services))
    monkeypatch.setattr(
        "phlo.orchestrators.selection.active_orchestrator_name", lambda *_args: "dbos"
    )
    (tmp_path / "phlo.yaml").write_text(
        "format_version: 2\nname: shop\n# mine\ninfrastructure:\n  container_backend: none\n"
    )
    clear_config_cache()
    started: list[subprocess.Popen[str]] = []

    def popen(*args: Any, **options: Any) -> subprocess.Popen[str]:
        started.append(subprocess.Popen(*args, **options))
        return started[-1]

    monkeypatch.setattr(
        native, "subprocess", SimpleNamespace(**vars(subprocess) | {"Popen": popen})
    )
    # A start and a stop each look again after a quarter second; these processes take less.
    monkeypatch.setattr(
        native, "asyncio", SimpleNamespace(**vars(asyncio) | {"sleep": _look_again_soon})
    )
    monkeypatch.setattr(
        service_utils,
        "time",
        # reason: a real process needs real time to end; this only looks more often.
        SimpleNamespace(**vars(time) | {"sleep": lambda _seconds: time.sleep(0.01)}),
    )
    yield tmp_path
    processes.stop()
    for process in started:  # A command leaves its processes behind; this one outlives them.
        process.wait(10)
    clear_config_cache()
    clear_capabilities("event_source")  # They are DBOS's: the next test finds its own.


def _phlo(*args: str) -> Result:
    result = CliRunner().invoke(cli, list(args))
    if result.exception and not isinstance(result.exception, SystemExit):
        raise result.exception
    return result


def _running() -> set[str]:
    rows = json.loads(_phlo("services", "status", "--json").stdout)["data"]
    return {row["service"] for row in rows if row["state"] == "running"}


def _ask(port: str) -> str:
    return httpx.get(f"http://127.0.0.1:{port}/", trust_env=False).text


def test_a_service_comes_with_what_it_needs_and_what_runs_the_assets(services) -> None:
    found = processes.with_needs(["screen"], services, "dbos")
    assert [service.name for service in found] == ["store", "screen", "runner"]


@pytest.mark.parametrize(
    ("name", "message"),
    [("boxed", "boxed only runs in a container"), ("needs-boxed", "and needs-boxed needs it")],
)
def test_a_service_that_needs_a_container_is_refused(services, name: str, message: str) -> None:
    with pytest.raises(click.ClickException, match=message):
        processes.with_needs([name], services, "dbos")


def test_an_unknown_service_is_refused(services) -> None:
    with pytest.raises(click.ClickException, match="Unknown service: nothing"):
        processes.with_needs(["nothing"], services, "dbos")


def test_one_command_adds_and_starts_a_service_and_one_removes_it(project: Path) -> None:
    added = _phlo("services", "add", "screen")
    assert added.exit_code == 0, added.output
    text = (project / "phlo.yaml").read_text()
    assert "# mine" in text and yaml.safe_load(text)["services"]["enabled"] == ["screen"]
    assert _running() == {"store", "screen", "runner"}
    assert not (project / ".phlo" / "docker-compose.yml").exists()

    removed = _phlo("services", "remove", "screen", "--yes")
    assert removed.exit_code == 0, removed.output
    assert "Removed screen, store and runner" in removed.output
    assert _running() == set()
    assert "services" not in yaml.safe_load((project / "phlo.yaml").read_text())


def test_a_service_that_another_needs_is_not_removed(project: Path) -> None:
    _phlo("services", "add", "store")
    _phlo("services", "add", "screen")
    before = (project / "phlo.yaml").read_text()

    refused = _phlo("services", "remove", "store", "--yes")

    assert refused.exit_code != 0 and "Another enabled service needs store" in refused.output
    assert (project / "phlo.yaml").read_text() == before
    assert _running() == {"store", "screen", "runner"}


def test_the_api_alone_may_be_called(project: Path, services) -> None:
    port = {"PHLO_API_PORT": {"default": str(free_port())}}
    services["phlo-api"] = _service("phlo-api", "PHLO_API_PORT", env_vars=port)

    added = _phlo("services", "add", "phlo-api")

    assert added.exit_code == 0, added.output
    config = yaml.safe_load((project / "phlo.yaml").read_text())
    # Without this the API answers every request with 401.
    assert config["authentication"] and config["environments"]
    assert config["services"]["enabled"] == ["phlo-api"]
    assert "no sign-in" in added.output


def test_stopped_services_are_listed_and_start_again(project: Path) -> None:
    _phlo("services", "add", "screen")
    assert _phlo("services", "stop").exit_code == 0
    # A service gets to finish its writes: it is asked before it is made to.
    for name in ("store", "screen", "runner"):
        assert "asked to stop" in (project / ".phlo" / "native-logs" / f"{name}.log").read_text()
    assert _phlo("services", "status").output.count("· stopped") == 3
    assert _phlo("services", "start").exit_code == 0
    assert _running() == {"store", "screen", "runner"}
    listed = {item["name"]: item["state"] for item in _json("services", "list")}
    assert listed["store"] == "running" and "boxed" not in listed


def test_a_service_that_is_stopped_alone_stays_known_until_it_starts(project: Path) -> None:
    _phlo("services", "add", "screen")
    assert _phlo("services", "stop", "--service", "screen").exit_code == 0
    assert native.stopped_processes(project) == ["screen"]
    assert _running() == {"store", "runner"}

    # What it needs starts with it, and what runs keeps running.
    _phlo("services", "stop", "--service", "store")
    before = _pids(project)["runner"]
    assert _phlo("services", "start", "--service", "screen").exit_code == 0
    assert _running() == {"store", "screen", "runner"}
    assert (native.stopped_processes(project), _pids(project)["runner"]) == ([], before)

    # A restart is no stop, and neither is a removal.
    assert _phlo("services", "restart", "--service", "screen").exit_code == 0
    assert native.stopped_processes(project) == []
    _phlo("services", "stop")
    assert native.stopped_processes(project) == ["runner", "screen", "store"]
    _phlo("services", "remove", "screen", "--yes")
    assert native.stopped_processes(project) == []


def test_a_clone_starts_from_what_git_keeps(project: Path) -> None:
    """The secrets are committed encrypted; the settings beside them are not."""
    _phlo("services", "add", "screen", "--no-start")
    for path in sorted((project / ".phlo" / "overrides").rglob("*"), reverse=True):
        path.unlink()
    (project / ".phlo" / "overrides").rmdir()
    started = _phlo("services", "start")
    assert started.exit_code == 0, started.output
    assert _running() == {"store", "screen", "runner"}


def test_a_start_after_an_update_puts_roles_where_phlo_now_reads_them(project: Path) -> None:
    """A shop from before `access/` let nobody into Observatory once its packages were updated."""
    assert _phlo("services", "add", "store").exit_code == 0
    old = project / ".phlo" / "authorization"
    old.mkdir()
    (old / "roles.yaml").write_text("roles: {admin: {}}\n")
    (old / "policies.yaml").write_text("policies: []\n")

    started = _phlo("services", "start")

    assert started.exit_code == 0, started.output
    assert "who may do what went from .phlo/authorization/ to access/" in started.output
    assert (project / "access" / "roles.yaml").read_text() == "roles: {admin: {}}\n"
    assert (project / "access" / "policies.yaml").read_text() == "policies: []\n"
    assert not list(old.iterdir())

    # Roles that are already there are never replaced.
    (old / "roles.yaml").write_text("roles: {old: {}}\n")
    again = _phlo("services", "start")
    assert "Moved" not in again.output
    assert (project / "access" / "roles.yaml").read_text() == "roles: {admin: {}}\n"


def _with_old_folders(project: Path) -> dict[str, str]:
    old_folder = "workflows"
    old = {
        f"{old_folder}/ingestion/shop/orders.py": "import phlo\nfrom workflows.schemas.shop import Row\n",
        f"{old_folder}/schemas/shop.py": "class Row: ...\n",
        "phlo.toml": 'name = "shop"\n',
        ".phlo/authorization/policies.yaml": f"policies: [{{action: {'dataset'}.read}}]\n",
        "transforms/gold/revenue.sql": "select 1 as total\n",
    }
    for name, text in old.items():
        (project / name).parent.mkdir(parents=True, exist_ok=True)
        (project / name).write_text(text)
    return old


@pytest.mark.parametrize("command", ["start", "restart"])
def test_a_start_after_an_update_moves_the_code_to_where_phlo_now_reads_it(
    project: Path, command: str
) -> None:
    """The upgrade of an older phlo installs the new packages, and knows no more than that."""
    assert _phlo("services", "add", "store").exit_code == 0
    old = _with_old_folders(project)

    started = _phlo("services", command)

    assert started.exit_code == 0, started.output
    assert "the project's code is in domains/ now" in started.output
    assert not any((project / name).exists() for name in old if name != "phlo.toml")
    assert "from domains." in (project / "domains/shop/ingest/orders.py").read_text()
    assert "table.read" in (project / "access/policies.yaml").read_text()
    assert "Moving" not in _phlo("services", command).output


def test_a_start_that_fails_after_an_update_puts_the_code_back(project: Path, services) -> None:
    """The packages of before come back then, and they read the old folders."""
    assert _phlo("services", "add", "store").exit_code == 0
    assert _phlo("services", "stop").exit_code == 0
    old = _with_old_folders(project)
    services["store"].dev["command"] = [sys.executable, "-c", "raise SystemExit(1)"]

    failed = _phlo("services", "start")

    assert failed.exit_code != 0
    assert {name: (project / name).read_text() for name in old} == old
    assert not (project / "domains").exists()
    assert not (project / "access/policies.yaml").exists()


def test_a_service_that_was_too_slow_to_add_starts_with_more_time(project: Path, services) -> None:
    """What the message says to do works, although a failed add takes the service out again."""
    command = services["store"].dev["command"]
    services["store"].dev["command"] = [sys.executable, "-c", "import time; time.sleep(60)"]
    assert _phlo("services", "add", "store", "--no-start").exit_code == 0

    slow = _phlo("services", "start", "--ready-timeout", "1")

    assert slow.exit_code != 0
    assert "did not answer within 1 s" in slow.output
    assert "phlo services start --ready-timeout 600 (add a new service with --no-start" in (
        slow.output
    )
    services["store"].dev["command"] = command
    assert _phlo("services", "start", "--ready-timeout", "600").exit_code == 0
    assert _running() == {"store"}


def test_a_failed_add_puts_moved_roles_back(project: Path, services) -> None:
    assert _phlo("services", "add", "store").exit_code == 0
    old = project / ".phlo" / "authorization"
    old.mkdir()
    (old / "roles.yaml").write_text("roles: {admin: {}}\n")
    port = services["runner"].env_vars["RUNNER_PORT"]["default"]
    with socket.create_server(("127.0.0.1", int(port))):
        failed = _phlo("services", "add", "runner")

    assert failed.exit_code != 0
    # Nobody has to commit what went back.
    assert "Moved who may do what" not in failed.output
    assert (old / "roles.yaml").read_text() == "roles: {admin: {}}\n"
    assert not (project / "access" / "roles.yaml").exists()


def test_upgrading_generated_files_says_that_there_are_none(project: Path) -> None:
    result = _phlo("services", "upgrade")

    assert result.exit_code != 0
    assert "runs without containers" in result.output
    assert "phlo services start" in result.output
    assert "services init" not in result.output


def _json(*args: str) -> list[dict]:
    return json.loads(_phlo(*args, "--json").stdout)["data"]


def test_a_port_changed_in_phlo_yaml_is_used_by_the_next_start(project: Path) -> None:
    _phlo("services", "add", "store")
    port, config = free_port(), project / "phlo.yaml"
    config.write_text(config.read_text() + f"env:\n  STORE_PORT: '{port}'\n")
    clear_config_cache()
    assert _phlo("services", "restart").exit_code == 0
    assert _ask(str(port))
    [published] = _json("services", "ports")
    assert (published["service"], published["host_port"]) == ("store", port)


def test_a_rotated_credential_reaches_the_restarted_service(project: Path, services) -> None:
    _phlo("services", "add", "store")
    port = services["store"].env_vars["STORE_PORT"]["default"]
    old = read_project_secrets(project / ".phlo")["STORE_PASSWORD"]
    assert _ask(port) == old
    rotated = _phlo("secrets", "rotate", "STORE_PASSWORD", "--yes")
    assert rotated.exit_code == 0, rotated.output
    new = read_project_secrets(project / ".phlo")["STORE_PASSWORD"]
    assert new != old and _ask(port) == new


def test_a_port_another_program_uses_is_named_and_nothing_that_needs_it_starts(
    project: Path, services
) -> None:
    _phlo("services", "add", "screen", "--no-start")
    port = services["store"].env_vars["STORE_PORT"]["default"]
    import socket

    with socket.create_server(("127.0.0.1", int(port))):
        started = _phlo("services", "start")
    assert started.exit_code != 0
    assert f"another program uses port {port}" in started.output
    assert "✗ screen         needs store" in started.output
    assert _running() == {"runner"}


@pytest.mark.parametrize(
    "command",
    [
        ("services", "start", "--build"),
        ("services", "start", "--profile", "api"),
        ("services", "stop", "--volumes", "--yes"),
    ],
)
def test_options_for_containers_are_refused(project: Path, command: tuple[str, ...]) -> None:
    refused = _phlo(*command)
    assert refused.exit_code == 2
    assert "needs containers, and this project runs without them" in refused.output


def test_a_package_that_turns_out_to_need_containers_is_not_kept(
    project: Path, services, monkeypatch: pytest.MonkeyPatch
) -> None:
    boxed = services.pop("boxed")
    (project / "pyproject.toml").write_text("before")

    def install(_names: list[str], packages: list[str] | None = None) -> bool:
        (project / "pyproject.toml").write_text("after")
        (project / "uv.lock").write_text("new")
        services["boxed"] = boxed
        present["boxed-package"] = "1"
        return True

    present, removed = {"kept": "1"}, []
    monkeypatch.setattr(containerless, "install_service_packages", install)
    monkeypatch.setattr(project_before, "installed_packages", lambda: dict(present))
    monkeypatch.setattr(project_before, "uninstall", removed.extend)
    refused = _phlo("services", "add", "boxed")
    assert refused.exit_code != 0 and "only runs in a container" in refused.output
    assert (project / "pyproject.toml").read_text() == "before"
    assert not (project / "uv.lock").exists() and removed == ["boxed-package"]
    assert "boxed" not in (project / "phlo.yaml").read_text()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("infrastructure: {container_backend: none}", True),
        ("infrastructure: {container_backend: docker}", False),
        ("name: shop", False),
        ("name: [", False),
        ("- a list", False),
    ],
)
def test_which_projects_run_without_containers(tmp_path: Path, text: str, expected: bool) -> None:
    (tmp_path / "phlo.yaml").write_text(text)
    clear_config_cache()
    assert runs_without_containers(tmp_path) is expected


def test_a_missing_package_extra_is_noticed() -> None:
    assert containerless._installed("click")
    assert not containerless._installed("no-such-package-anywhere")


def test_a_changed_setting_is_seen_once_the_configuration_is_reloaded(tmp_path: Path) -> None:
    """A move rewrites phlo.yaml and then asks again, in the same process."""
    for backend in ("docker", "none", "docker"):
        (tmp_path / "phlo.yaml").write_text(f"infrastructure: {{container_backend: {backend}}}")
        clear_config_cache()
        assert runs_without_containers(tmp_path) is (backend == "none")


def test_a_service_needs_what_its_manifest_names_unless_dev_says_otherwise() -> None:
    known = {
        service.name: service
        for service in (
            _service("base", "PORT"),
            _service("plain", "PORT", depends_on=["base"]),
            _service("alone", "PORT", depends_on=["base"], dev={"depends_on": []}),
        )
    }
    assert [item.name for item in processes.with_needs(["plain"], known, "dbos")] == [
        "base",
        "plain",
    ]
    assert [item.name for item in processes.with_needs(["alone"], known, "dbos")] == ["alone"]


class _Engine:
    """A container engine that keeps what it was asked to run."""

    def __init__(self, root: Path) -> None:
        self.root, self.up, self.missing = root, set[str](), None
        self.fails, self.built = False, list[list[str]]()
        self.last_steps: Callable[[], None] = lambda: None

    def start(self, *, service_names: list[str], **_kwargs: object) -> None:
        if self.fails:
            raise first_start.NotStarted("notes did not start: no disk")
        self.up |= set(service_names)

    def finish(self, *, restart_processes: Callable[[], None], **_kwargs: object) -> None:
        """The restarts come first, then the last steps, which can ask a process something."""
        restart_processes()
        self.last_steps()

    def compose(self, command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        if "build" in command:
            self.built.append(command[command.index("build") + 1 :])
            return subprocess.CompletedProcess(command, int(self.fails), "", "")
        assert "down" in command, command
        self.up.clear()
        return subprocess.CompletedProcess(command, 0, "", "")

    def remove(self, _phlo_dir: Path, _project: str, names: list[str]) -> bool:
        self.up -= set(names)
        return True

    def file(self) -> dict[str, Any]:
        return yaml.safe_load((self.root / ".phlo" / "docker-compose.yml").read_text())["services"]


@pytest.fixture
def engine(
    project: Path, services: dict[str, ServiceDefinition], monkeypatch: pytest.MonkeyPatch
) -> _Engine:
    """An engine, and tools for it: one alone, and one that needs the store."""
    engine = _Engine(project)
    services["store"].dev["for_containers"] = {
        "image": "way:1",
        "compose": {"environment": {"STORE_PORT": "${STORE_PORT}"}},
    }
    services["screen"].env_vars["NOTES_URL"] = {"default": "http://notes:80"}
    card = {"title": "Notes", "does": "Write notes.", "group": "look", "add_as": "notebook"}
    more: dict[str, Any] = {"image": "notes:1", "default": False}
    services["notes"] = ServiceDefinition.from_dict(
        {
            "name": "notes",
            "description": "notes",
            "category": "core",
            "tool": card,
            "compose": {"ports": ["18090:80"]},
            "client_settings": {"orchestrator": {"environment": {"NOTES_ON": "yes"}}},
            **more,
        },
        None,
    )
    services["reader"] = ServiceDefinition.from_dict(
        {
            "name": "reader",
            "description": "reader",
            "category": "core",
            "tool": {"title": "Reader", "does": "Read the store.", "group": "look"},
            "depends_on": ["store"],
            **more,
        },
        None,
    )
    monkeypatch.setattr(container_tools, "why_no_containers", lambda: engine.missing)
    monkeypatch.setattr(container_tools, "engine", lambda: "docker")
    monkeypatch.setattr(container_tools, "start_new", engine.start)
    monkeypatch.setattr(container_tools, "finish_setup", engine.finish)
    monkeypatch.setattr(container_tools, "run_compose", engine.compose)
    monkeypatch.setattr(container_tools, "remove_containers", engine.remove)
    monkeypatch.setattr(tool_containers, "running_services", lambda *_args: sorted(engine.up))
    monkeypatch.setattr(containerless, "project_volumes", lambda *_args, **_kwargs: set())
    monkeypatch.setattr(containerless, "remove_new_volumes", lambda *_args, **_kwargs: None)
    return engine


def _pids(project: Path) -> dict[str, int]:
    state = json.loads((project / ".phlo" / "native-processes.json").read_text())
    return {name: entry["pid"] for name, entry in state.items()}


def test_a_tool_runs_in_a_container_beside_the_processes(project: Path, engine: _Engine) -> None:
    _phlo("services", "add", "screen")
    before = _pids(project)

    added = _phlo("services", "add", "notebook")  # The name that people type.

    assert added.exit_code == 0, added.output
    assert engine.up == {"notes"} and set(engine.file()) == {"notes"}
    assert _running() == {"store", "screen", "runner", "notes"}
    # Only the process that is told about the tool restarts.
    after = _pids(project)
    assert {name for name in before if before[name] != after[name]} == {"screen"}
    # And it finds the tool at its port here, not at its container's name.
    given = processes.native_service_values(project)("screen")
    assert given["NOTES_ON"] == "yes" and given["NOTES_URL"] == "http://127.0.0.1:18090"

    assert _phlo("services", "stop").exit_code == 0
    assert _running() == set()
    assert "notes" in native.stopped_processes(project)
    assert _phlo("services", "start").exit_code == 0
    assert _running() == {"store", "screen", "runner", "notes"}
    assert native.stopped_processes(project) == []
    _phlo("services", "stop", "--service", "notes")
    assert native.stopped_processes(project) == ["notes"]
    _phlo("services", "start", "--service", "notes")
    assert native.stopped_processes(project) == []

    removed = _phlo("services", "remove", "notebook", "--yes")
    assert removed.exit_code == 0, removed.output
    assert engine.up == set() and _running() == {"store", "screen", "runner"}
    assert not (project / ".phlo" / "docker-compose.yml").exists()


def test_a_command_gets_the_telemetry_settings_that_the_services_get(
    project: Path, engine: _Engine, services
) -> None:
    """`phlo run` runs the assets itself here, and not in a service that has them."""
    assert tool_containers.telemetry_environment(project) == {}
    assert _phlo("services", "add", "notes").exit_code == 0
    assert tool_containers.telemetry_environment(project) == {}

    endpoint = {"OTEL_EXPORTER_OTLP_ENDPOINT": "http://notes:80"}
    services["notes"].client_settings["telemetry"] = {"environment": endpoint}
    # Nothing listens there: the command would wait for it before it ends.
    assert tool_containers.telemetry_environment(project) == {}
    with socket.create_server(("127.0.0.1", 0)) as listening:
        port = listening.getsockname()[1]
        services["notes"].compose["ports"] = [f"{port}:80"]
        assert _phlo("services", "add", "notes").exit_code == 0
        given = tool_containers.telemetry_environment(project)

    assert given["OTEL_EXPORTER_OTLP_ENDPOINT"].endswith(f":{port}")


def test_a_process_that_only_names_a_tool_restarts_with_it(
    project: Path, engine: _Engine, services
) -> None:
    services["notes"] = replace(services["notes"], client_settings={})
    _phlo("services", "add", "screen")
    before = _pids(project)
    _phlo("services", "add", "notes")
    with_tool = _pids(project)
    _phlo("services", "remove", "notes", "--yes")
    after = _pids(project)
    assert before["screen"] != with_tool["screen"] != after["screen"]
    assert before["store"] == with_tool["store"] == after["store"]


def test_a_process_knows_a_tool_before_the_last_steps_of_its_setup(
    project: Path, engine: _Engine
) -> None:
    _phlo("services", "add", "screen")
    before = _pids(project)
    seen: list[dict[str, int]] = []

    def fails() -> None:
        seen.append(_pids(project))
        raise first_start.NotStarted("notes has no tables")

    engine.last_steps = fails
    failed = _phlo("services", "add", "notes")

    assert failed.exit_code == 1 and "Nothing in the project was changed." in failed.output
    assert seen[0]["screen"] != before["screen"] and seen[0]["store"] == before["store"]
    # It got its old settings back.
    after = _pids(project)
    assert after["screen"] != seen[0]["screen"] and after["store"] == before["store"]
    assert _running() == {"store", "screen", "runner"}


def test_a_port_that_the_engine_picks_is_not_guessed(services) -> None:
    notes = ServiceDefinition.from_dict(
        {"name": "notes", "description": "notes", "category": "core"}, None
    )
    here = tool_containers.with_addresses_here(
        {"URL": "http://notes:80"}, [notes], {"notes": {"ports": ["127.0.0.1::80"]}}
    )
    assert here == {"URL": "http://notes:80"}


def test_ctrl_c_stops_the_tools_that_were_started_too(
    project: Path, engine: _Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _phlo("services", "add", "notes", "--no-start")
    _phlo("services", "add", "store", "--no-start")

    def interrupted(_seconds: float) -> None:
        assert _running() == {"store", "notes"}
        raise KeyboardInterrupt

    monkeypatch.setattr(processes, "time", SimpleNamespace(sleep=interrupted, time=time.time))
    done = _phlo("services", "start", "--no-detach")
    assert done.exit_code == 0, done.output
    assert engine.up == set() and _running() == set()


def test_a_tool_reaches_a_process_by_its_service_name(project: Path, engine: _Engine) -> None:
    added = _phlo("services", "add", "reader")
    assert added.exit_code == 0, added.output
    # The store is a process, and what has its name in a container only leads to it.
    assert set(engine.file()) == {"store", "reader"} and engine.file()["store"]["image"] == "way:1"
    assert _running() == {"store", "reader"}
    assert tool_containers.names(project) == ["reader"]
    # The way stays for as long as a tool needs it.
    _phlo("services", "add", "notebook")
    _phlo("services", "remove", "reader", "--yes")
    assert engine.up == {"notes"} and _running() == {"notes"}


def test_a_tool_without_docker_is_refused_before_anything_changes(
    project: Path, engine: _Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    _phlo("services", "add", "store")
    engine.missing = "Neither is installed here."
    monkeypatch.setattr(containerless, "_install", lambda _names: pytest.fail("installed"))
    # The audit log says who tried, so it does grow.
    log = project / ".phlo" / "audit"
    before = {
        path: path.read_bytes()
        for path in project.rglob("*")
        if path.is_file() and log not in path.parents
    }

    refused = _phlo("services", "add", "notes")

    assert refused.exit_code == 1
    assert "Notes runs in a container, which needs Docker or Podman" in refused.output
    assert "Neither is installed here." in refused.output
    assert {path: path.read_bytes() for path in before} == before and _running() == {"store"}
    assert json.loads(_phlo("services", "add", "notes", "--check", "--json").stdout)["data"][
        "no_containers"
    ]


def test_without_such_a_tool_nothing_asks_for_an_engine(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def asked(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("asked for a container engine")

    monkeypatch.setattr("phlo.infrastructure.container_backend.select_container_backend", asked)
    for command in (
        ("add", "screen"),
        ("status",),
        ("list",),
        ("ports",),
        ("tools",),
        ("restart",),
        ("stop",),
        ("start",),
        ("remove", "screen", "--yes"),
    ):
        done = _phlo("services", *command)
        assert done.exit_code == 0, done.output


def test_build_makes_the_images_of_tools(project: Path, engine: _Engine, services) -> None:
    services["notes"] = replace(services["notes"], build={"context": "./notes"})
    _phlo("services", "add", "notes")
    assert engine.built == []

    started = _phlo("services", "start", "--build", "--service", "notes")
    assert started.exit_code == 0, started.output
    assert _phlo("services", "restart", "--build").exit_code == 0
    assert engine.built == [["notes"], ["notes"]]
    # A process has no image to build.
    refused = _phlo("services", "start", "--build", "--service", "store")
    assert refused.exit_code == 2 and "--build needs containers" in refused.output

    engine.fails = True
    failed = _phlo("services", "start", "--build")
    assert failed.exit_code == 1 and "✗ Could not build notes" in failed.output
    assert "✗ Build the images" in failed.output


@pytest.mark.parametrize("clears", [True, False])
def test_a_tool_that_does_not_start_leaves_the_project_as_it_was(
    project: Path, engine: _Engine, monkeypatch: pytest.MonkeyPatch, clears: bool
) -> None:
    _phlo("services", "add", "screen")
    before = (project / "phlo.yaml").read_bytes()
    engine.fails = True
    if not clears:  # The engine went away in between.
        gone = subprocess.CompletedProcess([], 1, "", "")
        monkeypatch.setattr(container_tools, "run_compose", lambda *_args, **_kwargs: gone)

    failed = _phlo("services", "add", "notes")

    assert failed.exit_code == 1
    assert "no disk" in failed.output and "Nothing in the project was changed." in failed.output
    assert ("Could not stop notes" in failed.output) is not clears
    assert (project / "phlo.yaml").read_bytes() == before
    assert not (project / ".phlo" / "docker-compose.yml").exists()
    assert _running() == {"store", "screen", "runner"}


def test_a_tool_that_is_of_no_use_here_says_why(project: Path, engine: _Engine, services) -> None:
    services["notes"] = replace(
        services["notes"],
        tool=replace(services["notes"].tool, no_use_without_containers="It shows containers."),
    )
    refused = _phlo("services", "add", "notes")
    assert refused.exit_code != 0
    assert "Notes does not work in this lakehouse. It shows containers." in refused.output


def test_processes_and_tools_are_one_stack(project: Path, engine: _Engine, monkeypatch) -> None:
    _phlo("services", "add", "notes")
    _phlo("services", "add", "store")
    asked: list[object] = []

    class Containers:
        def wait_healthy(self, names: list[str], _timeout: float) -> list[str]:
            asked.append(names)
            return names

        def last_words(self, name: str) -> list[str]:
            return [f"{name} wrote this"]

    monkeypatch.setattr(tool_containers, "stack", lambda _root: Containers())
    stack = containerless.ProcessStack(project)
    assert stack.running_services() == ["notes", "store"]
    assert stack.wait_healthy(["notes", "store"], 1) == ["notes"] and asked == [["notes"]]
    assert stack.last_words("notes") == ["notes wrote this"]
    assert stack.last_words("store") == ["serving"]
    stack.stop(["notes"])
    assert engine.up == set() and stack.running_services() == ["store"]
    stack.start(["notes"])
    assert stack.running_services() == ["notes", "store"]
    engine.fails = True
    with pytest.raises(StackError, match="no disk"):
        stack.start(["notes"])
