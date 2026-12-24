"""``phlo services`` in a project that runs its services without containers.

The services here are small Python programs, so that starting, stopping and restarting
them is the real thing.
"""

from __future__ import annotations

import json
import socket
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import click
import httpx
import pytest
import yaml
from click.testing import CliRunner, Result
from phlo_testing.live import free_port

from phlo.capabilities.registry import clear_capabilities
from phlo.cli.commands.services import containerless, processes, project_before
from phlo.cli.main import cli
from phlo.config.project import clear_config_cache, runs_without_containers
from phlo.config.project_secrets import read_project_secrets
from phlo.plugins.compose import native
from phlo.plugins.discovery.services import ServiceDefinition, ServiceDiscovery

# Answers every request with the password it was started with.
_SERVER = """
import http.server, os, sys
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
    assert "This removes store, screen, runner" in removed.output
    assert _running() == set()
    assert "services" not in yaml.safe_load((project / "phlo.yaml").read_text())


def test_the_api_alone_may_be_called(project: Path, services) -> None:
    port = {"PHLO_API_PORT": {"default": str(free_port())}}
    services["phlo-api"] = _service("phlo-api", "PHLO_API_PORT", env_vars=port)

    added = _phlo("services", "add", "phlo-api")

    assert added.exit_code == 0, added.output
    config = yaml.safe_load((project / "phlo.yaml").read_text())
    # Without this the API answers every request with 401.
    assert config["authentication"] and config["environments"]
    assert config["services"]["enabled"] == ["phlo-api"]
    assert "No sign-in" in added.output


def test_stopped_services_are_listed_and_start_again(project: Path) -> None:
    _phlo("services", "add", "screen")
    assert _phlo("services", "stop").exit_code == 0
    assert _phlo("services", "status").output.count("Stopped") == 3
    assert _phlo("services", "start").exit_code == 0
    assert _running() == {"store", "screen", "runner"}
    listed = {item["name"]: item["state"] for item in _json("services", "list")}
    assert listed["store"] == "running" and "boxed" not in listed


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
    assert "Moved who may do what from .phlo/authorization/ to access/" in started.output
    assert (project / "access" / "roles.yaml").read_text() == "roles: {admin: {}}\n"
    assert (project / "access" / "policies.yaml").read_text() == "policies: []\n"
    assert not list(old.iterdir())

    # Roles that are already there are never replaced.
    (old / "roles.yaml").write_text("roles: {old: {}}\n")
    again = _phlo("services", "start")
    assert "Moved" not in again.output
    assert (project / "access" / "roles.yaml").read_text() == "roles: {admin: {}}\n"


def test_a_failed_add_puts_moved_roles_back(project: Path, services) -> None:
    assert _phlo("services", "add", "store").exit_code == 0
    old = project / ".phlo" / "authorization"
    old.mkdir()
    (old / "roles.yaml").write_text("roles: {admin: {}}\n")
    port = services["runner"].env_vars["RUNNER_PORT"]["default"]
    with socket.create_server(("127.0.0.1", int(port))):
        failed = _phlo("services", "add", "runner")

    assert failed.exit_code != 0
    assert "Moved who may do what" in failed.output
    assert (old / "roles.yaml").read_text() == "roles: {admin: {}}\n"
    assert not (project / "access" / "roles.yaml").exists()


@pytest.mark.parametrize("command", [("services", "upgrade"), ("upgrade", "plan")])
def test_upgrading_generated_files_says_that_there_are_none(
    project: Path, command: tuple[str, ...]
) -> None:
    result = _phlo(*command)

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
    assert f"{port} is in use by another program" in started.output
    assert "Not starting screen: it needs store" in started.output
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
