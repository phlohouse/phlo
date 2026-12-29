"""Tests for "phlo services restart": refuses to run before services are initialized.

Verifies the uninitialized-project failure and that an initialized compose
project restarts through the compose preflight path.
"""

from __future__ import annotations

from subprocess import CompletedProcess

import pytest
from click.testing import CliRunner

from phlo.cli.commands.services.restart import restart_cmd
from phlo.plugins.compose.native import note_stopped

pytestmark = pytest.mark.usefixtures("installed_once")


def test_services_restart_requires_initialized_services(monkeypatch, tmp_path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "phlo.cli.commands.services.restart.require_container_backend",
        lambda *_args, **_kwargs: None,
    )

    result = CliRunner().invoke(restart_cmd)

    assert result.exit_code == 1
    assert "phlo services have not been initialized" in result.output
    assert "Run: phlo services init" in result.output


def test_services_restart_uses_compose_project_preflight(monkeypatch, tmp_path) -> None:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / "docker-compose.yml").write_text("services:\n  postgres: {}\n")
    (phlo_dir / ".env").write_text("")
    monkeypatch.chdir(tmp_path)

    calls: list[list[str]] = []

    def _fake_run_compose(
        cmd: list[str],
        *,
        check: bool = False,
        capture_output: bool = False,
    ) -> CompletedProcess:
        calls.append(cmd)
        return CompletedProcess(cmd, 0)

    monkeypatch.setattr(
        "phlo.cli.commands.services.restart.require_container_backend",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        "phlo.cli.commands.services.restart.ensure_compose_project",
        lambda: phlo_dir,
    )
    monkeypatch.setattr("phlo.cli.commands.services.restart.get_project_name", lambda: "demo")
    monkeypatch.setattr("phlo.cli.commands.services.restart.run_compose", _fake_run_compose)
    monkeypatch.setattr(
        "phlo.cli.commands.services.restart._wait_for_services_ready", lambda **_kwargs: None
    )

    result = CliRunner().invoke(restart_cmd, ["--backend", "podman"])

    assert result.exit_code == 0, result.output
    # Restart is composed of exactly two backend invocations: a full project
    # down, then up -d. The chosen backend prefixes both commands.
    assert len(calls) == 2
    assert calls[0][:2] == ["podman", "compose"]
    assert calls[0][-1] == "down"
    assert calls[1][:2] == ["podman", "compose"]
    assert calls[1][-2:] == ["up", "-d"]


def _restart_project(monkeypatch, tmp_path, *, enabled: str = "") -> tuple[list[list[str]], list]:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / "docker-compose.yml").write_text(
        "services:\n"
        "  postgres: {}\n"
        "  notebooks: {profiles: [notebooks]}\n"
        "  grafana: {profiles: [observability]}\n"
    )
    (phlo_dir / ".env").write_text("")
    (tmp_path / "phlo.yaml").write_text(f"name: demo\n{enabled}")
    monkeypatch.chdir(tmp_path)
    module = "phlo.cli.commands.services.restart"
    calls: list[list[str]] = []
    waited: list = []
    monkeypatch.setattr(f"{module}.require_container_backend", lambda *_a, **_k: None)
    monkeypatch.setattr(f"{module}.ensure_compose_project", lambda: phlo_dir)
    monkeypatch.setattr(f"{module}.get_project_name", lambda: "demo")
    monkeypatch.setattr(f"{module}.select_project_container_backend", lambda **_k: object())
    monkeypatch.setattr(
        f"{module}.run_compose", lambda cmd, **_k: calls.append(cmd) or CompletedProcess(cmd, 0)
    )
    monkeypatch.setattr(
        f"{module}._wait_for_services_ready", lambda **kwargs: waited.append(kwargs)
    )
    return calls, waited


def test_restart_returns_once_the_named_service_is_ready(monkeypatch, tmp_path) -> None:
    calls, waited = _restart_project(monkeypatch, tmp_path)

    result = CliRunner().invoke(
        restart_cmd, ["--backend", "docker", "--service", "postgres", "--json"]
    )

    assert result.exit_code == 0, result.output
    assert calls[1][-3:] == ["up", "-d", "postgres"]
    assert [item["service_names"] for item in waited] == [["postgres"]]


def test_a_full_restart_brings_back_the_services_the_project_enabled(monkeypatch, tmp_path) -> None:
    calls, waited = _restart_project(
        monkeypatch, tmp_path, enabled="services:\n  notebooks:\n    enabled: true\n"
    )

    result = CliRunner().invoke(restart_cmd, ["--backend", "docker"])

    assert result.exit_code == 0, result.output
    assert all("notebooks" in cmd for cmd in calls)
    assert calls[1][calls[1].index("up") :] == ["up", "-d", "notebooks", "postgres"]
    assert waited[0]["service_names"] == ["notebooks", "postgres"]


def test_a_full_restart_brings_back_companions_of_what_it_restarts(monkeypatch, tmp_path) -> None:
    """The Query page's server is rendered beside the API, and phlo.yaml never names it."""
    calls, _ = _restart_project(
        monkeypatch, tmp_path, enabled="services:\n  phlo-api:\n    enabled: true\n"
    )
    (tmp_path / ".phlo" / "docker-compose.yml").write_text(
        "services:\n"
        "  trino: {}\n"
        "  phlo-api: {profiles: [api]}\n"
        "  hasura: {profiles: [api]}\n"
        "  trino-preview: {profiles: [api], depends_on: [trino]}\n"
    )

    result = CliRunner().invoke(restart_cmd, ["--backend", "docker"])

    assert result.exit_code == 0, result.output
    assert calls[1][calls[1].index("up") :] == ["up", "-d", "phlo-api", "trino", "trino-preview"]


def test_what_runs_as_a_process_restarts_as_one(monkeypatch, tmp_path) -> None:
    """After ``phlo services start --native`` there may be no image to make a container from."""
    calls, _ = _restart_project(monkeypatch, tmp_path)
    module = "phlo.cli.commands.services.restart"
    again: list[list[str]] = []
    monkeypatch.setattr(f"{module}.processes.running", lambda _root: ["phlo-api", "worker"])
    monkeypatch.setattr(f"{module}.processes.restart", again.append)
    containers: list[str] = []
    monkeypatch.setattr(f"{module}.running_services", lambda *_a: containers)

    assert CliRunner().invoke(restart_cmd, ["--service", "phlo-api"]).exit_code == 0
    assert CliRunner().invoke(restart_cmd, []).exit_code == 0
    assert (again, calls) == ([["phlo-api"], ["phlo-api", "worker"]], [])

    CliRunner().invoke(restart_cmd, ["--backend", "docker", "--service", "worker"])
    assert (again.pop(), calls) == (["worker"], [])
    refused = CliRunner().invoke(restart_cmd, ["--build", "--service", "worker"])
    assert refused.exit_code == 2 and "--build needs containers" in refused.output
    assert (len(again), calls) == (2, [])


def test_processes_and_containers_restart_together(monkeypatch, tmp_path) -> None:
    """No container starts for a service that is a process, which would want the same port."""
    calls, waited = _restart_project(
        monkeypatch, tmp_path, enabled="services:\n  notebooks:\n    enabled: true\n"
    )
    module = "phlo.cli.commands.services.restart"
    again: list[list[str]] = []
    monkeypatch.setattr(f"{module}.processes.running", lambda _root: ["notebooks"])
    monkeypatch.setattr(f"{module}.processes.restart", again.append)
    monkeypatch.setattr(f"{module}.running_services", lambda *_a: ["postgres"])

    for service in ([], ["--service", "postgres,notebooks"]):
        result = CliRunner().invoke(restart_cmd, ["--backend", "docker", *service])
        assert result.exit_code == 0, result.output
        up = calls.pop()
        assert up[up.index("up") :] == ["up", "-d", "--no-deps", "postgres"]
        assert waited.pop()["service_names"] == ["postgres"]
        assert again.pop() == ["notebooks"]

    CliRunner().invoke(restart_cmd, ["--backend", "docker", "--service", "postgres"])
    assert again == [[]]
    assert calls[-1][-3:] == ["up", "-d", "postgres"]


def test_a_process_that_someone_stopped_restarts_as_a_process(monkeypatch, tmp_path) -> None:
    calls, _ = _restart_project(monkeypatch, tmp_path)
    module = "phlo.cli.commands.services.restart"
    again: list[list[str]] = []
    monkeypatch.setattr(f"{module}.processes.restart", again.append)
    note_stopped(tmp_path, ["notebooks"])

    result = CliRunner().invoke(restart_cmd, ["--service", "notebooks"])

    assert result.exit_code == 0, result.output
    assert (again, calls) == ([["notebooks"]], [])
