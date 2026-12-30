"""Tests for Docker/Podman backend selection and compose command
construction, including env file wiring and timeouts."""

from __future__ import annotations

import json
import time
from subprocess import CompletedProcess, TimeoutExpired
from typing import TYPE_CHECKING

import click
import pytest

from phlo.cli.commands.services.utils import require_container_backend
from phlo.cli.infrastructure.container_backend import (
    DockerBackend,
    PodmanBackend,
    ServiceStatus,
    select_container_backend,
    select_project_container_backend,
)
from phlo.infrastructure import container_backend

if TYPE_CHECKING:
    from pathlib import Path


def test_docker_backend_does_not_probe_compose_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        container_backend.shutil,
        "which",
        lambda name: "/usr/bin/docker" if name == "docker" else None,
    )
    monkeypatch.setattr(
        container_backend.subprocess,
        "run",
        lambda *_args, **_kwargs: pytest.fail("availability checks must not run Docker"),
    )

    backend = DockerBackend()

    assert backend._compose_binary() == "docker"
    assert backend.check_available() == (True, None)


def _fake_podman(*, provider_output: str, socket_exists: str):
    """Return a subprocess.run stand-in for podman info / compose version calls."""

    def run(args, **_kwargs):
        if args[:2] == ["podman", "compose"]:
            return CompletedProcess(args, 0, stdout=provider_output, stderr="")
        if "{{.Host.RemoteSocket.Exists}}" in args:
            return CompletedProcess(args, 0, stdout=f"{socket_exists}\n", stderr="")
        return CompletedProcess(args, 0, stdout="", stderr="")

    return run


@pytest.mark.parametrize(
    ("provider_output", "socket_exists", "available"),
    [
        (
            '>>>> Executing external compose provider "docker-compose"\nDocker Compose version v5',
            "false",
            False,
        ),
        (
            '>>>> Executing external compose provider "docker-compose"\nDocker Compose version v5',
            "true",
            True,
        ),
        ("podman-compose version 1.3.0", "false", True),
    ],
)
def test_podman_backend_requires_api_socket_for_docker_compose(
    monkeypatch: pytest.MonkeyPatch, provider_output: str, socket_exists: str, available: bool
) -> None:
    """docker-compose talks to the Podman API socket; podman-compose does not need it."""
    monkeypatch.setattr(container_backend.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(
        container_backend.subprocess,
        "run",
        _fake_podman(provider_output=provider_output, socket_exists=socket_exists),
    )

    ok, fix = PodmanBackend().check_available()

    assert ok is available
    if not available:
        assert fix is not None and "podman.socket" in fix


def test_docker_backend_compose_base_cmd_includes_env_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / "docker-compose.yml").write_text("services: {}\n")
    (phlo_dir / ".env").write_text("POSTGRES_PORT=5432\n")
    (phlo_dir / ".env.local").write_text("POSTGRES_PASSWORD=secret\n")
    monkeypatch.setattr(DockerBackend, "_compose_binary", lambda self: "docker")

    cmd = DockerBackend().compose_base_cmd(
        phlo_dir=phlo_dir,
        project_name="demo",
        profiles=("observability",),
    )

    assert cmd == [
        "docker",
        "compose",
        "-p",
        "demo",
        "-f",
        str(phlo_dir / "docker-compose.yml"),
        "--env-file",
        str(phlo_dir / ".env"),
        "--env-file",
        str(phlo_dir / ".env.local"),
        "--profile",
        "observability",
    ]


def test_docker_backend_compose_base_cmd_supports_standalone_compose(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / "docker-compose.yml").write_text("services: {}\n")

    monkeypatch.setattr(DockerBackend, "_compose_binary", lambda self: "docker-compose")

    cmd = DockerBackend().compose_base_cmd(
        phlo_dir=phlo_dir,
        project_name="demo",
    )

    assert cmd == [
        "docker-compose",
        "-p",
        "demo",
        "-f",
        str(phlo_dir / "docker-compose.yml"),
        "--env-file",
        str(phlo_dir / ".env"),
    ]


def test_docker_backend_container_exec_cmd_builds_docker_exec() -> None:
    cmd = DockerBackend().container_exec_cmd(
        container_name="demo-dagster-1",
        env={"PHLO_PROJECT_PATH": "/app"},
        workdir="/app",
        user="1001:1001",
        command=["dagster", "asset", "materialize"],
    )

    assert cmd == [
        "docker",
        "exec",
        "--user",
        "1001:1001",
        "-e",
        "PHLO_PROJECT_PATH=/app",
        "-w",
        "/app",
        "demo-dagster-1",
        "dagster",
        "asset",
        "materialize",
    ]


def test_docker_backend_reports_stopped_and_healthy_service_statuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _run(cmd: list[str], **_kwargs) -> CompletedProcess:
        if cmd[:3] == ["docker", "ps", "--all"]:
            return CompletedProcess(
                cmd,
                0,
                stdout=(
                    '{"Names":"demo_database_1","State":"running",'
                    '"Labels":"com.docker.compose.service=database"}\n'
                    '{"Names":"demo_worker_1","State":"exited",'
                    '"Labels":"com.docker.compose.service=worker"}\n'
                ),
                stderr="",
            )
        assert cmd[:4] == ["docker", "inspect", "--format", "{{json .State}}"]
        return CompletedProcess(
            cmd,
            0,
            stdout=(
                '{"Status":"running","Health":{"Status":"healthy"}}\n'
                '{"Status":"exited","ExitCode":0}\n'
            ),
            stderr="",
        )

    monkeypatch.setattr("phlo.infrastructure.container_backend.subprocess.run", _run)

    statuses = DockerBackend().project_service_statuses("demo", deadline=time.monotonic() + 1)

    assert statuses == [
        ServiceStatus(service="database", state="running", health="healthy"),
        ServiceStatus(service="worker", state="exited", health=None, exit_code=0),
    ]


def test_batched_inspection_uses_captured_remaining_deadline_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from phlo.infrastructure import container_backend

    time_values = iter([10.0, 11.0])
    observed_timeouts: list[float | None] = []

    def _run(_cmd: list[str], **kwargs) -> CompletedProcess:
        observed_timeouts.append(kwargs["timeout"])
        return CompletedProcess(_cmd, 0, stdout='{"Status":"running"}\n', stderr="")

    monkeypatch.setattr(container_backend, "_monotonic", lambda: next(time_values))
    monkeypatch.setattr(container_backend.subprocess, "run", _run)

    statuses = container_backend._inspect_container_states(
        "docker", ["demo-service-1"], deadline=10.5
    )

    assert statuses == {"demo-service-1": ("running", None, None)}
    assert observed_timeouts == [0.5]


def test_podman_backend_compose_base_cmd_uses_podman(tmp_path: Path) -> None:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / "docker-compose.yml").write_text("services: {}\n")
    (phlo_dir / ".env").write_text("")

    cmd = PodmanBackend().compose_base_cmd(
        phlo_dir=phlo_dir,
        project_name="demo",
    )

    assert cmd[:2] == ["podman", "compose"]
    assert str(phlo_dir / "docker-compose.yml") in cmd


def test_podman_backend_container_exec_cmd_builds_podman_exec() -> None:
    cmd = PodmanBackend().container_exec_cmd(
        container_name="demo_dagster_1",
        env={"PHLO_PROJECT_PATH": "/app"},
        workdir="/app",
        user="1001:1001",
        command=["dagster", "asset", "materialize"],
    )

    assert cmd == [
        "podman",
        "exec",
        "--user",
        "1001:1001",
        "-e",
        "PHLO_PROJECT_PATH=/app",
        "-w",
        "/app",
        "demo_dagster_1",
        "dagster",
        "asset",
        "materialize",
    ]


def test_podman_backend_lists_containers_with_podman_compose_labels(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[list[str]] = []

    def _run(cmd: list[str], **_kwargs) -> CompletedProcess:
        calls.append(cmd)
        if "label=com.docker.compose.project=demo" in cmd:
            return CompletedProcess(cmd, 0, stdout="[]", stderr="")
        if "label=io.podman.compose.project=demo" in cmd:
            return CompletedProcess(
                cmd,
                0,
                stdout=(
                    '[{"Names":["demo_postgres_1"],"State":"running",'
                    '"Labels":{"io.podman.compose.project":"demo",'
                    '"io.podman.compose.service":"postgres"},'
                    '"Ports":[{"host_ip":"0.0.0.0","container_port":5432,'
                    '"host_port":15432,"range":1,"protocol":"tcp"}]}]'
                ),
                stderr="",
            )
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(
        "phlo.infrastructure.container_backend.subprocess.run",
        _run,
    )

    containers = PodmanBackend().list_project_containers("demo")

    assert [container.service for container in containers] == ["postgres"]
    assert containers[0].name == "demo_postgres_1"
    assert containers[0].ports == "0.0.0.0:15432->5432/tcp"
    assert any("label=io.podman.compose.project=demo" in call for call in calls)


def test_podman_backend_reports_healthcheck_and_completion_exit_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _run(cmd: list[str], **_kwargs) -> CompletedProcess:
        if cmd[:3] == ["podman", "ps", "--all"]:
            return CompletedProcess(
                cmd,
                0,
                stdout=(
                    '[{"Names":["demo_database_1"],"State":"running",'
                    '"Labels":{"io.podman.compose.service":"database"}},'
                    '{"Names":["demo_setup_1"],"State":"exited",'
                    '"Labels":{"io.podman.compose.service":"setup"}}]'
                ),
                stderr="",
            )
        assert cmd[:4] == ["podman", "inspect", "--format", "{{json .State}}"]
        return CompletedProcess(
            cmd,
            0,
            stdout=(
                '{"Status":"running","Healthcheck":{"Status":"healthy"}}\n'
                '{"Status":"exited","ExitCode":0}\n'
            ),
            stderr="",
        )

    monkeypatch.setattr("phlo.infrastructure.container_backend.subprocess.run", _run)

    statuses = PodmanBackend().project_service_statuses("demo", deadline=time.monotonic() + 1)

    assert statuses == [
        ServiceStatus(service="database", state="running", health="healthy"),
        ServiceStatus(service="setup", state="exited", health=None, exit_code=0),
    ]


@pytest.mark.parametrize("backend", [DockerBackend, PodmanBackend])
def test_a_container_nobody_could_inspect_does_not_count_as_ready(
    monkeypatch: pytest.MonkeyPatch, backend: type[DockerBackend | PodmanBackend]
) -> None:
    """No health means no health check, which is ready; this one was only not asked in time."""
    row = {
        "Names": "demo-database-1",
        "State": "running",
        "Labels": "com.docker.compose.service=database",
    }
    if backend is PodmanBackend:
        row["Labels"] = {"com.docker.compose.service": "database"}
    listed = json.dumps([row] if backend is PodmanBackend else row)

    def _run(cmd, **_kwargs):
        if "inspect" in cmd:
            raise TimeoutExpired(cmd, 1)
        return CompletedProcess(cmd, 0, stdout=listed, stderr="")

    monkeypatch.setattr("phlo.infrastructure.container_backend.subprocess.run", _run)
    [status] = backend().project_service_statuses("demo", deadline=time.monotonic() + 1)
    assert (status.state, status.health) == ("running", "unknown")


def test_select_backend_defaults_to_docker(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PHLO_CONTAINER_BACKEND", raising=False)

    backend = select_container_backend(cli_backend=None, config_backend=None)

    assert isinstance(backend, DockerBackend)


@pytest.mark.parametrize(
    ("cli_backend", "expected_name"),
    [(None, "podman"), ("docker", "docker")],
    ids=["from-env", "cli-overrides-env"],
)
def test_select_backend_env_and_cli_precedence(
    monkeypatch: pytest.MonkeyPatch, cli_backend: str | None, expected_name: str
) -> None:
    monkeypatch.setenv("PHLO_CONTAINER_BACKEND", "podman")

    backend = select_container_backend(cli_backend=cli_backend, config_backend=None)

    assert backend.name == expected_name


def test_select_project_backend_uses_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PHLO_CONTAINER_BACKEND", raising=False)

    class Config:
        container_backend = "podman"

    monkeypatch.setattr(
        "phlo.config.project.load_infrastructure_config",
        lambda *_args: Config(),
    )

    backend = select_project_container_backend()

    assert backend.name == "podman"


def test_select_backend_rejects_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PHLO_CONTAINER_BACKEND", "containerd")

    with pytest.raises(ValueError, match="containerd"):
        select_container_backend(cli_backend=None, config_backend=None)


def test_require_container_backend_reports_availability_timeout(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    class SlowBackend:
        name = "podman"

        def check_available(self) -> tuple[bool, str | None]:
            raise TimeoutExpired(["podman", "info"], timeout=10)

    monkeypatch.setattr(
        "phlo.cli.commands.services.utils.select_project_container_backend",
        lambda cli_backend=None: SlowBackend(),
    )

    with pytest.raises(click.ClickException, match="podman availability check timed out"):
        require_container_backend("podman")


@pytest.mark.parametrize("backend", [DockerBackend(), PodmanBackend()])
def test_failed_container_query_is_not_an_empty_project(backend, monkeypatch):
    """A daemon failure must not make human or agent clients infer stopped services."""
    monkeypatch.setattr(
        "phlo.infrastructure.container_backend.subprocess.run",
        lambda *args, **_: CompletedProcess(args[0], 1, stdout="", stderr="daemon unavailable"),
    )
    with pytest.raises(
        container_backend.ContainerRuntimeUnavailable, match="isn't reachable"
    ) as exc_info:
        backend.list_project_containers("demo")
    assert isinstance(exc_info.value, OSError)
    assert "daemon unavailable" in str(exc_info.value)


@pytest.mark.parametrize("backend", [DockerBackend, PodmanBackend])
@pytest.mark.parametrize(
    "host, suffix", [("Windows", "windows"), ("Linux", "linux"), ("Darwin", "macos")]
)
def test_shared_compose_layers_are_ordered_and_host_specific(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend, host: str, suffix: str
) -> None:
    from phlo.infrastructure import container_backend

    # Spaces in checkout paths must remain a single subprocess argument.
    project = tmp_path / "team lakehouse"
    phlo_dir = project / ".phlo"
    phlo_dir.mkdir(parents=True)
    for name in (
        "compose.shared.yaml",
        "compose.windows.yaml",
        "compose.linux.yaml",
        "compose.macos.yaml",
    ):
        (phlo_dir / name).write_text("services: {}\n")
    local = phlo_dir / "overrides" / "compose.yaml"
    local.parent.mkdir()
    local.write_text("services: {}\n")
    generated = local.with_name("compose.host.yaml")
    generated.write_text("services: {}\n")
    monkeypatch.setattr(container_backend.platform, "system", lambda: host)
    monkeypatch.setattr(DockerBackend, "_compose_binary", lambda self: "docker")
    cmd = backend().compose_base_cmd(phlo_dir=phlo_dir, project_name="team")
    files = [cmd[index + 1] for index, token in enumerate(cmd) if token == "-f"]
    assert files == [
        str(phlo_dir / "docker-compose.yml"),
        str(phlo_dir / "compose.shared.yaml"),
        str(phlo_dir / f"compose.{suffix}.yaml"),
        str(generated),
        str(local),
    ]


@pytest.mark.parametrize("filename", [".env", ".env.local", "secrets/.env", "overrides/.env"])
def test_compose_layers_reject_production(tmp_path: Path, filename: str) -> None:
    import click

    from phlo.infrastructure.container_backend import _compose_base_cmd

    state = tmp_path / ".phlo"
    state.mkdir()
    (state / filename).parent.mkdir(parents=True, exist_ok=True)
    (state / filename).write_text('PHLO_ENVIRONMENT="production"\n')
    (state / "compose.shared.yaml").write_text("services: {}\n")
    with pytest.raises(click.ClickException, match="only for development"):
        _compose_base_cmd(binary="docker", phlo_dir=state, project_name="team")


@pytest.mark.parametrize("where", ["env-file", "process", "phlo-yaml"])
def test_compose_layers_allowed_in_production_by_explicit_opt_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys, where: str
) -> None:
    from phlo.infrastructure.container_backend import _compose_base_cmd

    monkeypatch.setattr(container_backend, "_layers_warned", False)
    monkeypatch.delenv("PHLO_ALLOW_PRODUCTION_COMPOSE_LAYERS", raising=False)
    state = tmp_path / ".phlo"
    state.mkdir()
    allow = "PHLO_ALLOW_PRODUCTION_COMPOSE_LAYERS=true\n"
    if where == "env-file":
        (state / ".env").write_text('PHLO_ENVIRONMENT="production"\n' + allow)
    elif where == "phlo-yaml":
        (state / ".env").write_text('PHLO_ENVIRONMENT="production"\n')
        (tmp_path / "phlo.yaml").write_text(
            "env:\n  PHLO_ALLOW_PRODUCTION_COMPOSE_LAYERS: 'true'\n"
        )
    else:
        (state / ".env").write_text('PHLO_ENVIRONMENT="production"\n')
        monkeypatch.setenv("PHLO_ALLOW_PRODUCTION_COMPOSE_LAYERS", "true")
    (state / "compose.shared.yaml").write_text("services: {}\n")

    cmd = _compose_base_cmd(binary="docker", phlo_dir=state, project_name="team")

    assert str(state / "compose.shared.yaml") in cmd
    assert "do not see what the layers change" in capsys.readouterr().err


def test_compose_layers_refusal_names_the_opt_out(tmp_path: Path) -> None:
    import click

    from phlo.infrastructure.container_backend import _compose_base_cmd

    state = tmp_path / ".phlo"
    state.mkdir()
    (state / ".env").write_text('PHLO_ENVIRONMENT="production"\n')
    (state / "compose.shared.yaml").write_text("services: {}\n")
    with pytest.raises(click.ClickException, match="--allow-compose-layers"):
        _compose_base_cmd(binary="docker", phlo_dir=state, project_name="team")


def test_compose_environment_layers_match_settings_precedence(tmp_path: Path) -> None:
    from phlo.cli.infrastructure.container_backend import _compose_base_cmd
    from phlo.config.layout import project_env_paths

    state = tmp_path / ".phlo"
    paths = project_env_paths(state)
    for path in paths:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("TEAM=shared\n")
    cmd = _compose_base_cmd(binary="docker", phlo_dir=state, project_name="team")
    assert [cmd[i + 1] for i, value in enumerate(cmd) if value == "--env-file"] == [
        str(path) for path in paths
    ]


@pytest.mark.parametrize(
    ("backend_name", "stdout", "expected_root"),
    [
        ("docker", '["name=seccomp,profile=builtin","name=rootless","name=cgroupns"]\n', True),
        ("docker", '["name=apparmor","name=seccomp,profile=builtin"]\n', False),
        ("podman", "true\n", True),
        ("podman", "false\n", False),
    ],
)
def test_container_host_identity_follows_the_selected_engine(
    monkeypatch: pytest.MonkeyPatch, backend_name: str, stdout: str, expected_root: bool
) -> None:
    container_backend.container_host_identity.cache_clear()
    calls: list[list[str]] = []

    def run(command, **_kwargs):
        calls.append(command)
        return CompletedProcess(command, 0, stdout=stdout, stderr="")

    monkeypatch.setattr(container_backend.subprocess, "run", run)
    monkeypatch.setattr(container_backend.os, "getuid", lambda: 1234, raising=False)
    monkeypatch.setattr(container_backend.os, "getgid", lambda: 2345, raising=False)

    identity = container_backend.container_host_identity(backend_name)

    assert calls[0][0] == backend_name
    assert identity == ((0, 0) if expected_root else (1234, 2345))
    container_backend.container_host_identity.cache_clear()


def test_container_host_identity_warns_when_the_engine_cannot_be_queried(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    container_backend.container_host_identity.cache_clear()

    def run(command, **_kwargs):
        raise TimeoutExpired(command, 15)

    monkeypatch.setattr(container_backend.subprocess, "run", run)
    monkeypatch.setattr(container_backend.os, "getuid", lambda: 1234, raising=False)
    monkeypatch.setattr(container_backend.os, "getgid", lambda: 2345, raising=False)

    identity = container_backend.container_host_identity("podman")

    assert identity == (1234, 2345)
    assert "could not tell whether podman runs rootless" in capsys.readouterr().err
    container_backend.container_host_identity.cache_clear()


def test_looking_at_and_stopping_services_works_while_secrets_cannot_be_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from phlo.config.project_secrets import SecretsUnavailableError

    phlo_dir = tmp_path / ".phlo"
    (phlo_dir / "overrides").mkdir(parents=True)
    (phlo_dir / "docker-compose.yml").write_text(
        "services: {postgres: {environment: {PASSWORD: '${HUNT_PASSWORD:?Run phlo services init}'}}}\n"
    )
    (phlo_dir / "overrides" / "compose.host.yaml").write_text("services: {}\n")

    def unreadable(*_args: object, **_options: object) -> dict[str, str]:
        raise SecretsUnavailableError("no OpenBao token on this machine")

    monkeypatch.setattr(container_backend, "read_project_secrets", unreadable)
    monkeypatch.setattr("phlo.config.project_secrets.read_project_secrets", unreadable)
    monkeypatch.setenv("HUNT_PASSWORD", "x")
    monkeypatch.delenv("HUNT_PASSWORD")
    monkeypatch.setattr(container_backend, "_exported_secrets", {})
    backend = DockerBackend()

    with pytest.raises(SecretsUnavailableError):
        backend.compose_base_cmd(phlo_dir=phlo_dir, project_name="demo")
    with container_backend.without_creating_containers():
        command = backend.compose_base_cmd(phlo_dir=phlo_dir, project_name="demo")

    assert command[:2] == ["docker", "compose"]
    # Compose refuses even `ps` while a required value is missing.
    assert container_backend.os.environ["HUNT_PASSWORD"] == "unavailable"
