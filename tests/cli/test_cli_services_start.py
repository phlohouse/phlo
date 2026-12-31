"""Tests for "phlo services start": profile selection, preflight plans, and backend interaction.

Covers profile/target resolution and dependency expansion, the preflight
contract (unknown profiles or targets fail fast; port collisions and invalid
or missing required env abort before the backend runs), setup-companion
matching, native interpreter selection, and polished errors without tracebacks.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from subprocess import CompletedProcess
from types import SimpleNamespace

import click
import pytest
from click.testing import CliRunner

from phlo.cli.commands.services.planner import StartPreflightPlan
from phlo.cli.commands.services.utils import get_profile_service_names
from phlo.cli.infrastructure.container_backend import ContainerInfo, ServiceStatus
from phlo.plugins.compose.native import note_stopped, stopped_processes
from phlo.plugins.discovery import ServiceDefinition
from tests.support import FakeDiscovery, _service

pytestmark = pytest.mark.usefixtures("installed_once")


class _ReadinessBackend:
    """Deterministic backend fixture for service-start readiness tests."""

    def __init__(self, snapshots: list[list[ServiceStatus]]) -> None:
        self._snapshots = iter(snapshots)
        self._latest: list[ServiceStatus] = []

    def project_service_statuses(
        self, _project_name: str, *, deadline: float
    ) -> list[ServiceStatus]:
        del deadline
        with suppress(StopIteration):
            self._latest = next(self._snapshots)
        return self._latest

    def list_project_containers(self, _project_name: str) -> list[ContainerInfo]:
        return []


def _immediately_ready(*, service_names: list[str], **_kwargs) -> list[str]:
    """Keep unrelated command-shape tests independent of backend polling."""
    return sorted(service_names)


def _invoke_services_start_with_statuses(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    *,
    compose: str,
    snapshots: list[list[ServiceStatus]],
    backend: object | None = None,
    args: list[str] | None = None,
):
    """Invoke the public CLI with deterministic compose and status seams."""
    from phlo.cli.commands.services import start as start_module

    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / ".env").write_text("MINIO_ROOT_PASSWORD=readiness-test-secret\n")
    (phlo_dir / "docker-compose.yml").write_text(compose)
    backend = backend or _ReadinessBackend(snapshots)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(start_module, "ensure_phlo_dir", lambda: phlo_dir)
    monkeypatch.setattr(start_module, "get_project_name", lambda: "demo")
    monkeypatch.setattr(start_module, "compose_base_cmd", lambda **_kwargs: ["docker", "compose"])
    monkeypatch.setattr(start_module, "require_container_backend", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(start_module, "select_project_container_backend", lambda **_kwargs: backend)
    monkeypatch.setattr(
        start_module,
        "run_command",
        lambda cmd, **_kwargs: CompletedProcess(args=cmd, returncode=0),
    )
    monkeypatch.setattr(
        start_module, "_emit_service_lifecycle_events", lambda *_args, **_kwargs: None
    )
    monkeypatch.setattr(start_module, "_run_service_hooks", lambda *_args, **_kwargs: None)
    return CliRunner().invoke(start_module.start_cmd, args or [])


@pytest.mark.parametrize(
    ("port", "message"),
    [
        ("not-a-port:5432", "invalid host port value"),
        ("${POSTGRES_PORT:-5432}:5432", "invalid host port value"),
        ("{target: 5432, published: not-a-port}", "invalid host port value"),
        ("{target: 5432, published: '${POSTGRES_PORT:-5432}'}", "invalid host port value"),
    ],
)
def test_services_start_reports_invalid_ports_through_cli(
    monkeypatch, tmp_path, port, message
) -> None:
    from phlo.cli.commands.services import start as start_module

    monkeypatch.setenv("POSTGRES_PORT", "not-a-port")
    postgres = _service("postgres")
    monkeypatch.setattr(
        start_module, "ServiceDiscovery", lambda: FakeDiscovery({"postgres": postgres})
    )
    result = _invoke_services_start_with_statuses(
        monkeypatch,
        tmp_path,
        compose=f"services:\n  postgres:\n    ports:\n      - {port}\n",
        snapshots=[],
        args=["--service", "postgres"],
    )
    assert result.exit_code == 1
    assert message in result.output
    assert "not-a-port" in result.output
    assert "Traceback" not in result.output


def test_services_start_brings_up_profile_services_the_project_enabled(
    monkeypatch, tmp_path
) -> None:
    """`phlo services init --profile notebooks` then a plain start runs the kernel host."""
    from phlo.cli.commands.services import start as start_module

    (tmp_path / "phlo.yaml").write_text("services:\n  enabled: [kernels]\n")
    profiles_seen: list[tuple[str, ...]] = []

    def compose_base_cmd(**kwargs):
        profiles_seen.append(tuple(kwargs.get("profiles") or ()))
        return ["docker", "compose"]

    result = _invoke_services_start_with_statuses(
        monkeypatch,
        tmp_path,
        compose=(
            "services:\n"
            "  database: {}\n"
            "  kernels:\n"
            "    profiles: [notebooks]\n"
            "  metrics:\n"
            "    profiles: [observability]\n"
        ),
        snapshots=[
            [
                ServiceStatus(service="database", state="running", health=None),
                ServiceStatus(service="kernels", state="running", health=None),
            ]
        ],
    )
    assert result.exit_code == 0, result.output

    commands: list[list[str]] = []

    def run_command(cmd, **_kwargs):
        commands.append(list(cmd))
        return CompletedProcess(args=cmd, returncode=0)

    monkeypatch.setattr(start_module, "compose_base_cmd", compose_base_cmd)
    monkeypatch.setattr(start_module, "run_command", run_command)
    result = CliRunner().invoke(start_module.start_cmd, [])

    assert result.exit_code == 0, result.output
    assert profiles_seen == [("notebooks",)]
    # The profile is active, so the command names its targets: the rest of a
    # profile (here none, in general hasura next to phlo-api) stays off.
    assert sorted(commands[0][commands[0].index("-d") + 1 :]) == ["database", "kernels"]
    assert "  Services   database, kernels" in result.output
    assert "metrics" not in result.output


def test_services_start_explains_an_unreachable_docker_daemon(monkeypatch, tmp_path) -> None:
    """A stopped Docker daemon is a clear instruction, not a traceback."""
    from phlo.cli.commands.services import start as start_module
    from phlo.infrastructure.container_backend import DockerBackend

    monkeypatch.setattr(
        "phlo.infrastructure.container_backend.subprocess.run",
        lambda *args, **_: CompletedProcess(
            args[0],
            1,
            stdout="",
            stderr="Cannot connect to the Docker daemon at unix:///var/run/docker.sock.\n",
        ),
    )
    postgres = _service("postgres")
    monkeypatch.setattr(
        start_module, "ServiceDiscovery", lambda: FakeDiscovery({"postgres": postgres})
    )
    result = _invoke_services_start_with_statuses(
        monkeypatch,
        tmp_path,
        compose="services:\n  postgres:\n    ports:\n      - 15432:5432\n",
        snapshots=[],
        backend=DockerBackend(),
        args=["--service", "postgres"],
    )

    assert result.exit_code == 1
    assert "Docker isn't reachable" in result.output
    assert "Start Docker (Docker Desktop, Colima or the Docker daemon)" in result.output
    assert "Cannot connect to the Docker daemon" in result.output
    assert "Traceback" not in result.output
    assert not isinstance(result.exception, OSError)


@pytest.mark.parametrize(
    "port", ["18080-18082:8080-8082", "{target: 8080, published: '18080-18082'}"]
)
def test_services_start_leaves_deployment_port_ranges_to_compose(
    monkeypatch: pytest.MonkeyPatch, tmp_path, port: str
) -> None:
    from phlo.cli.commands.services import start as start_module

    monkeypatch.setattr(
        start_module, "ServiceDiscovery", lambda: FakeDiscovery({"app": _service("app")})
    )
    result = _invoke_services_start_with_statuses(
        monkeypatch,
        tmp_path,
        compose=f"services:\n  app:\n    ports:\n      - {port}\n",
        snapshots=[[ServiceStatus(service="app", state="running", health=None)]],
        args=["--service", "app"],
    )
    assert result.exit_code == 0, result.output
    assert "✓ app is running" in result.output


def test_services_start_waits_for_declared_healthcheck(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    from phlo.cli.commands.services import start as start_module

    sleeps: list[float] = []
    monkeypatch.setattr(start_module, "_readiness_sleep", sleeps.append)
    moments = iter([0.0, 0.1, 0.2])
    monkeypatch.setattr(start_module, "_readiness_monotonic", lambda: next(moments))
    result = _invoke_services_start_with_statuses(
        monkeypatch,
        tmp_path,
        compose="services:\n  database:\n    healthcheck:\n      test: ['CMD', 'true']\n",
        snapshots=[
            [ServiceStatus(service="database", state="running", health="starting")],
            [ServiceStatus(service="database", state="running", health="healthy")],
        ],
    )

    assert result.exit_code == 0, result.output
    assert "  Services   database" in result.output
    assert sleeps == [start_module.READINESS_POLL_SECONDS]


def test_services_start_default_waits_for_active_default_services_only(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    result = _invoke_services_start_with_statuses(
        monkeypatch,
        tmp_path,
        compose=(
            "services:\n"
            "  app:\n"
            "    depends_on: [database]\n"
            "  database: {}\n"
            "  metrics:\n"
            "    profiles: [observability]\n"
        ),
        snapshots=[
            [
                ServiceStatus(service="app", state="running", health=None),
                ServiceStatus(service="database", state="running", health=None),
            ]
        ],
    )

    assert result.exit_code == 0, result.output
    assert "  Services   app, database" in result.output
    assert "metrics" not in result.output


def test_services_start_default_accepts_successful_minio_setup_service(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """The default stack accepts its completed MinIO setup companion."""
    from phlo.cli.commands.services import start as start_module

    sleeps: list[float] = []
    moments = iter([0.0, 0.1, 0.2])
    monkeypatch.setattr(start_module, "_readiness_monotonic", lambda: next(moments))
    monkeypatch.setattr(start_module, "_readiness_sleep", sleeps.append)
    result = _invoke_services_start_with_statuses(
        monkeypatch,
        tmp_path,
        compose=(
            "services:\n"
            "  minio:\n"
            "    healthcheck:\n"
            "      test: ['CMD', 'true']\n"
            "  minio-setup:\n"
            "    restart: 'no'\n"
            "    depends_on:\n"
            "      minio:\n"
            "        condition: service_healthy\n"
        ),
        snapshots=[
            [
                ServiceStatus(
                    service="minio-setup",
                    state="running",
                    health=None,
                ),
                ServiceStatus(service="minio", state="running", health="healthy"),
            ],
            [
                ServiceStatus(
                    service="minio-setup",
                    state="exited",
                    health=None,
                    exit_code=0,
                ),
                ServiceStatus(service="minio", state="running", health="healthy"),
            ],
        ],
    )

    assert result.exit_code == 0, result.output
    assert "minio, minio-setup\n" in result.output
    assert sleeps == [start_module.READINESS_POLL_SECONDS]


@pytest.mark.parametrize(
    ("exit_code", "rendered_state"),
    [(None, "minio-setup (state=exited)"), (1, "minio-setup (state=exited, exit_code=1)")],
)
def test_services_start_rejects_incomplete_or_failed_setup_service(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    exit_code: int | None,
    rendered_state: str,
) -> None:
    """Setup companions need a known zero exit status before readiness."""
    from phlo.cli.commands.services import start as start_module

    moments = iter([0.0, 60.0])
    monkeypatch.setattr(start_module, "_readiness_monotonic", lambda: next(moments))
    result = _invoke_services_start_with_statuses(
        monkeypatch,
        tmp_path,
        compose=(
            "services:\n"
            "  minio: {}\n"
            "  minio-setup:\n"
            "    restart: 'no'\n"
            "    depends_on:\n"
            "      minio:\n"
            "        condition: service_started\n"
        ),
        snapshots=[
            [
                ServiceStatus(
                    service="minio-setup",
                    state="exited",
                    health=None,
                    exit_code=exit_code,
                ),
                ServiceStatus(service="minio", state="running", health=None),
            ]
        ],
    )

    assert result.exit_code == 1
    assert rendered_state in result.output


def test_services_start_rejects_exited_long_lived_service_even_when_successful(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """A zero exit status does not make an ordinary long-lived service ready."""
    from phlo.cli.commands.services import start as start_module

    moments = iter([0.0, 60.0])
    monkeypatch.setattr(start_module, "_readiness_monotonic", lambda: next(moments))
    result = _invoke_services_start_with_statuses(
        monkeypatch,
        tmp_path,
        compose="services:\n  database: {}\n",
        snapshots=[[ServiceStatus(service="database", state="exited", health=None, exit_code=0)]],
    )

    assert result.exit_code == 1
    assert "database (state=exited" in result.output


_READY = ServiceStatus(service="database", state="running", health=None)


@pytest.mark.parametrize(
    ("healthcheck", "statuses", "ready"),
    [
        # An image can bring a check that Compose does not declare.
        ("", [ServiceStatus(service="database", state="running", health="starting")], False),
        ("", [_READY, ServiceStatus(service="database", state="restarting", health=None)], False),
        ("\n    healthcheck: {test: ['CMD', 'true']}", [_READY], False),
        ("\n    healthcheck: {disable: true}", [_READY], True),
    ],
    ids=["check of the image", "one of two containers", "check not reported", "check turned off"],
)
def test_services_start_says_running_only_when_every_check_passed(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    healthcheck: str,
    statuses: list[ServiceStatus],
    ready: bool,
) -> None:
    from phlo.cli.commands.services import start as start_module

    moments = iter([0.0, 60.0])
    monkeypatch.setattr(start_module, "_readiness_monotonic", lambda: next(moments))
    result = _invoke_services_start_with_statuses(
        monkeypatch,
        tmp_path,
        compose=f"services:\n  database:\n    image: postgres{healthcheck}\n",
        snapshots=[statuses],
    )

    assert (result.exit_code == 0) is ready, result.output
    assert ("  Services   database" in result.output) is ready


def test_services_start_readiness_clock_isolated_from_background_thread(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    from phlo.cli.commands.services import start as start_module

    moments = iter([0.0, 60.0])
    monkeypatch.setattr(start_module, "_readiness_monotonic", lambda: next(moments))
    snapshots = [[ServiceStatus(service="database", state="exited", health=None)]]

    with ThreadPoolExecutor(max_workers=1) as pool:

        class ThreadedBackend(_ReadinessBackend):
            def project_service_statuses(
                self, project_name: str, *, deadline: float
            ) -> list[ServiceStatus]:
                readings = pool.submit(lambda: [time.monotonic() for _ in range(1000)]).result(
                    timeout=5
                )
                assert readings[-1] >= readings[0]
                return super().project_service_statuses(project_name, deadline=deadline)

        result = _invoke_services_start_with_statuses(
            monkeypatch,
            tmp_path,
            compose="services:\n  database: {}\n",
            snapshots=snapshots,
            backend=ThreadedBackend(snapshots),
        )

    assert result.exit_code == 1
    assert "services did not become ready within 60s: database (state=exited)" in result.output
    assert next(moments, None) is None


@pytest.mark.parametrize(
    "status",
    [
        ServiceStatus(service="database", state="running", health="unhealthy"),
        ServiceStatus(service="database", state="exited", health=None),
        ServiceStatus(service="database", state="restarting", health=None),
    ],
)
def test_services_start_readiness_timeout_reports_each_service_state(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    status: ServiceStatus,
) -> None:
    from phlo.cli.commands.services import start as start_module

    moments = iter([0.0, 60.0])
    monkeypatch.setattr(start_module, "_readiness_monotonic", lambda: next(moments))
    result = _invoke_services_start_with_statuses(
        monkeypatch,
        tmp_path,
        compose="services:\n  database:\n    healthcheck:\n      test: ['CMD', 'true']\n",
        snapshots=[[status]],
    )

    assert result.exit_code == 1
    expected_health = f", health={status.health}" if status.health else ""
    assert (
        f"Error: services did not become ready within 60s: database (state={status.state}"
        f"{expected_health})." in result.output
    )
    assert "Containers were left running for inspection" in result.output


def test_a_service_that_never_gets_ready_keeps_neither_helper_nor_recorder_away(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    from phlo.cli.commands import helper
    from phlo.cli.commands.services import start as start_module
    from phlo.runs import recorder

    started: list[object] = []
    monkeypatch.setattr(recorder, "ensure_running", lambda: started.append("recorder"))
    monkeypatch.setattr(
        helper, "start_with_services", lambda _root, services: started.append(set(services))
    )
    moments = iter([0.0, 60.0])
    monkeypatch.setattr(start_module, "_readiness_monotonic", lambda: next(moments))
    result = _invoke_services_start_with_statuses(
        monkeypatch,
        tmp_path,
        compose="services:\n  phlo-api: {}\n  superset: {}\n",
        snapshots=[
            [
                ServiceStatus(service="phlo-api", state="running", health=None),
                ServiceStatus(service="superset", state="restarting", health=None),
            ]
        ],
    )

    assert result.exit_code == 1
    assert "superset (state=restarting)" in result.output
    assert started == ["recorder", {"phlo-api", "superset"}]


def test_services_start_timeout_preserves_last_observed_unhealthy_state(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """An expired next poll must not replace the last state with ``not created``."""
    from phlo.cli.commands.services import start as start_module

    class DeadlineBackend:
        def __init__(self) -> None:
            self.inspections = 0

        def list_project_containers(self, _project_name: str) -> list[ContainerInfo]:
            return []

        def project_service_statuses(
            self, _project_name: str, *, deadline: float
        ) -> list[ServiceStatus]:
            del deadline
            self.inspections += 1
            return [ServiceStatus(service="database", state="running", health="unhealthy")]

    backend = DeadlineBackend()
    moments = iter([0.0, 59.9, 60.0])
    monkeypatch.setattr(start_module, "_readiness_monotonic", lambda: next(moments))
    monkeypatch.setattr(start_module, "_readiness_sleep", lambda _seconds: None)
    result = _invoke_services_start_with_statuses(
        monkeypatch,
        tmp_path,
        compose="services:\n  database:\n    healthcheck:\n      test: ['CMD', 'true']\n",
        snapshots=[],
        backend=backend,
    )

    assert result.exit_code == 1
    assert backend.inspections == 1
    assert result.output == (
        """\
Starting the project's services
  ✗ Wait until they answer   Waiting for database

Error: services did not become ready within 60s: database (state=running, health=unhealthy). Containers were left running for inspection; `phlo services logs <service>` shows why a service is not ready. On a slow machine, allow longer with `phlo services start --ready-timeout 600`.

Run: phlo services list
"""
    )


def test_services_start_timeout_does_not_reinspect_empty_observation(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """An empty observation is still final once the next poll reaches the deadline."""
    from phlo.cli.commands.services import start as start_module

    class EmptyDeadlineBackend:
        def __init__(self) -> None:
            self.inspections = 0

        def list_project_containers(self, _project_name: str) -> list[ContainerInfo]:
            return []

        def project_service_statuses(
            self, _project_name: str, *, deadline: float
        ) -> list[ServiceStatus]:
            del deadline
            self.inspections += 1
            return []

    backend = EmptyDeadlineBackend()
    moments = iter([0.0, 59.9, 60.0])
    monkeypatch.setattr(start_module, "_readiness_monotonic", lambda: next(moments))
    monkeypatch.setattr(start_module, "_readiness_sleep", lambda _seconds: None)
    result = _invoke_services_start_with_statuses(
        monkeypatch,
        tmp_path,
        compose="services:\n  database: {}\n",
        snapshots=[],
        backend=backend,
    )

    assert result.exit_code == 1
    assert backend.inspections == 1
    assert "database (not created)" in result.output


def test_services_start_times_out_when_backend_status_call_hangs(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    from phlo.cli.commands.services import start as start_module

    class HungBackend:
        def list_project_containers(self, _project_name: str) -> list[ContainerInfo]:
            return []

        def project_service_statuses(self, _project_name: str, *, deadline: float):
            del deadline
            raise subprocess.TimeoutExpired(["docker", "ps"], timeout=60)

    moments = iter([0.0, 60.0])
    monkeypatch.setattr(start_module, "_readiness_monotonic", lambda: next(moments))
    result = _invoke_services_start_with_statuses(
        monkeypatch,
        tmp_path,
        compose="services:\n  database: {}\n",
        snapshots=[],
        backend=HungBackend(),
    )

    assert result.exit_code == 1
    assert "database (not created)" in result.output
    assert "Containers were left running for inspection" in result.output


def test_services_start_timed_out_poll_keeps_the_last_observed_state(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """A slow host can time out the final inspection; that is not "not created"."""
    from phlo.cli.commands.services import start as start_module

    class SlowHostBackend:
        def __init__(self) -> None:
            self.inspections = 0

        def list_project_containers(self, _project_name: str) -> list[ContainerInfo]:
            return []

        def project_service_statuses(
            self, _project_name: str, *, deadline: float
        ) -> list[ServiceStatus]:
            del deadline
            self.inspections += 1
            if self.inspections == 1:
                return [ServiceStatus(service="database", state="running", health="starting")]
            raise subprocess.TimeoutExpired(["docker", "ps"], timeout=1)

    # The second inspection begins in time and ends too late.
    moments = iter([0.0, 30.0, 59.0, 60.0])
    monkeypatch.setattr(start_module, "_readiness_monotonic", lambda: next(moments))
    monkeypatch.setattr(start_module, "_readiness_sleep", lambda _seconds: None)
    backend = SlowHostBackend()
    result = _invoke_services_start_with_statuses(
        monkeypatch,
        tmp_path,
        compose="services:\n  database:\n    healthcheck:\n      test: ['CMD', 'true']\n",
        snapshots=[],
        backend=backend,
    )

    assert result.exit_code == 1
    assert backend.inspections == 2
    assert "database (state=running, health=starting)" in result.output
    assert "not created" not in result.output


def test_services_start_ready_timeout_sets_the_readiness_deadline(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    from phlo.cli.commands.services import start as start_module

    moments = iter([0.0, 600.0])
    monkeypatch.setattr(start_module, "_readiness_monotonic", lambda: next(moments))
    result = _invoke_services_start_with_statuses(
        monkeypatch,
        tmp_path,
        compose="services:\n  database: {}\n",
        snapshots=[[ServiceStatus(service="database", state="created", health=None)]],
        args=["--ready-timeout", "600"],
    )

    assert result.exit_code == 1
    assert "services did not become ready within 600s" in result.output
    assert "--ready-timeout 1200" in " ".join(result.output.split())


def test_get_profile_service_names_returns_profile_services() -> None:
    """Keep the exact bundled profile inventory, including required companions."""
    result = get_profile_service_names(("observability",))
    assert sorted(result) == [
        "alloy",
        "alloy-docker",
        "clickstack",
        "grafana",
        "loki",
        "loki-setup",
        "phlo-observer",
        "phlo-observer-db-setup",
        "postgres-exporter",
        "prometheus",
        "prometheus-docker",
        "prometheus-setup",
    ]

    result = get_profile_service_names(("api",))
    assert sorted(result) == ["hasura", "observatory", "phlo-api", "postgrest", "trino-preview"]

    result = get_profile_service_names(("observability", "api"))
    assert sorted(result) == [
        "alloy",
        "alloy-docker",
        "clickstack",
        "grafana",
        "hasura",
        "loki",
        "loki-setup",
        "observatory",
        "phlo-api",
        "phlo-observer",
        "phlo-observer-db-setup",
        "postgres-exporter",
        "postgrest",
        "prometheus",
        "prometheus-docker",
        "prometheus-setup",
        "trino-preview",
    ]

    result = get_profile_service_names(())
    assert result == []


@pytest.mark.parametrize("hook_command", ["python3", "python"], ids=["python3", "python"])
def test_run_service_hooks_rebinds_python_to_phlo_interpreter(
    monkeypatch: pytest.MonkeyPatch, tmp_path, hook_command: str
) -> None:
    from phlo.cli.commands.services import utils as services_utils

    service = ServiceDefinition(
        name="dagster",
        description="Dagster",
        category="orchestration",
        hooks={"post_start": [{"command": [hook_command, "-m", "phlo_dbt.hooks", "compile"]}]},
    )

    class ServiceFakeDiscovery(FakeDiscovery):
        def get_service(self, name: str):
            return service if name == "dagster" else None

    calls: list[list[str]] = []

    def _fake_run_command(cmd, **_kwargs):
        calls.append(list(cmd))
        return CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr("phlo.plugins.discovery.ServiceDiscovery", ServiceFakeDiscovery)
    monkeypatch.setattr(services_utils, "run_command", _fake_run_command)
    monkeypatch.setattr(services_utils.sys, "executable", "/usr/local/bin/current-python")

    services_utils._run_service_hooks(
        "post_start",
        ["dagster"],
        project_name="demo",
        project_root=tmp_path,
    )

    assert calls == [["/usr/local/bin/current-python", "-m", "phlo_dbt.hooks", "compile"]]


def test_services_start_rejects_unknown_profile(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    from phlo.cli.commands.services import common as common_module
    from phlo.cli.commands.services import start as start_module

    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / "docker-compose.yml").write_text("services:\n  postgres: {}\n")

    class ProfilesFakeDiscovery(FakeDiscovery):
        def get_available_profiles(self) -> set[str]:
            return {"api", "observability"}

    def _unexpected_call(*_args, **_kwargs):
        raise AssertionError("Docker command path should not execute for invalid profiles")

    monkeypatch.setattr(start_module, "ensure_phlo_dir", lambda: phlo_dir)
    monkeypatch.setattr(start_module, "ServiceDiscovery", ProfilesFakeDiscovery)
    # Profile validation discovers profiles in the shared services module.
    monkeypatch.setattr(common_module, "ServiceDiscovery", ProfilesFakeDiscovery)
    monkeypatch.setattr(start_module, "run_command", _unexpected_call)
    monkeypatch.setattr(start_module, "require_container_backend", _unexpected_call)

    result = CliRunner().invoke(start_module.start_cmd, ["--profile", "not-a-profile"])

    assert result.exit_code != 0
    assert "Invalid profile: not-a-profile." in result.output
    assert "Valid profile options: api, observability" in result.output


def test_services_start_missing_compose_is_polished_without_log_leak(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    from phlo.cli.commands.services import start as start_module

    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(start_module, "ensure_phlo_dir", lambda: phlo_dir)
    monkeypatch.setattr(start_module, "get_project_name", lambda: "demo")
    monkeypatch.setattr(start_module.logger, "error", lambda *_args, **_kwargs: None)

    result = CliRunner().invoke(start_module.start_cmd, [])

    assert result.exit_code != 0
    assert "services_start_missing_compose_file" not in result.output
    assert "Error: phlo services have not been initialized" in result.output
    assert "Missing: .phlo/docker-compose.yml" in result.output
    assert "Run: phlo services init" in result.output


def test_services_start_uses_podman_backend(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    from phlo.cli.commands.services import start as start_module

    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / "docker-compose.yml").write_text("services:\n  postgres: {}\n")
    (phlo_dir / ".env").write_text("POSTGRES_PASSWORD=backend-test-secret\n")
    (tmp_path / "phlo.yaml").write_text("name: demo\n")
    monkeypatch.chdir(tmp_path)

    calls: list[list[str]] = []

    def _fake_run_command(cmd: list[str], check=False, capture_output=False) -> CompletedProcess:
        calls.append(cmd)
        return CompletedProcess(args=cmd, returncode=0)

    monkeypatch.setattr(start_module, "require_container_backend", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(start_module, "get_project_name", lambda: "demo")
    monkeypatch.setattr(start_module, "run_command", _fake_run_command)
    monkeypatch.setattr(
        start_module, "_emit_service_lifecycle_events", lambda *args, **kwargs: None
    )
    monkeypatch.setattr(start_module, "_run_service_hooks", lambda *args, **kwargs: None)
    monkeypatch.setattr(start_module, "_wait_for_services_ready", _immediately_ready)

    result = CliRunner().invoke(start_module.start_cmd, ["--backend", "podman"])

    assert result.exit_code == 0, result.output
    assert calls
    assert calls[0][:2] == ["podman", "compose"]


def test_services_start_build_failure_names_stale_generated_build_inputs(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """A committed .phlo copy from an earlier phlo must explain its own build failure."""
    from phlo.cli.commands.services import start as start_module

    phlo_dir = tmp_path / ".phlo"
    (phlo_dir / "dagster").mkdir(parents=True)
    (phlo_dir / "dagster" / "Dockerfile").write_text(
        "FROM python:3.12-slim\nRUN apt-get install bash=5.2.37-2+b9\n"
    )
    (phlo_dir / "docker-compose.yml").write_text("services:\n  dagster: {}\n")
    (phlo_dir / ".env").write_text("")
    (tmp_path / "phlo.yaml").write_text("name: demo\n")
    templates = tmp_path / "templates"
    templates.mkdir()
    (templates / "Dockerfile").write_text("FROM python:3.12-slim\n")
    service = ServiceDefinition(
        name="dagster",
        description="dagster service",
        files=[{"source": "Dockerfile", "dest": "dagster/Dockerfile"}],
        source_path=templates,
    )

    class DagsterFakeDiscovery(FakeDiscovery):
        def __init__(self) -> None:
            super().__init__({"dagster": service}, default_names=("dagster",))

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(start_module, "ServiceDiscovery", DagsterFakeDiscovery)
    monkeypatch.setattr(start_module, "require_container_backend", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(start_module, "get_project_name", lambda: "demo")
    monkeypatch.setattr(
        start_module,
        "run_command",
        lambda cmd, **_kwargs: CompletedProcess(args=cmd, returncode=1),
    )
    monkeypatch.setattr(
        start_module, "_emit_service_lifecycle_events", lambda *_args, **_kwargs: None
    )

    result = CliRunner().invoke(start_module.start_cmd, ["--build"])

    assert result.exit_code == 1, result.output
    assert "Generated build inputs differ from the installed phlo templates" in result.output
    assert "dagster/Dockerfile" in result.output
    assert "phlo services init --force" in result.output


def test_services_start_uses_profile_targets_without_default_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    from phlo.cli.commands.services import start as start_module

    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / "docker-compose.yml").write_text(
        "services:\n  postgres: {}\n  prometheus: {}\n",
    )

    class ProfileTargetFakeDiscovery(FakeDiscovery):
        def get_available_profiles(self) -> set[str]:
            return {"observability"}

        def discover(self) -> dict[str, ServiceDefinition]:
            return {"prometheus": _service("prometheus")}

        def resolve_dependencies(
            self, services: list[ServiceDefinition]
        ) -> list[ServiceDefinition]:
            return services

    profile_calls: list[tuple[str, ...]] = []
    docker_calls: list[list[str]] = []

    def _fake_get_profile_service_names(profiles: tuple[str, ...]) -> list[str]:
        profile_calls.append(profiles)
        return ["prometheus"]

    def _fake_run_command(cmd: list[str], check=False, capture_output=False) -> CompletedProcess:
        docker_calls.append(cmd)
        return CompletedProcess(args=cmd, returncode=0)

    monkeypatch.setattr(start_module, "ensure_phlo_dir", lambda: phlo_dir)
    monkeypatch.setattr(start_module, "ServiceDiscovery", ProfileTargetFakeDiscovery)
    monkeypatch.setattr(start_module, "get_project_name", lambda: "demo-project")
    monkeypatch.setattr(start_module, "get_profile_service_names", _fake_get_profile_service_names)
    monkeypatch.setattr(start_module, "compose_base_cmd", lambda **_kwargs: ["docker", "compose"])
    monkeypatch.setattr(start_module, "run_command", _fake_run_command)
    monkeypatch.setattr(start_module, "require_container_backend", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        start_module, "_emit_service_lifecycle_events", lambda *args, **kwargs: None
    )
    monkeypatch.setattr(start_module, "_run_service_hooks", lambda *args, **kwargs: None)
    monkeypatch.setattr(start_module, "_wait_for_services_ready", _immediately_ready)

    result = CliRunner().invoke(start_module.start_cmd, ["--profile", "observability"])

    assert result.exit_code == 0
    assert profile_calls == [("observability",)]
    assert docker_calls
    assert "prometheus" in docker_calls[0]
    assert "postgres" not in docker_calls[0]


def test_services_start_preflights_env_local_port_collisions(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    from phlo.cli.commands.services import start as start_module

    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / ".env").write_text("DAGSTER_PORT=3000\n")
    (phlo_dir / ".env.local").write_text("DAGSTER_PORT=3300\n")
    compose_file = phlo_dir / "docker-compose.yml"
    compose_file.write_text(
        "services:\n  dagster:\n    ports:\n      - ${DAGSTER_PORT:-3000}:3000\n"
    )

    class FakeBackend:
        def list_project_containers(self, project_name: str):
            return []

    monkeypatch.setattr(
        start_module, "select_project_container_backend", lambda **_kwargs: FakeBackend()
    )
    monkeypatch.setattr(start_module, "_is_host_port_available", lambda port: port != 3300)

    with pytest.raises(click.ClickException) as exc_info:
        start_module._preflight_requested_host_ports(
            plan=StartPreflightPlan(
                phlo_dir=phlo_dir,
                compose_file=compose_file,
                project_root=tmp_path,
                project_name="demo",
                service_names=["dagster"],
                backend_name=None,
            ),
        )

    assert "dagster -> 3300 (DAGSTER_PORT)" in str(exc_info.value)


@pytest.mark.parametrize(
    "port",
    [
        "127.0.0.1:${POSTGRES_PORT:-10000}:5432",
        "{host_ip: 127.0.0.1, target: 5432, published: '${POSTGRES_PORT:-10000}'}",
    ],
)
def test_services_start_preflights_loopback_env_default(
    monkeypatch: pytest.MonkeyPatch, tmp_path, port: str
) -> None:
    from phlo.cli.commands.services import start as start_module

    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    compose_file = phlo_dir / "docker-compose.yml"
    compose_file.write_text(f"services:\n  postgres:\n    ports:\n      - {port}\n")

    class FakeBackend:
        def list_project_containers(self, project_name: str):
            return []

    monkeypatch.delenv("POSTGRES_PORT", raising=False)
    monkeypatch.setattr(
        start_module, "select_project_container_backend", lambda **_kwargs: FakeBackend()
    )
    seen: list[int] = []
    monkeypatch.setattr(
        start_module, "_is_host_port_available", lambda port: seen.append(port) or True
    )

    plan = StartPreflightPlan(
        phlo_dir=phlo_dir,
        compose_file=compose_file,
        project_root=tmp_path,
        project_name="demo",
        service_names=["postgres"],
        backend_name=None,
    )
    start_module._preflight_requested_host_ports(plan=plan)
    assert seen == [10000]

    monkeypatch.setenv("POSTGRES_PORT", "11000")
    start_module._preflight_requested_host_ports(plan=plan)
    assert seen == [10000, 11000]


def test_services_start_preflights_invalid_env_port_values(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    from phlo.cli.commands.services import start as start_module

    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / ".env").write_text("POSTGRES_PORT=not-a-port\n")
    compose_file = phlo_dir / "docker-compose.yml"
    compose_file.write_text(
        "services:\n  postgres:\n    ports:\n      - ${POSTGRES_PORT:-5432}:5432\n"
    )

    class FakeBackend:
        def list_project_containers(self, project_name: str):
            return []

    monkeypatch.setattr(
        start_module, "select_project_container_backend", lambda **_kwargs: FakeBackend()
    )
    monkeypatch.setattr(
        start_module,
        "_is_host_port_available",
        lambda _port: (_ for _ in ()).throw(AssertionError("port bind should not run")),
    )

    with pytest.raises(click.ClickException) as exc_info:
        start_module._preflight_requested_host_ports(
            plan=StartPreflightPlan(
                phlo_dir=phlo_dir,
                compose_file=compose_file,
                project_root=tmp_path,
                project_name="demo",
                service_names=["postgres"],
                backend_name=None,
            ),
        )

    assert "invalid host port value" in str(exc_info.value)
    assert "postgres -> not-a-port (POSTGRES_PORT)" in str(exc_info.value)


def test_services_start_preflight_skips_already_running_project_service(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    from phlo.cli.commands.services import start as start_module

    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    compose_file = phlo_dir / "docker-compose.yml"
    compose_file.write_text(
        "services:\n  dagster:\n    ports:\n      - ${DAGSTER_PORT:-3000}:3000\n"
    )

    class FakeBackend:
        def list_project_containers(self, project_name: str):
            return [
                ContainerInfo(
                    service="dagster",
                    name=f"{project_name}-dagster-1",
                    state="running",
                    labels={"com.docker.compose.service": "dagster"},
                    ports="0.0.0.0:3000->3000/tcp",
                )
            ]

    monkeypatch.setattr(
        start_module, "select_project_container_backend", lambda **_kwargs: FakeBackend()
    )
    monkeypatch.setattr(start_module, "_is_host_port_available", lambda _port: False)

    # A host port held by one of this project's own running containers is not
    # a conflict; the preflight must only reject foreign listeners so restarts
    # of an already-running stack succeed.
    start_module._preflight_requested_host_ports(
        plan=StartPreflightPlan(
            phlo_dir=phlo_dir,
            compose_file=compose_file,
            project_root=tmp_path,
            project_name="demo",
            service_names=["dagster"],
            backend_name=None,
        ),
    )


def test_services_start_includes_setup_companions_for_explicit_targets(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    from phlo.cli.commands.services import start as start_module

    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / "docker-compose.yml").write_text(
        (
            "services:\n"
            "  rustfs-volume-setup:\n"
            "    restart: 'no'\n"
            "  rustfs:\n"
            "    depends_on:\n"
            "      rustfs-volume-setup:\n"
            "        condition: service_completed_successfully\n"
            "  rustfs-setup:\n"
            "    restart: 'no'\n"
            "    depends_on:\n"
            "      rustfs:\n"
            "        condition: service_started\n"
        ),
    )

    rustfs_volume_setup = _service("rustfs-volume-setup")
    rustfs = _service("rustfs", depends_on=["rustfs-volume-setup"])
    rustfs_setup = _service("rustfs-setup", depends_on=["rustfs"])

    class SetupCompanionFakeDiscovery(FakeDiscovery):
        def discover(self) -> dict[str, ServiceDefinition]:
            return {
                rustfs_volume_setup.name: rustfs_volume_setup,
                rustfs.name: rustfs,
                rustfs_setup.name: rustfs_setup,
            }

        def resolve_dependencies(
            self, services: list[ServiceDefinition]
        ) -> list[ServiceDefinition]:
            names = {service.name for service in services}
            ordered = [rustfs_volume_setup, rustfs, rustfs_setup]
            return [service for service in ordered if service.name in names]

        def get_available_profiles(self) -> set[str]:
            return set()

    docker_calls: list[list[str]] = []

    def _fake_run_command(cmd: list[str], check=False, capture_output=False) -> CompletedProcess:
        docker_calls.append(cmd)
        return CompletedProcess(args=cmd, returncode=0)

    monkeypatch.setattr(start_module, "ensure_phlo_dir", lambda: phlo_dir)
    monkeypatch.setattr(start_module, "ServiceDiscovery", SetupCompanionFakeDiscovery)
    monkeypatch.setattr(start_module, "get_project_name", lambda: "demo-project")
    monkeypatch.setattr(start_module, "compose_base_cmd", lambda **_kwargs: ["docker", "compose"])
    monkeypatch.setattr(start_module, "run_command", _fake_run_command)
    monkeypatch.setattr(start_module, "require_container_backend", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        start_module,
        "select_project_container_backend",
        lambda **_kwargs: _ReadinessBackend(
            [
                [
                    ServiceStatus(
                        service="rustfs-volume-setup",
                        state="exited",
                        health=None,
                        exit_code=0,
                    ),
                    ServiceStatus(service="rustfs", state="running", health=None),
                    ServiceStatus(
                        service="rustfs-setup",
                        state="exited",
                        health=None,
                        exit_code=0,
                    ),
                ]
            ]
        ),
    )
    monkeypatch.setattr(
        start_module, "_emit_service_lifecycle_events", lambda *args, **kwargs: None
    )
    monkeypatch.setattr(start_module, "_run_service_hooks", lambda *args, **kwargs: None)
    moments = iter([0.0, 60.0])
    monkeypatch.setattr(start_module, "_readiness_monotonic", lambda: next(moments))

    result = CliRunner().invoke(start_module.start_cmd, ["--service", "rustfs"])

    assert result.exit_code == 0
    assert docker_calls
    assert docker_calls[0][-3:] == ["rustfs-volume-setup", "rustfs", "rustfs-setup"]


@pytest.mark.parametrize(
    ("names", "up", "stopped", "starts", "as_processes"),
    [
        # What prepares a process is done, and cannot reach one from a container.
        (["worker"], ["store"], ["worker"], ["worker"], ["worker"]),
        # A process that it needs comes back too, and what that one needs.
        (
            ["worker"],
            [],
            ["store", "worker"],
            ["store-disk", "store", "worker"],
            ["store", "worker"],
        ),
        # A container starts as ever, with the jobs beside it.
        (["bucket"], ["store"], [], ["bucket", "bucket-setup"], []),
        (["worker"], [], [], ["store-disk", "store", "store-setup", "worker"], []),
    ],
)
def test_one_service_starts_beside_processes(
    monkeypatch: pytest.MonkeyPatch, tmp_path, names, up, stopped, starts, as_processes
) -> None:
    from phlo.cli.commands.services import start as start_module

    (tmp_path / ".phlo").mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(start_module.processes, "running", lambda _root: up)
    note_stopped(tmp_path, stopped)
    bucket = [_service("bucket"), _service("bucket-setup", depends_on=["bucket"])]
    store = [
        _service("store-disk"),
        _service("store", depends_on=["store-disk"]),
        _service("store-setup", depends_on=["store"]),
        _service("worker", depends_on=["store"]),
    ]
    services = bucket if "bucket" in names else store
    chosen, own = start_module._beside_processes(names, services)
    assert ([service.name for service in chosen], sorted(own)) == (starts, as_processes)


@pytest.mark.parametrize(("platform", "as_processes"), [("darwin", {"models"}), ("linux", set())])
def test_what_no_container_can_do_here_runs_beside_them(
    monkeypatch: pytest.MonkeyPatch, tmp_path, platform: str, as_processes: set[str]
) -> None:
    from phlo.cli.commands.services import start as start_module

    (tmp_path / ".phlo").mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.platform", platform)
    monkeypatch.setattr(start_module.processes, "running", lambda _root: [])
    models = _service("models")
    models.dev = {"command": ["serve"], "not_in_containers_on": ["darwin"]}
    services = [_service("store"), models]
    assert start_module._beside_processes([], services) == (services, as_processes)
    assert start_module._beside_processes(["models"], [models]) == ([models], as_processes)


def test_services_start_builds_preflight_plan_for_selected_services(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    from phlo.cli.commands.services import start as start_module

    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / ".env").write_text("", encoding="utf-8")
    (phlo_dir / "docker-compose.yml").write_text(
        "services:\n  postgres:\n    image: postgres:16\n",
        encoding="utf-8",
    )
    postgres = _service("postgres", default=True)
    captured: dict[str, object] = {}

    class PostgresFakeDiscovery(FakeDiscovery):
        def discover(self) -> dict[str, ServiceDefinition]:
            return {postgres.name: postgres}

        def get_available_profiles(self) -> set[str]:
            return set()

    def _fake_run_command(cmd: list[str], check=False, capture_output=False) -> CompletedProcess:
        return CompletedProcess(args=cmd, returncode=0)

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(start_module, "ensure_phlo_dir", lambda: phlo_dir)
    monkeypatch.setattr(start_module, "ServiceDiscovery", PostgresFakeDiscovery)
    monkeypatch.setattr(start_module, "get_project_name", lambda: "demo")
    monkeypatch.setattr(start_module, "compose_base_cmd", lambda **_kwargs: ["docker", "compose"])
    monkeypatch.setattr(start_module, "require_container_backend", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        start_module,
        "_preflight_requested_host_ports",
        lambda **kwargs: captured.update(kwargs),
    )
    monkeypatch.setattr(start_module, "_preflight_required_env_vars", lambda **_kwargs: None)
    monkeypatch.setattr(start_module, "run_command", _fake_run_command)
    monkeypatch.setattr(
        start_module, "_emit_service_lifecycle_events", lambda *args, **kwargs: None
    )
    monkeypatch.setattr(start_module, "_run_service_hooks", lambda *args, **kwargs: None)
    monkeypatch.setattr(start_module, "_wait_for_services_ready", _immediately_ready)

    result = CliRunner().invoke(start_module.start_cmd, ["--service", "postgres"])

    assert result.exit_code == 0
    plan = captured["plan"]
    assert isinstance(plan, StartPreflightPlan)
    assert plan.service_names == ["postgres"]
    assert plan.compose_file.name == "docker-compose.yml"
    assert plan.project_name == "demo"
    assert plan.backend_name is None


def test_services_start_preflights_required_env_for_selected_services(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    from phlo.cli.commands.services import start as start_module

    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / ".env").write_text("OAUTH2_PROXY_CLIENT_ID=\n")
    (phlo_dir / ".env.local").write_text("")
    (tmp_path / "phlo.yaml").write_text("name: demo\n")
    (phlo_dir / "docker-compose.yml").write_text("services:\n  oauth2-proxy: {}\n")

    oauth = ServiceDefinition(
        name="oauth2-proxy",
        description="OAuth proxy",
        category="auth",
        profile="proxy",
        env_vars={
            "OAUTH2_PROXY_CLIENT_ID": {"description": "Client ID"},
            "OAUTH2_PROXY_CLIENT_SECRET": {"description": "Client secret"},
            "OAUTH2_PROXY_PROVIDER": {"default": "oidc", "description": "Provider"},
        },
    )

    class ProxyFakeDiscovery(FakeDiscovery):
        def get_available_profiles(self) -> set[str]:
            return {"proxy"}

        def discover(self) -> dict[str, ServiceDefinition]:
            return {oauth.name: oauth}

    def _unexpected_call(*_args, **_kwargs):
        raise AssertionError("Docker should not run when required env is missing")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(start_module, "ensure_phlo_dir", lambda: phlo_dir)
    monkeypatch.setattr(start_module, "ServiceDiscovery", ProxyFakeDiscovery)
    monkeypatch.setattr(start_module, "get_project_name", lambda: "demo")
    monkeypatch.setattr(start_module, "get_profile_service_names", lambda _profiles: [oauth.name])
    monkeypatch.setattr(start_module, "require_container_backend", _unexpected_call)
    monkeypatch.setattr(start_module, "run_command", _unexpected_call)

    result = CliRunner().invoke(start_module.start_cmd, ["--profile", "proxy"])

    assert result.exit_code != 0
    assert "required environment values are missing" in result.output
    assert "oauth2-proxy: OAUTH2_PROXY_CLIENT_ID" in result.output
    assert "oauth2-proxy: OAUTH2_PROXY_CLIENT_SECRET" in result.output
    assert "OAUTH2_PROXY_PROVIDER" not in result.output


@pytest.mark.parametrize("target", ["typo", "unrendered"])
@pytest.mark.parametrize("native", [False, True], ids=["docker", "native"])
def test_services_start_rejects_unknown_explicit_targets(
    monkeypatch: pytest.MonkeyPatch, tmp_path, target: str, native: bool
) -> None:
    from phlo.cli.commands.services import start as start_module

    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / "docker-compose.yml").write_text("services:\n  rustfs: {}\n")

    class RustfsFakeDiscovery(FakeDiscovery):
        def discover(self) -> dict[str, ServiceDefinition]:
            return {
                "rustfs": _service("rustfs"),
                "unrendered": ServiceDefinition(
                    name="unrendered",
                    description="installed but absent from this project",
                    env_vars={"UNRENDERED_TOKEN": {}},
                    dev={"command": ["unused"]},
                ),
            }

        def get_available_profiles(self) -> set[str]:
            return set()

    monkeypatch.setattr(start_module, "ensure_phlo_dir", lambda: phlo_dir)
    monkeypatch.setattr(start_module, "ServiceDiscovery", RustfsFakeDiscovery)
    monkeypatch.setattr(start_module, "get_project_name", lambda: "demo-project")
    monkeypatch.setattr(
        start_module,
        "require_container_backend",
        lambda *_a, **_kw: pytest.fail("absent targets must fail before backend contact"),
    )

    result = CliRunner().invoke(
        start_module.start_cmd,
        ["--service", f"rustfs,{target}"] + (["--native"] if native else []),
    )

    assert result.exit_code != 0
    assert f"Unknown service name(s): {target}" in result.output
    assert "phlo services init --force" in result.output


@pytest.mark.parametrize("explicit", [False, True], ids=["default", "explicit"])
def test_services_start_ignores_unrendered_discovered_companions(
    monkeypatch: pytest.MonkeyPatch, tmp_path, explicit: bool
) -> None:
    from phlo.cli.commands.services import start as start_module

    postgres = _service("postgres")
    unrendered_setup = ServiceDefinition(
        name="unrendered-db-setup",
        description="installed companion belonging to another project selection",
        depends_on=["postgres"],
        env_vars={"UNRENDERED_TOKEN": {}},
    )
    monkeypatch.setattr(
        start_module,
        "ServiceDiscovery",
        lambda: FakeDiscovery({service.name: service for service in [postgres, unrendered_setup]}),
    )
    result = _invoke_services_start_with_statuses(
        monkeypatch,
        tmp_path,
        compose="services:\n  postgres: {}\n",
        snapshots=[[ServiceStatus(service="postgres", state="running", health=None)]],
        args=["--service", "postgres"] if explicit else [],
    )

    assert result.exit_code == 0, result.output
    assert ("✓ Database is running" if explicit else "  Services   postgres\n") in result.output
    assert "unrendered-db-setup" not in result.output


def test_services_start_requires_full_dependency_match_for_setup_companions(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    from phlo.cli.commands.services import start as start_module

    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / "docker-compose.yml").write_text(
        "services:\n  openmetadata-mysql: {}\n  openmetadata-elasticsearch: {}\n"
        "  openmetadata-setup: {}\n",
    )

    mysql = _service("openmetadata-mysql")
    elasticsearch = _service("openmetadata-elasticsearch")
    setup = _service(
        "openmetadata-setup",
        depends_on=["openmetadata-mysql", "openmetadata-elasticsearch"],
    )

    class OpenMetadataFakeDiscovery(FakeDiscovery):
        def discover(self) -> dict[str, ServiceDefinition]:
            return {
                mysql.name: mysql,
                elasticsearch.name: elasticsearch,
                setup.name: setup,
            }

        def resolve_dependencies(
            self, services: list[ServiceDefinition]
        ) -> list[ServiceDefinition]:
            names = {service.name for service in services}
            ordered = [mysql, elasticsearch, setup]
            return [service for service in ordered if service.name in names]

        def get_available_profiles(self) -> set[str]:
            return set()

    docker_calls: list[list[str]] = []

    def _fake_run_command(cmd: list[str], check=False, capture_output=False) -> CompletedProcess:
        docker_calls.append(cmd)
        return CompletedProcess(args=cmd, returncode=0)

    monkeypatch.setattr(start_module, "ensure_phlo_dir", lambda: phlo_dir)
    monkeypatch.setattr(start_module, "ServiceDiscovery", OpenMetadataFakeDiscovery)
    monkeypatch.setattr(start_module, "get_project_name", lambda: "demo-project")
    monkeypatch.setattr(start_module, "compose_base_cmd", lambda **_kwargs: ["docker", "compose"])
    monkeypatch.setattr(start_module, "run_command", _fake_run_command)
    monkeypatch.setattr(start_module, "require_container_backend", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        start_module, "_emit_service_lifecycle_events", lambda *args, **kwargs: None
    )
    monkeypatch.setattr(start_module, "_run_service_hooks", lambda *args, **kwargs: None)
    monkeypatch.setattr(start_module, "_wait_for_services_ready", _immediately_ready)

    # Dependency edges resolve downwards only: starting a dependency must not
    # pull in services that depend on it, so openmetadata-setup stays stopped.
    result = CliRunner().invoke(start_module.start_cmd, ["--service", "openmetadata-mysql"])

    assert result.exit_code == 0
    assert docker_calls
    assert docker_calls[0][-1] == "openmetadata-mysql"
    assert "openmetadata-setup" not in docker_calls[0]


def test_load_native_env_overrides_merges_env_files(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from phlo.cli.commands.services import processes as processes_module

    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / ".env").write_text("PHLO_API_PORT=54000\nOBSERVATORY_PORT=3001\n")
    (phlo_dir / ".env.local").write_text("PHLO_API_PORT=54001\nSECRET_TOKEN='abc123'\n")

    result = processes_module._load_native_env_overrides(tmp_path)

    assert result["PHLO_API_PORT"] == "54001"
    assert result["OBSERVATORY_PORT"] == "3001"
    assert result["SECRET_TOKEN"] == "abc123"

    monkeypatch.setenv("PHLO_API_PORT", "54002")  # The shell wins, as in Compose.
    assert processes_module._load_native_env_overrides(tmp_path)["PHLO_API_PORT"] == "54002"


def test_native_service_environment_reads_phlo_yaml(tmp_path) -> None:
    """A service's phlo.yaml environment reaches its native process, as in Compose."""
    from phlo.cli.commands.services import processes as processes_module

    (tmp_path / "phlo.yaml").write_text(
        "services:\n"
        "  phlo-api:\n"
        "    environment:\n"
        "      PHLO_AUTHENTICATION_PROVIDER: static\n"
        "      PHLO_AUTH_DEV_MODE: true\n"
        "      PHLO_API_LIMIT: 5\n"
        "      PHLO_EMPTY:\n"
        "  observatory:\n"
        "    enabled: true\n"
    )

    result = processes_module._native_service_environment(tmp_path)

    assert result == {
        "phlo-api": {
            "PHLO_AUTHENTICATION_PROVIDER": "static",
            "PHLO_AUTH_DEV_MODE": "true",
            "PHLO_API_LIMIT": "5",
            "PHLO_EMPTY": "",
        }
    }


def test_launch_native_services_passes_service_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """phlo.yaml service environment wins over the project env files for that service only."""
    import asyncio

    from phlo.cli.commands.services import processes as processes_module

    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / ".env").write_text("PHLO_AUTHENTICATION_PROVIDER=\nSHARED=1\n")
    (tmp_path / "phlo.yaml").write_text(
        "services:\n  api:\n    environment:\n      PHLO_AUTHENTICATION_PROVIDER: static\n"
    )
    monkeypatch.setattr(processes_module, "_emit_service_lifecycle_events", lambda *a, **k: None)
    seen: dict[str, dict[str, str]] = {}

    class _Manager:
        async def start_service(self, svc, env_overrides):
            seen[svc.name] = env_overrides

        def why_not_started(self, _name: str) -> str | None:
            return None

    services = [
        ServiceDefinition(name=name, description=name, image="example:latest")
        for name in ("api", "other")
    ]
    asyncio.run(
        processes_module._launch_native_services(
            services, tmp_path, "demo", "req", _Manager(), set(), {}
        )
    )

    assert seen["api"]["PHLO_AUTHENTICATION_PROVIDER"] == "static"
    assert seen["api"]["SHARED"] == "1"
    assert seen["other"]["PHLO_AUTHENTICATION_PROVIDER"] == ""


@pytest.mark.parametrize("explicit", [False, True], ids=["default", "explicit"])
@pytest.mark.parametrize("add_dependency", [False, True], ids=["remove", "add"])
def test_native_start_uses_rendered_dependency_overrides(
    monkeypatch: pytest.MonkeyPatch, tmp_path, explicit: bool, add_dependency: bool
) -> None:
    """Rendered dependencies replace installed edges without losing native metadata."""
    from phlo.cli.commands.services import start as start_module
    from phlo.plugins.compose.generator import ComposeGenerator
    from phlo.plugins.compose.native import NativeProcessManager

    services = {
        "client": ServiceDefinition(
            name="client",
            description="client",
            image="example:latest",
            depends_on=["store"] if add_dependency else ["store", "removed"],
            dev={"command": [sys.executable, "-c", "import time; time.sleep(60)"]},
        ),
        "store": ServiceDefinition(
            name="store",
            description="store",
            image="example:latest",
            profile="optional",
            env_vars={"STORE_TOKEN": {}},
        ),
        "extra": ServiceDefinition(
            name="extra", description="extra", image="example:latest", profile="optional"
        ),
        "removed": ServiceDefinition(
            name="removed",
            description="removed",
            image="example:latest",
            profile="optional",
            env_vars={"REMOVED_TOKEN": {}},
        ),
    }
    discovery = FakeDiscovery(services)
    dependencies = ["store", "extra"] if add_dependency else ["store"]
    overrides = {"client": {"depends_on": dependencies}}
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / ".env").write_text("STORE_TOKEN=local-store-token\n")
    (tmp_path / "phlo.yaml").write_text(
        "services:\n  client:\n    depends_on: " + str(dependencies)
    )
    (phlo_dir / "docker-compose.yml").write_text(
        ComposeGenerator(discovery).generate_compose(
            list(services.values()), phlo_dir, user_overrides=overrides
        )
    )
    running: set[str] = set()
    processes = []
    original_start = NativeProcessManager.start_service

    async def record_start(self, service, **kwargs):
        process = await original_start(self, service, **kwargs)
        assert process is not None and process.is_running
        processes.append(process)
        return process

    def run_compose(cmd, **_kwargs):
        if "up" in cmd:
            # Model --no-deps: only explicit targets become running containers.
            assert "--no-deps" in cmd
            running.update(cmd[cmd.index("--no-deps") + 1 :])
        return CompletedProcess(args=cmd, returncode=0)

    class Backend(_ReadinessBackend):
        def project_service_statuses(self, _project_name, *, deadline):
            return [ServiceStatus(service=name, state="running", health=None) for name in running]

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(start_module, "ServiceDiscovery", lambda: discovery)
    monkeypatch.setattr(start_module, "get_project_name", lambda: "demo")
    monkeypatch.setattr(start_module, "compose_base_cmd", lambda **_kwargs: ["docker", "compose"])
    monkeypatch.setattr(start_module, "require_container_backend", lambda *_args: None)
    monkeypatch.setattr(start_module, "run_command", run_compose)
    monkeypatch.setattr(start_module, "select_project_container_backend", lambda **_kw: Backend([]))
    monkeypatch.setattr(NativeProcessManager, "start_service", record_start)
    monkeypatch.setattr(start_module, "_emit_service_lifecycle_events", lambda *_a, **_k: None)
    monkeypatch.setattr(start_module, "_run_service_hooks", lambda *_a, **_k: None)
    try:
        args = ["--native", "--detach"] + (["--service", "client"] if explicit else [])
        result = CliRunner().invoke(start_module.start_cmd, args)
        assert result.exit_code == 0, result.output
        assert running == ({"store", "extra"} if add_dependency else {"store"})
        state = json.loads((phlo_dir / "native-processes.json").read_text())
        assert set(state) == {"client"}
        assert all(f"  ✓ {name}\n" in result.output for name in {*running, "client"})
    finally:
        for process in processes:
            process.process.terminate()
            process.process.wait(timeout=5)


@pytest.mark.parametrize("explicit", [False, True], ids=["default", "through-container"])
def test_native_start_launches_the_complete_ordered_selection(
    monkeypatch: pytest.MonkeyPatch, tmp_path, explicit: bool
) -> None:
    """Native launches retain dependency order and omit unselected optional services.

    A container reaches others only on the containers' network, so what one needs is one too.
    """
    from phlo.cli.commands.services import start as start_module
    from phlo.plugins.compose.native import NativeProcessManager

    services = {
        name: ServiceDefinition(
            name=name,
            description=name,
            depends_on=dependencies,
            dev={"command": [sys.executable, "-c", "import time; time.sleep(60)"]}
            if name != "bridge"
            else {},
        )
        for name, dependencies in [
            ("a-client", ["bridge"] if explicit else ["z-server", "missing-external"]),
            ("bridge", ["z-server"]),
            ("z-server", []),
            ("unused", []),
        ]
    }
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / ".env").write_text("")
    (phlo_dir / "docker-compose.yml").write_text(
        "services:\n"
        "  a-client:\n"
        f"    depends_on: {['bridge'] if explicit else ['z-server', 'missing-external']}\n"
        "  z-server: {}\n"
        "  bridge:\n"
        "    profiles: [optional]\n"
        "    depends_on: [z-server]\n"
        "  unused:\n"
        "    profiles: [optional]\n"
    )
    launches = []
    processes = []
    compose_calls = []
    original_start = NativeProcessManager.start_service

    async def record_start(self, service, **kwargs):
        process = await original_start(self, service, **kwargs)
        assert process is not None and process.is_running
        processes.append(process)
        launches.append(service.name)
        return process

    def run_compose(cmd, **_kwargs):
        compose_calls.append(cmd)
        return CompletedProcess(args=cmd, returncode=0)

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(start_module, "ServiceDiscovery", lambda: FakeDiscovery(services))
    monkeypatch.setattr(start_module, "get_project_name", lambda: "demo")
    monkeypatch.setattr(start_module, "compose_base_cmd", lambda **_kwargs: ["docker", "compose"])
    monkeypatch.setattr(start_module, "require_container_backend", lambda *_args: None)
    monkeypatch.setattr(start_module, "run_command", run_compose)
    monkeypatch.setattr(
        start_module,
        "select_project_container_backend",
        lambda **_kwargs: _ReadinessBackend(
            [
                [
                    ServiceStatus(service=name, state="running", health=None)
                    for name in ("bridge", "z-server")
                ]
            ]
        ),
    )
    monkeypatch.setattr(NativeProcessManager, "start_service", record_start)
    monkeypatch.setattr(start_module, "_emit_service_lifecycle_events", lambda *_a, **_k: None)
    monkeypatch.setattr(start_module, "_run_service_hooks", lambda *_a, **_k: None)
    try:
        args = ["--native", "--detach"] + (["--service", "a-client"] if explicit else [])
        result = CliRunner().invoke(start_module.start_cmd, args)
        assert result.exit_code == 0, result.output
        natively = ["a-client"] if explicit else ["z-server", "a-client"]
        assert launches == natively
        state = json.loads((phlo_dir / "native-processes.json").read_text())
        assert set(state) == set(natively)
        up_calls = [cmd for cmd in compose_calls if "up" in cmd]
        if explicit:
            containers = ["z-server", "bridge"]
            assert up_calls == [["docker", "compose", "up", "-d", "--no-deps", *containers]]
            # One that is stopped comes back as a process, also without --native.
            processes[0].process.terminate()
            processes[0].process.wait(timeout=5)
            note_stopped(tmp_path, ["a-client"])
            result = CliRunner().invoke(start_module.start_cmd, ["-d", "--service", "a-client"])
            assert result.exit_code == 0, result.output
            assert (launches, stopped_processes(tmp_path)) == (["a-client", "a-client"], [])
            assert [cmd for cmd in compose_calls if "up" in cmd] == [up_calls[0]] * 2
        else:
            assert up_calls == []
    finally:
        for process in processes:
            process.process.terminate()
            process.process.wait(timeout=5)


def test_services_start_rejects_a_rendered_dependency_cycle(monkeypatch, tmp_path) -> None:
    """A project-rendered cycle is diagnosed before any container starts."""
    from phlo.cli.commands.services import start as start_module

    monkeypatch.setattr(
        start_module,
        "ServiceDiscovery",
        lambda: FakeDiscovery({name: _service(name) for name in ("client", "database")}),
    )
    result = _invoke_services_start_with_statuses(
        monkeypatch,
        tmp_path,
        compose=(
            "services:\n"
            "  client:\n    depends_on: [database]\n"
            "  database:\n    depends_on: [client]\n"
        ),
        snapshots=[],
        args=["--native", "--service", "client"],
    )
    assert result.exit_code == 1, result.output
    assert "Circular dependency detected:" in result.output
    assert "client" in result.output and "database" in result.output


def test_native_start_leaves_an_optional_only_stack_stopped(monkeypatch, tmp_path) -> None:
    """An empty implicit selection must not become an unscoped Compose/native start."""
    from phlo.cli.commands.services import start as start_module
    from phlo.plugins.compose.native import NativeProcessManager

    optional = ServiceDefinition(
        name="optional",
        description="optional",
        dev={"command": [sys.executable, "-c", "import time; time.sleep(60)"]},
    )
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / "docker-compose.yml").write_text(
        "services:\n  optional:\n    profiles: [optional]\n"
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        start_module, "ServiceDiscovery", lambda: FakeDiscovery({"optional": optional})
    )
    monkeypatch.setattr(
        start_module, "run_command", lambda *_a, **_k: pytest.fail("No container should start")
    )
    monkeypatch.setattr(
        NativeProcessManager,
        "start_service",
        lambda *_a, **_k: pytest.fail("No native process should start"),
    )
    result = CliRunner().invoke(start_module.start_cmd, ["--native", "--detach"])
    assert result.exit_code == 0, result.output
    assert "No services selected to start." in result.output
    assert not (phlo_dir / "native-processes.json").exists()


@pytest.mark.parametrize(
    ("failed_name", "failed_process"),
    [
        ("broken", None),
        ("exited", SimpleNamespace(pid=202, is_running=False)),
        ("unhealthy", None),
    ],
)
def test_native_start_reports_failures_without_losing_successful_services(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    failed_name: str,
    failed_process: object | None,
) -> None:
    """Native failures fail the public command but preserve successful state."""
    from phlo.cli.commands.services import processes as processes_module
    from phlo.cli.commands.services import start as start_module
    from phlo.plugins.discovery import ServiceDefinition

    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / ".env").write_text("")
    (phlo_dir / "docker-compose.yml").write_text(
        f"services:\n  healthy: {{}}\n  {failed_name}: {{}}\n"
    )

    successful = ServiceDefinition(
        name="healthy",
        description="healthy service",
        category="core",
        dev={"command": ["healthy"]},
    )
    failed = ServiceDefinition(
        name=failed_name,
        description="failing service",
        category="core",
        dev={"command": [failed_name]},
    )

    class NativeDiscovery(FakeDiscovery):
        def discover(self) -> dict[str, ServiceDefinition]:
            return {successful.name: successful, failed.name: failed}

    class FakeNativeManager:
        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def can_run_dev(self, service: ServiceDefinition) -> bool:
            return bool(service.dev and service.dev.get("command"))

        async def start_service(self, service: ServiceDefinition, **_kwargs):
            if service.name == "healthy":
                return SimpleNamespace(pid=101, is_running=True)
            return failed_process

        def why_not_started(self, _name: str) -> str | None:
            return None

    saved_state: dict[str, dict] = {}
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(start_module, "ensure_phlo_dir", lambda: phlo_dir)
    monkeypatch.setattr(start_module, "get_project_name", lambda: "demo")
    monkeypatch.setattr(start_module, "ServiceDiscovery", NativeDiscovery)
    monkeypatch.setattr(
        start_module,
        "compose_base_cmd",
        lambda **_kwargs: pytest.fail("native-only start must not probe Docker Compose"),
    )
    monkeypatch.setattr("phlo.plugins.compose.native.NativeProcessManager", FakeNativeManager)
    monkeypatch.setattr(processes_module, "_stop_native_processes", lambda *_args: None)
    monkeypatch.setattr(processes_module, "_load_native_state", lambda *_args: {})
    monkeypatch.setattr(
        processes_module,
        "_save_native_state",
        lambda _root, state: saved_state.update(state),
    )
    monkeypatch.setattr(
        processes_module, "_emit_service_lifecycle_events", lambda *_args, **_kwargs: None
    )

    result = CliRunner().invoke(
        start_module.start_cmd,
        ["--native", "--service", "healthy", "--service", failed_name],
    )

    assert result.exit_code == 1, result.output
    assert "  ✓ healthy\n" in result.output
    assert f"Error: {failed_name} did not start" in result.output
    assert set(saved_state) == {"healthy"}
    assert saved_state["healthy"]["pid"] == 101
    assert saved_state["healthy"]["started_at"] > 0
    assert saved_state["healthy"]["log"] == str(tmp_path / ".phlo" / "native-logs" / "healthy.log")


def test_native_start_interrupt_persists_and_cleans_started_services(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """Interrupting a multi-service native start leaves the first service recoverable."""
    from phlo.cli.commands.services import processes as processes_module
    from phlo.cli.commands.services import start as start_module
    from phlo.plugins.discovery import ServiceDefinition

    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / ".env").write_text("")
    (phlo_dir / "docker-compose.yml").write_text("services:\n  first: {}\n  second: {}\n")
    prior_entry = {"pid": 909, "started_at": 1.0, "log": "prior.log"}
    (phlo_dir / "native-processes.json").write_text(json.dumps({"prior": prior_entry}))
    first = ServiceDefinition(
        name="first",
        description="first native service",
        category="core",
        dev={"command": ["first"]},
    )
    second = ServiceDefinition(
        name="second",
        description="second native service",
        category="core",
        dev={"command": ["second"]},
    )

    class NativeDiscovery(FakeDiscovery):
        def discover(self) -> dict[str, ServiceDefinition]:
            return {first.name: first, second.name: second}

    previous_sigterm_handler = object()
    signal_handlers: dict[object, object] = {
        processes_module.signal.SIGTERM: previous_sigterm_handler
    }

    def record_signal(signum, handler):
        """Record the startup SIGTERM handler without changing this test process."""
        previous = signal_handlers.get(signum)
        signal_handlers[signum] = handler
        return previous

    class InterruptingNativeManager:
        def __init__(self, *_args, **_kwargs) -> None:
            self.processes: dict[str, object] = {}

        def can_run_dev(self, service: ServiceDefinition) -> bool:
            return bool(service.dev and service.dev.get("command"))

        async def start_service(self, service: ServiceDefinition, **_kwargs):
            process = SimpleNamespace(pid=101 if service.name == "first" else 102, is_running=True)
            self.processes[service.name] = process
            if service.name == "second":
                handler = signal_handlers[processes_module.signal.SIGTERM]
                handler(processes_module.signal.SIGTERM, None)
            return process

        async def stop_all(self) -> None:
            raise RuntimeError("simulated manager cleanup failure")

        def get_process(self, name: str):
            return self.processes.get(name)

    state_cleanup_calls: list[list[str] | None] = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(start_module, "ensure_phlo_dir", lambda: phlo_dir)
    monkeypatch.setattr(start_module, "get_project_name", lambda: "demo")
    monkeypatch.setattr(start_module, "ServiceDiscovery", NativeDiscovery)
    monkeypatch.setattr(
        "phlo.plugins.compose.native.NativeProcessManager", InterruptingNativeManager
    )
    monkeypatch.setattr(processes_module.signal, "signal", record_signal)
    monkeypatch.setattr(
        processes_module,
        "_stop_native_processes",
        lambda _root, names=None: state_cleanup_calls.append(names),
    )
    monkeypatch.setattr(
        processes_module, "_emit_service_lifecycle_events", lambda *_args, **_kwargs: None
    )

    result = CliRunner().invoke(
        start_module.start_cmd,
        ["--native", "--service", "first", "--service", "second"],
    )

    assert result.exit_code == 1
    assert (
        "Error: Native startup interrupted; current invocation services were stopped."
        in result.output
    )
    assert state_cleanup_calls[-1] == ["first", "second"]
    assert signal_handlers[processes_module.signal.SIGTERM] is previous_sigterm_handler
    state = json.loads((phlo_dir / "native-processes.json").read_text())
    assert state["prior"] == prior_entry
    assert state["first"]["pid"] == 101
    assert state["second"]["pid"] == 102


def test_native_start_sigterm_reaps_only_current_processes(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """SIGTERM preserves unrelated native state while reaping this start's children."""
    from phlo.cli.commands.services import start as start_module
    from phlo.plugins.compose.native import NativeProcessManager
    from phlo.plugins.discovery import ServiceDefinition

    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / ".env").write_text("")
    (phlo_dir / "docker-compose.yml").write_text("services:\n  first: {}\n  second: {}\n")
    prior = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"],
        start_new_session=True,
    )
    prior_entry = {"pid": prior.pid, "started_at": 1.0, "log": "prior.log"}
    (phlo_dir / "native-processes.json").write_text(json.dumps({"prior": prior_entry}))
    first = ServiceDefinition(
        name="first",
        description="first native service",
        category="core",
        dev={"command": [sys.executable, "-c", "import time; time.sleep(60)"]},
    )
    second = ServiceDefinition(
        name="second",
        description="second native service",
        category="core",
        dev={"command": [sys.executable, "-c", "import time; time.sleep(60)"]},
    )

    class NativeDiscovery(FakeDiscovery):
        def discover(self) -> dict[str, ServiceDefinition]:
            return {first.name: first, second.name: second}

    launched_pids: list[int] = []
    original_start_service = NativeProcessManager.start_service

    async def interrupt_after_second(self, service: ServiceDefinition, **kwargs):
        """Interrupt after registration but before the CLI can persist the second process."""
        native_process = await original_start_service(self, service, **kwargs)
        if native_process is not None:
            launched_pids.append(native_process.pid)
        if service.name == "second":
            os.kill(os.getpid(), signal.SIGTERM)
        return native_process

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(start_module, "ensure_phlo_dir", lambda: phlo_dir)
    monkeypatch.setattr(start_module, "get_project_name", lambda: "demo")
    monkeypatch.setattr(start_module, "ServiceDiscovery", NativeDiscovery)
    monkeypatch.setattr(NativeProcessManager, "start_service", interrupt_after_second)
    monkeypatch.setattr(
        start_module, "_emit_service_lifecycle_events", lambda *_args, **_kwargs: None
    )

    try:
        result = CliRunner().invoke(
            start_module.start_cmd,
            ["--native", "--service", "first", "--service", "second"],
        )

        assert result.exit_code == 1
        assert (
            "Error: Native startup interrupted; current invocation services were stopped."
            in result.output
        )
        state = json.loads((phlo_dir / "native-processes.json").read_text())
        assert state == {"prior": prior_entry}
        assert _wait_for_process_exit(launched_pids) is True
        os.kill(prior.pid, 0)
    finally:
        with suppress(ProcessLookupError):
            os.killpg(prior.pid, signal.SIGKILL)
        prior.wait(timeout=5)


def test_native_start_sigterm_fallback_kills_stubborn_current_descendant(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """Fallback group cleanup kills a current child that ignores SIGTERM."""
    from phlo.cli.commands.services import start as start_module
    from phlo.cli.commands.services import utils
    from phlo.plugins.compose.native import NativeProcessManager
    from phlo.plugins.discovery import ServiceDefinition

    # The fallback gives a process ten seconds to leave before it kills it. Count them on a
    # clock that the wait moves itself, and pass them quickly.
    clock = [0.0]

    def sleep(seconds: float) -> None:
        clock[0] += seconds
        # reason: the killed process is real and needs a moment to go.
        time.sleep(0.01)

    monkeypatch.setattr(
        utils,
        "time",
        SimpleNamespace(**vars(time) | {"monotonic": lambda: clock[0], "sleep": sleep}),
    )
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / ".env").write_text("")
    (phlo_dir / "docker-compose.yml").write_text("services:\n  first: {}\n  second: {}\n")
    prior = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"],
        start_new_session=True,
    )
    prior_entry = {"pid": prior.pid, "started_at": 1.0, "log": "prior.log"}
    (phlo_dir / "native-processes.json").write_text(json.dumps({"prior": prior_entry}))
    child_pid_file = tmp_path / "stubborn-child.pid"
    wrapper = (
        "import subprocess, sys, time; "
        "subprocess.Popen([sys.executable, '-c', "
        "'import os, pathlib, signal, sys, time; signal.signal(signal.SIGTERM, "
        "signal.SIG_IGN); pathlib.Path(sys.argv[1]).write_text(str(os.getpid())); time.sleep(60)', "
        "sys.argv[1]]); time.sleep(60)"
    )
    first = ServiceDefinition(
        name="first",
        description="first native service",
        category="core",
        dev={"command": [sys.executable, "-c", wrapper, str(child_pid_file)]},
    )
    second = ServiceDefinition(
        name="second",
        description="second native service",
        category="core",
        dev={"command": [sys.executable, "-c", "import time; time.sleep(60)"]},
    )

    class NativeDiscovery(FakeDiscovery):
        def discover(self) -> dict[str, ServiceDefinition]:
            return {first.name: first, second.name: second}

    original_start_service = NativeProcessManager.start_service

    async def interrupt_before_second(self, service: ServiceDefinition, **kwargs):
        """Wait for the stubborn child, then interrupt before the next spawn."""
        if service.name == "second":
            deadline = time.monotonic() + 5
            while not child_pid_file.exists() and time.monotonic() < deadline:
                await asyncio.sleep(0.01)
            assert child_pid_file.exists()
            os.kill(os.getpid(), signal.SIGTERM)
        return await original_start_service(self, service, **kwargs)

    async def failed_stop_all(self) -> None:
        """Force the CLI onto persisted-state fallback cleanup."""
        raise RuntimeError("simulated stop_all failure")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(start_module, "ensure_phlo_dir", lambda: phlo_dir)
    monkeypatch.setattr(start_module, "get_project_name", lambda: "demo")
    monkeypatch.setattr(start_module, "ServiceDiscovery", NativeDiscovery)
    monkeypatch.setattr(NativeProcessManager, "start_service", interrupt_before_second)
    monkeypatch.setattr(NativeProcessManager, "stop_all", failed_stop_all)
    monkeypatch.setattr(
        start_module, "_emit_service_lifecycle_events", lambda *_args, **_kwargs: None
    )

    try:
        result = CliRunner().invoke(
            start_module.start_cmd,
            ["--native", "--service", "first", "--service", "second"],
        )

        assert result.exit_code == 1
        assert (
            "Error: Native startup interrupted; current invocation services were stopped."
            in result.output
        )
        state = json.loads((phlo_dir / "native-processes.json").read_text())
        assert state == {"prior": prior_entry}
        assert _wait_for_process_exit([int(child_pid_file.read_text())]) is True
        os.kill(prior.pid, 0)
    finally:
        with suppress(ProcessLookupError):
            os.killpg(prior.pid, signal.SIGKILL)
        prior.wait(timeout=5)


def _wait_for_process_exit(pids: list[int]) -> bool:
    """Return whether every PID is absent before the bounded deadline."""
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        remaining: list[int] = []
        for pid in pids:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                continue
            remaining.append(pid)
        if not remaining:
            return True
        time.sleep(0.05)
    return False


def _invoke_start_with_production(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    *,
    environment: str,
    preflight_behaviour: str,
    snapshots: list[list[ServiceStatus]] | None = None,
):
    """Invoke services start with a controlled production preflight seam."""
    from phlo.cli.commands.services import start as start_module

    tmp_path.mkdir(parents=True, exist_ok=True)
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / ".env").write_text(f"PHLO_ENVIRONMENT={environment}\n")
    (phlo_dir / "docker-compose.yml").write_text(
        "# Dev mode: false\nservices:\n  postgres:\n    image: x\n"
    )
    (phlo_dir / ".env.local").write_text("POSTGRES_PASSWORD=independent-secret\n")
    backend_calls: list[str] = []
    backend = _ReadinessBackend(snapshots or [])

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(start_module, "ensure_phlo_dir", lambda: phlo_dir)
    monkeypatch.setattr(start_module, "get_project_name", lambda: "demo")
    monkeypatch.setattr(start_module, "compose_base_cmd", lambda **_kwargs: ["docker", "compose"])
    monkeypatch.setattr(
        start_module,
        "require_container_backend",
        lambda *_args, **_kwargs: backend_calls.append("require_container_backend"),
    )
    monkeypatch.setattr(start_module, "select_project_container_backend", lambda **_kwargs: backend)
    monkeypatch.setattr(
        start_module,
        "run_command",
        lambda cmd, **_kwargs: CompletedProcess(args=cmd, returncode=0),
    )
    monkeypatch.setattr(
        start_module, "_emit_service_lifecycle_events", lambda *_args, **_kwargs: None
    )
    monkeypatch.setattr(start_module, "_run_service_hooks", lambda *_args, **_kwargs: None)

    preflight_calls: list[str] = []

    if preflight_behaviour == "fail":

        def _fail(plan, **_kwargs):
            preflight_calls.append("preflight")
            import click

            raise click.ClickException("production readiness failed; checks: env.production")

        monkeypatch.setattr(start_module, "_run_production_preflight", _fail)
    elif preflight_behaviour == "pass":

        def _pass(plan, **_kwargs):
            preflight_calls.append("preflight")

        monkeypatch.setattr(start_module, "_run_production_preflight", _pass)
    else:
        monkeypatch.setattr(start_module, "_run_production_preflight", lambda plan, **_kwargs: None)

    result = CliRunner().invoke(start_module.start_cmd, [])
    return result, backend_calls, preflight_calls


def test_start_production_failing_preflight_never_contacts_backend(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    result, backend_calls, preflight_calls = _invoke_start_with_production(
        monkeypatch,
        tmp_path,
        environment="production",
        preflight_behaviour="fail",
    )
    assert preflight_calls == ["preflight"]
    assert backend_calls == []
    assert result.exit_code != 0
    assert "production readiness failed" in result.output


def test_start_production_passing_preflight_preserves_startup_ordering(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    result, backend_calls, preflight_calls = _invoke_start_with_production(
        monkeypatch,
        tmp_path,
        environment="production",
        preflight_behaviour="pass",
        snapshots=[
            [ServiceStatus(service="postgres", state="running", health=None)],
        ],
    )
    assert preflight_calls == ["preflight"]
    assert backend_calls == ["require_container_backend"]
    assert result.exit_code == 0, result.output


def test_start_production_preflight_runs_only_when_production(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    dev_dir = tmp_path / "dev"
    prod_dir = tmp_path / "prod"
    result_dev, backend_calls_dev, preflight_calls_dev = _invoke_start_with_production(
        monkeypatch,
        dev_dir,
        environment="dev",
        preflight_behaviour="pass",
        snapshots=[
            [ServiceStatus(service="postgres", state="running", health=None)],
        ],
    )
    assert preflight_calls_dev == []
    assert backend_calls_dev == ["require_container_backend"]
    assert result_dev.exit_code == 0, result_dev.output

    result_prod, backend_calls_prod, preflight_calls_prod = _invoke_start_with_production(
        monkeypatch,
        prod_dir,
        environment="production",
        preflight_behaviour="pass",
        snapshots=[
            [ServiceStatus(service="postgres", state="running", health=None)],
        ],
    )
    assert preflight_calls_prod == ["preflight"]
    assert backend_calls_prod == ["require_container_backend"]
    assert result_prod.exit_code == 0, result_prod.output


@pytest.mark.parametrize(
    "capability_state,auth_status,provider",
    [
        ("ready", 200, "local"),
        ("configured", 200, "local"),
        ("ready", 403, "local"),
        ("ready", 200, "jwt"),
    ],
)
def test_saved_local_configuration_starts_without_repeated_flag(
    tmp_path, monkeypatch, capability_state, auth_status, provider
):
    import httpx
    import yaml

    from phlo.cli.commands.services import preflight, start
    from phlo.cli.commands.services.init import init_cmd
    from phlo.infrastructure.sign_in import local_subject

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PHLO_AUTHZ_TOKEN", raising=False)
    generated = CliRunner().invoke(init_cmd, ["--observatory-dev", "--auth"])
    assert generated.exit_code == 0, generated.output
    for name in ("audit", "state", "observatory"):
        shutil.rmtree(tmp_path / ".phlo" / name)
    retained = tmp_path / ".phlo/logs/retained.log"
    retained.write_text("existing operator data")
    retained_stat = retained.stat()
    if provider == "jwt":
        # A real identity provider instead of the local one.
        project_path = tmp_path / "phlo.yaml"
        project = yaml.safe_load(project_path.read_text())
        project["services"]["dex"]["enabled"] = False
        project_path.write_text(yaml.safe_dump(project))
    paths = [
        tmp_path / "phlo.yaml",
        *list((tmp_path / ".phlo").rglob("*.yaml")),
        tmp_path / ".phlo/docker-compose.yml",
    ]
    before = {path: path.read_bytes() for path in paths}
    compose = yaml.safe_load((tmp_path / ".phlo/docker-compose.yml").read_text())
    # docker compose config reports ports as mappings; the gateway publishes the UIs.
    compose["services"]["gateway"]["ports"] = [
        {"host_ip": "127.0.0.1", "target": listen, "published": str(listen)}
        for listen in (4000, 3001)
    ]
    monkeypatch.setattr(preflight, "local_access_token", lambda *_a, **_kw: "local-token")
    seen_authorization = set()

    def command(cmd, **kwargs):
        output = json.dumps(compose) if "config" in cmd else json.dumps({"state": "current"})
        return CompletedProcess(cmd, 0, stdout=output)

    monkeypatch.setattr(start, "run_command", command)
    monkeypatch.setattr(preflight, "run_command", command)
    monkeypatch.setattr(start, "require_container_backend", lambda *_a: None)
    monkeypatch.setattr(start, "_preflight_requested_host_ports", lambda **_kw: None)
    monkeypatch.setattr(start, "_wait_and_report_start", lambda *_a, **_kw: None)
    monkeypatch.setattr(start, "_emit_service_lifecycle_events", lambda *_a, **_kw: None)
    # One readiness attempt, then the wait between attempts passes the deadline.
    now = [0.0]
    monkeypatch.setattr(preflight, "sleep", lambda _seconds: now.__setitem__(0, 1000.0))
    monkeypatch.setattr(preflight, "monotonic", lambda: now[0])

    def respond(request):
        seen_authorization.add(request.headers.get("authorization"))
        bodies = {
            "/api/v1/me": {"subject": local_subject()},
            "/api/v1/environments": {"default_environment": "sandbox"},
            "/api/v1/readiness": {
                "env": "sandbox",
                "capabilities": {
                    "orchestration": [{"state": capability_state}],
                    "problems": [{"state": "ready"}],
                    "query_preview": [{"state": "disabled"}],
                },
            },
            "/api/v1/overview": {"env": "sandbox"},
        }
        if request.url.port == 3001:
            return httpx.Response(
                200,
                text="<html><title>Home · phlo</title></html>",
                headers={"content-type": "text/html"},
            )
        return httpx.Response(auth_status, json=bodies[request.url.path])

    client = httpx.Client(transport=httpx.MockTransport(respond))
    monkeypatch.setattr(preflight.httpx, "Client", lambda **_kw: client)
    report = tmp_path / ".phlo/observatory-ready.json"
    report.write_text(json.dumps({"state": "ready", "env": "stale"}))
    result = CliRunner().invoke(start.start_cmd, [])
    success = provider == "jwt" or (capability_state == "ready" and auth_status == 200)
    if provider == "local":
        assert seen_authorization == {"Bearer local-token"}
    assert (result.exit_code == 0) is success, result.output
    assert all((tmp_path / ".phlo" / name).is_dir() for name in ("audit", "state", "observatory"))
    assert retained.read_text() == "existing operator data"
    assert retained.stat().st_mode == retained_stat.st_mode
    if os.name == "posix":
        assert retained.stat().st_uid == retained_stat.st_uid
    assert report.exists() is success
    if success:
        receipt = json.loads(report.read_text())
        if provider == "jwt":
            assert receipt["state"] == "verification_required"
            assert "url" not in receipt
            assert "Open Observatory:" not in result.output
        else:
            assert receipt["url"] == "http://127.0.0.1:3001/?env=sandbox"
        assert receipt["schema_version"] == 1
        assert receipt["observed_at"]
        assert receipt["browser_login_verified"] is False
    assert {path: path.read_bytes() for path in paths} == before


def test_a_refusal_names_the_upgrade_that_moves_the_roles(tmp_path, monkeypatch) -> None:
    """Nobody has rights while the roles are where phlo no longer looks."""
    from phlo.cli.commands.services import preflight

    def refused(*_args, **_options):
        raise click.ClickException("Local authentication or authorization failed.")

    monkeypatch.setattr(preflight, "_observe_local_dashboard", refused)
    (tmp_path / "phlo.yaml").write_text("format_version: 2\nname: demo\n")
    old = tmp_path / ".phlo" / "authorization"
    old.mkdir(parents=True)
    arguments = (tmp_path / ".phlo", "sandbox", "http://api", "http://ui")

    with pytest.raises(click.ClickException, match="authorization failed"):
        preflight.wait_for_dashboard(*arguments)

    (old / "roles.yaml").write_text("roles: {admin: {}}\n")
    with pytest.raises(click.ClickException, match="phlo services upgrade --output"):
        preflight.wait_for_dashboard(*arguments)


def test_settings_an_upgrade_bakes_into_compose_count_as_set(tmp_path, monkeypatch) -> None:
    """Verify start accepts required settings an upgrade wrote as Compose defaults."""
    from phlo.cli.commands.services import required_env

    monkeypatch.chdir(tmp_path)
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (tmp_path / "phlo.yaml").write_text("name: demo\n", encoding="utf-8")
    (phlo_dir / "docker-compose.yml").write_text(
        "services:\n"
        "  oauth2-proxy:\n"
        "    environment:\n"
        "      OAUTH2_PROXY_CLIENT_ID: ${OAUTH2_PROXY_CLIENT_ID:-phlo}\n"
        "      OAUTH2_PROXY_OIDC_ISSUER_URL: ${OAUTH2_PROXY_OIDC_ISSUER_URL:-}\n",
        encoding="utf-8",
    )
    service = _service("oauth2-proxy")
    service.env_vars = {"OAUTH2_PROXY_CLIENT_ID": {}, "OAUTH2_PROXY_OIDC_ISSUER_URL": {}}
    for name in service.env_vars:
        monkeypatch.delenv(name, raising=False)

    missing = required_env.missing_required_env_vars(
        phlo_dir=phlo_dir, project_root=tmp_path, services=[service]
    )

    assert missing == {"oauth2-proxy": ["OAUTH2_PROXY_OIDC_ISSUER_URL"]}


def _unready_plan(tmp_path):
    from types import SimpleNamespace

    (tmp_path / ".phlo").mkdir(exist_ok=True)
    return SimpleNamespace(
        phlo_dir=tmp_path / ".phlo",
        project_root=tmp_path,
        project_name="demo",
        environment="production",
        compose_file=tmp_path / ".phlo" / "docker-compose.yml",
        service_names=[],
    )


@pytest.mark.parametrize("opt_out", ["default", "flag", "env"])
def test_production_start_refuses_failed_readiness_unless_explicitly_allowed(
    monkeypatch: pytest.MonkeyPatch, tmp_path, capsys, opt_out
) -> None:
    import click

    import phlo.cli.commands.services.start as start_module
    from phlo.security import production_preflight as pp

    for key in ("PHLO_ALLOW_UNREADY_PRODUCTION",):
        monkeypatch.delenv(key, raising=False)
    if opt_out == "env":
        monkeypatch.setenv("PHLO_ALLOW_UNREADY_PRODUCTION", "true")
    plan = _unready_plan(tmp_path)
    check = pp.ProductionReadinessCheck(
        id=pp.ProductionReadinessCheckId.AUDIT_KEY_BACKEND,
        state=pp.ProductionReadinessState.FAILED,
        message="audit HMAC keys are not configured: PHLO_AUDIT_HMAC_KEY",
        remediation="",
        source="effective environment",
    )
    report = pp.ProductionReadinessReport(
        schema_version="1",
        stage="static_preflight",
        report_id="r",
        environment="production",
        generated_at="now",
        passed=False,
        services=(),
        digests={},
        checks=(check,),
    )
    monkeypatch.setattr(pp, "run_production_readiness", lambda **_kwargs: report)
    monkeypatch.setattr(
        "phlo.cli.commands.services.preflight.discover_readiness_capabilities", lambda: None
    )

    if opt_out == "default":
        with pytest.raises(click.ClickException, match="--allow-unready-production"):
            start_module._run_production_preflight(plan)
        return
    start_module._run_production_preflight(plan, allow_unready=opt_out == "flag")
    err = capsys.readouterr().err
    assert "! Starting production although the readiness checks failed" in err
    assert "  audit.key_backend: audit HMAC keys are not configured" in err


def test_services_start_passes_changed_settings_on_to_compose(
    monkeypatch: pytest.MonkeyPatch, tmp_path, capsys: pytest.CaptureFixture[str]
) -> None:
    from phlo.cli.commands.services import start as start_module
    from phlo.config.layout import env_defaults_path

    phlo_dir = tmp_path / ".phlo"
    defaults = env_defaults_path(phlo_dir)
    defaults.parent.mkdir(parents=True, exist_ok=True)
    defaults.write_text("# Ports\nPOSTGRES_PORT=10000\nKEPT=1\nDB_PASSWORD=\n")
    compose = phlo_dir / "docker-compose.yml"
    compose.write_text("ports: ['${POSTGRES_PORT:-10000}:5432', '${API_PORT:-4000}:4000']\n")
    (tmp_path / "phlo.yaml").write_text(
        "env:\n  POSTGRES_PORT: 10100\n  API_PORT: 4100\n  UNUSED: 1\n  DB_PASSWORD: secret\n"
    )
    database = SimpleNamespace(env_vars={"DB_PASSWORD": {"secret": True}, "POSTGRES_PORT": {}})
    discovery = SimpleNamespace(discover=lambda: {"postgres": database})
    monkeypatch.setattr(start_module, "git_source_env", dict)

    start_module._update_generated_settings(phlo_dir, tmp_path, compose, discovery)
    written = "# Ports\nPOSTGRES_PORT=10100\nKEPT=1\nDB_PASSWORD=\nAPI_PORT=4100\n"
    assert defaults.read_text() == written

    start_module._update_generated_settings(phlo_dir, tmp_path, compose, discovery)
    assert defaults.read_text() == written
    assert capsys.readouterr().out == ""
