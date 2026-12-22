"""Tests for "phlo services exec": command construction passed through to compose.

Asserts on the exact argv handed to compose rather than execution:
everything after "--" is forwarded verbatim with -T when --no-tty is
set. A missing command or uninitialized services fail fast with exit 1.
"""

from __future__ import annotations

from pathlib import Path
from subprocess import CompletedProcess
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from phlo.cli.commands.services.exec import _project_mount, exec_cmd


def test_services_exec_runs_command_in_service_container(monkeypatch) -> None:
    captured: list[list[str]] = []

    monkeypatch.setattr(
        "phlo.cli.commands.services.exec.require_container_backend", lambda *_args, **_kwargs: None
    )
    monkeypatch.setattr(
        "phlo.cli.commands.services.exec.ensure_compose_project", lambda: Path("/tmp/.phlo")
    )
    monkeypatch.setattr("phlo.cli.commands.services.exec.get_project_name", lambda: "demo")
    monkeypatch.setattr(
        "phlo.cli.commands.services.exec.compose_base_cmd",
        lambda **_kwargs: ["docker", "compose", "-p", "demo"],
    )
    monkeypatch.setattr(
        "phlo.infrastructure.container_backend.project_container_host_identity",
        lambda **_kwargs: (1000, 1000),
    )
    monkeypatch.setattr(
        "phlo.cli.commands.services.exec.subprocess",
        SimpleNamespace(
            run=lambda cmd, check=False: captured.append(cmd) or CompletedProcess(cmd, 0)
        ),
    )

    result = CliRunner().invoke(
        exec_cmd,
        ["dagster", "--no-tty", "--", "dbt", "run", "--select", "dim_pokemon"],
    )

    assert result.exit_code == 0
    assert captured == [
        [
            "docker",
            "compose",
            "-p",
            "demo",
            "exec",
            "-T",
            # Dagster runs as the host user, so the exec does too (#1542).
            "--user",
            "1000:1000",
            "-e",
            "HOME=/var/lib/phlo-runtime",
            "dagster",
            "dbt",
            "run",
            "--select",
            "dim_pokemon",
        ]
    ]


def test_services_exec_requires_command(monkeypatch) -> None:
    monkeypatch.setattr(
        "phlo.cli.commands.services.exec.require_container_backend", lambda *_args, **_kwargs: None
    )

    result = CliRunner().invoke(exec_cmd, ["dagster"])

    assert result.exit_code != 0
    assert "Provide a command after `--`." in result.output


def test_services_exec_requires_initialized_services(monkeypatch, tmp_path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "phlo.cli.commands.services.exec.require_container_backend", lambda *_args, **_kwargs: None
    )

    result = CliRunner().invoke(exec_cmd, ["dagster", "--", "echo", "ok"])

    assert result.exit_code == 1
    assert "Phlo services have not been initialized" in result.output
    assert "Run: phlo services init" in result.output


def test_exec_user_overrides_the_host_identity_and_other_services_keep_theirs(
    monkeypatch,
) -> None:
    captured: list[list[str]] = []
    monkeypatch.setattr(
        "phlo.cli.commands.services.exec.require_container_backend", lambda *_a, **_k: None
    )
    monkeypatch.setattr(
        "phlo.cli.commands.services.exec.ensure_compose_project", lambda: Path("/tmp/.phlo")
    )
    monkeypatch.setattr("phlo.cli.commands.services.exec.get_project_name", lambda: "demo")
    monkeypatch.setattr(
        "phlo.cli.commands.services.exec.compose_base_cmd", lambda **_kwargs: ["compose"]
    )
    monkeypatch.setattr(
        "phlo.infrastructure.container_backend.project_container_host_identity",
        lambda **_kwargs: (1000, 1000),
    )
    monkeypatch.setattr(
        "phlo.cli.commands.services.exec.subprocess",
        SimpleNamespace(
            run=lambda cmd, check=False: captured.append(cmd) or CompletedProcess(cmd, 0)
        ),
    )

    CliRunner().invoke(exec_cmd, ["dagster", "--user", "root", "--", "id"])
    CliRunner().invoke(exec_cmd, ["trino", "--", "id"])

    assert captured == [
        ["compose", "exec", "-T", "--user", "root", "dagster", "id"],
        ["compose", "exec", "-T", "trino", "id"],
    ]


@pytest.mark.parametrize(
    ("service", "expected"),
    [
        ({"volumes": ["./logs:/app/.phlo/logs", "../:/app"]}, "/app"),
        ({"volumes": ["../:/project:ro"]}, "/project"),
        ({"volumes": [{"type": "bind", "source": "..", "target": "/app"}]}, "/app"),
        ({"volumes": ["trino-data:/data", "./trino:/etc/trino"]}, None),
        ({}, None),
    ],
)
def test_services_exec_starts_in_the_project_directory(tmp_path, service, expected) -> None:
    """`phlo migrate run migrations/x.yaml` names the same file inside the container."""
    compose_dir = tmp_path / ".phlo"
    compose_dir.mkdir()

    assert _project_mount(service, compose_dir) == expected
