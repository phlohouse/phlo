"""Tests for "phlo services status" rendering, including guidance when nothing is running.

Status must report service names (never raw container names), support
JSON output and --service filtering, fail with an actionable error on
unparsable compose output, and require an initialized .phlo project.
"""

from __future__ import annotations

import json
import os
from subprocess import CompletedProcess

import click
import pytest
from click.testing import CliRunner

from phlo.cli.commands.services import status as status_module
from phlo.cli.infrastructure.container_backend import ContainerRuntimeUnavailable

pytestmark = pytest.mark.usefixtures("installed_once")


def test_services_status_empty_compose_output_has_next_step(monkeypatch, tmp_path) -> None:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(status_module, "require_container_backend", lambda _backend=None: None)
    monkeypatch.setattr(status_module, "ensure_compose_project", lambda: phlo_dir)
    monkeypatch.setattr(status_module, "get_project_name", lambda: "demo")
    monkeypatch.setattr(
        status_module,
        "compose_base_cmd",
        lambda **_kwargs: ["docker", "compose", "-p", "demo"],
    )
    monkeypatch.setattr(
        status_module,
        "run_compose",
        lambda cmd, **_kwargs: CompletedProcess(cmd, 0, stdout="SERVICE   STATUS    PORTS\n"),
    )

    result = CliRunner().invoke(status_module.status_cmd)

    assert result.exit_code == 0
    assert "SERVICE   STATUS    PORTS" in result.output
    assert "No services are running." in result.output
    assert "Run: phlo services start" in result.output


def test_services_status_uses_service_names(monkeypatch, tmp_path) -> None:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(status_module, "require_container_backend", lambda _backend=None: None)
    monkeypatch.setattr(status_module, "ensure_compose_project", lambda: phlo_dir)
    monkeypatch.setattr(status_module, "get_project_name", lambda: "demo")

    captured: dict[str, list[str]] = {}

    def fake_compose_base_cmd(**_kwargs) -> list[str]:
        return ["docker-compose", "-p", "demo"]

    def fake_run_compose(cmd, **_kwargs):
        captured["cmd"] = cmd
        return CompletedProcess(
            cmd,
            0,
            stdout="SERVICE    STATUS                    PORTS\npostgres   Up 1 second (healthy)    0.0.0.0:5432->5432/tcp\n",
        )

    monkeypatch.setattr(status_module, "compose_base_cmd", fake_compose_base_cmd)
    monkeypatch.setattr(status_module, "run_compose", fake_run_compose)

    result = CliRunner().invoke(status_module.status_cmd)

    assert result.exit_code == 0
    assert any("{{.Service}}" in part for part in captured["cmd"])
    assert "postgres" in result.output
    assert "demo-postgres-1" not in result.output


def test_services_status_json(monkeypatch, tmp_path) -> None:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(status_module, "require_container_backend", lambda _backend=None: None)
    monkeypatch.setattr(status_module, "ensure_compose_project", lambda: phlo_dir)
    monkeypatch.setattr(status_module, "get_project_name", lambda: "demo")

    captured: dict[str, list[str]] = {}

    def fake_compose_base_cmd(**_kwargs) -> list[str]:
        return ["docker-compose", "-p", "demo"]

    def fake_run_compose(cmd, **_kwargs):
        captured["cmd"] = cmd
        return CompletedProcess(
            cmd,
            0,
            stdout=json.dumps(
                [
                    {
                        "Service": "postgres",
                        "Name": "demo-postgres-1",
                        "State": "running",
                        "Status": "Up 1 second (healthy)",
                        "Publishers": [],
                    }
                ]
            ),
        )

    monkeypatch.setattr(status_module, "compose_base_cmd", fake_compose_base_cmd)
    monkeypatch.setattr(status_module, "run_compose", fake_run_compose)

    result = CliRunner().invoke(status_module.status_cmd, ["--json"])

    assert result.exit_code == 0
    assert captured["cmd"][-2:] == ["--format", "json"]
    assert json.loads(result.output)["data"] == [
        {
            "service": "postgres",
            "name": "demo-postgres-1",
            "state": "running",
            "status": "Up 1 second (healthy)",
            "ports": [],
        }
    ]


def test_services_status_filters_services(monkeypatch, tmp_path) -> None:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(status_module, "require_container_backend", lambda _backend=None: None)
    monkeypatch.setattr(status_module, "ensure_compose_project", lambda: phlo_dir)
    monkeypatch.setattr(status_module, "get_project_name", lambda: "demo")

    captured: dict[str, list[str]] = {}

    def fake_run_compose(cmd, **_kwargs):
        captured["cmd"] = cmd
        return CompletedProcess(
            cmd,
            0,
            stdout="SERVICE    STATUS                    PORTS\npostgres   Up 1 second (healthy)    0.0.0.0:5432->5432/tcp\n",
        )

    monkeypatch.setattr(
        status_module,
        "compose_base_cmd",
        lambda **_kwargs: ["docker-compose", "-p", "demo"],
    )
    monkeypatch.setattr(status_module, "run_compose", fake_run_compose)

    result = CliRunner().invoke(status_module.status_cmd, ["--service", "postgres,minio"])

    assert result.exit_code == 0
    assert captured["cmd"][:4] == ["docker-compose", "-p", "demo", "ps"]
    assert "postgres" in captured["cmd"]
    assert "minio" in captured["cmd"]


def test_services_status_json_wraps_malformed_compose_output(monkeypatch, tmp_path) -> None:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(status_module, "require_container_backend", lambda _backend=None: None)
    monkeypatch.setattr(status_module, "ensure_compose_project", lambda: phlo_dir)
    monkeypatch.setattr(status_module, "get_project_name", lambda: "demo")
    monkeypatch.setattr(
        status_module,
        "compose_base_cmd",
        lambda **_kwargs: ["docker-compose", "-p", "demo"],
    )
    monkeypatch.setattr(
        status_module,
        "run_compose",
        lambda cmd, **_kwargs: CompletedProcess(cmd, 0, stdout="{bad}\n"),
    )

    result = CliRunner().invoke(status_module.status_cmd, ["--json"])

    assert result.exit_code == 1
    assert "Could not parse container status output." in result.output
    assert "Traceback" not in result.output


def test_services_status_requires_initialized_project(monkeypatch, tmp_path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(status_module, "require_container_backend", lambda _backend=None: None)

    result = CliRunner().invoke(status_module.status_cmd)

    assert result.exit_code == 1
    assert "Phlo services have not been initialized" in result.output
    assert "Missing: .phlo/" in result.output
    assert "Run: phlo services init" in result.output


def test_services_status_lists_native_services_without_a_container_runtime(
    tmp_path, monkeypatch
) -> None:
    """A stack started with --native alone shows its processes even with no Docker."""
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / "native-processes.json").write_text(
        json.dumps({"seaweedfs": {"pid": os.getpid()}, "gone": {"pid": 2**22 + 7}})
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(status_module, "ensure_compose_project", lambda: phlo_dir)
    monkeypatch.setattr(status_module, "get_project_name", lambda: "p")

    def unavailable(_backend):
        raise click.ClickException("docker backend is not available")

    monkeypatch.setattr(status_module, "require_container_backend", unavailable)
    runner = CliRunner()
    result = runner.invoke(status_module.status_cmd, [])
    assert result.exit_code == 0, result.output
    assert "seaweedfs" in result.output and "native" in result.output
    assert "gone" not in result.output
    result = runner.invoke(status_module.status_cmd, ["--json"])
    data = json.loads(result.output)["data"]
    assert [row["service"] for row in data] == ["seaweedfs"]


def test_services_status_never_hides_a_named_service_that_needs_a_container_runtime(
    tmp_path, monkeypatch
) -> None:
    """Asking for postgres too must fail, not answer with the native service alone."""
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / "native-processes.json").write_text(json.dumps({"seaweedfs": {"pid": os.getpid()}}))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(status_module, "ensure_compose_project", lambda: phlo_dir)
    monkeypatch.setattr(status_module, "get_project_name", lambda: "p")

    def unavailable(_backend):
        raise click.ClickException("docker backend is not available")

    monkeypatch.setattr(status_module, "require_container_backend", unavailable)
    runner = CliRunner()
    both = runner.invoke(status_module.status_cmd, ["--service", "postgres,seaweedfs"])
    assert both.exit_code != 0
    assert "docker backend is not available" in both.output
    alone = runner.invoke(status_module.status_cmd, ["--service", "seaweedfs"])
    assert alone.exit_code == 0, alone.output


def test_services_status_lists_native_services_when_the_docker_daemon_is_stopped(
    tmp_path, monkeypatch
) -> None:
    """Docker installed but not running must not hide the native processes."""
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / "native-processes.json").write_text(json.dumps({"seaweedfs": {"pid": os.getpid()}}))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(status_module, "ensure_compose_project", lambda: phlo_dir)
    monkeypatch.setattr(status_module, "get_project_name", lambda: "p")
    monkeypatch.setattr(status_module, "require_container_backend", lambda _backend: None)

    class StoppedBackend:
        def list_project_containers(self, _project_name):
            raise ContainerRuntimeUnavailable("Docker isn't reachable")

    monkeypatch.setattr(
        status_module, "select_project_container_backend", lambda cli_backend: StoppedBackend()
    )
    result = CliRunner().invoke(status_module.status_cmd, [])
    assert result.exit_code == 0, result.output
    assert "seaweedfs" in result.output and "native" in result.output
