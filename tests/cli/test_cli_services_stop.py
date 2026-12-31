"""Tests for "phlo services stop".

Pins that stop runs compose down through the backend selected with --backend,
with infrastructure wiring stubbed out.
"""

from __future__ import annotations

import signal
from subprocess import CompletedProcess

import pytest
from click.testing import CliRunner

from phlo.cli.commands.services.stop import stop_cmd
from phlo.plugins.compose.native import stopped_processes

pytestmark = pytest.mark.usefixtures("installed_once")


def test_services_stop_uses_podman_backend(monkeypatch, tmp_path) -> None:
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

    class UnavailableStatusBackend:
        def list_project_containers(self, project_name: str):
            raise RuntimeError("Container status unavailable after shutdown")

    monkeypatch.setattr(
        "phlo.cli.commands.services.stop.select_project_container_backend",
        lambda **_kwargs: UnavailableStatusBackend(),
    )
    monkeypatch.setattr(
        "phlo.cli.commands.services.stop.require_container_backend",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr("phlo.cli.commands.services.stop.ensure_compose_project", lambda: phlo_dir)
    monkeypatch.setattr("phlo.cli.commands.services.stop.get_project_name", lambda: "demo")
    monkeypatch.setattr("phlo.cli.commands.services.stop.run_compose", _fake_run_compose)
    monkeypatch.setattr(
        "phlo.cli.commands.services.stop._emit_service_lifecycle_events",
        lambda *args, **kwargs: None,
    )

    result = CliRunner().invoke(stop_cmd, ["--backend", "podman"])

    assert result.exit_code == 0, result.output
    assert calls
    assert calls[0][:2] == ["podman", "compose"]
    assert calls[0][-2:] == ["down", "--remove-orphans"]


def test_services_stop_down_includes_optional_profiles(monkeypatch, tmp_path) -> None:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / "docker-compose.yml").write_text("services:\n  postgres: {}\n  phlo-api: {}\n")
    (phlo_dir / ".env").write_text("")
    monkeypatch.chdir(tmp_path)

    calls: list[list[str]] = []

    class FakeDiscovery:
        def get_available_profiles(self) -> set[str]:
            return {"api", "observability"}

    def _fake_run_compose(
        cmd: list[str],
        *,
        check: bool = False,
        capture_output: bool = False,
    ) -> CompletedProcess:
        calls.append(cmd)
        return CompletedProcess(cmd, 0)

    monkeypatch.setattr(
        "phlo.cli.commands.services.stop.require_container_backend",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr("phlo.cli.commands.services.stop.ensure_compose_project", lambda: phlo_dir)
    monkeypatch.setattr("phlo.cli.commands.services.stop.get_project_name", lambda: "demo")
    monkeypatch.setattr("phlo.cli.commands.services.stop.run_compose", _fake_run_compose)
    monkeypatch.setattr("phlo.cli.commands.services.stop.ServiceDiscovery", FakeDiscovery)
    monkeypatch.setattr(
        "phlo.cli.commands.services.stop._emit_service_lifecycle_events",
        lambda *args, **kwargs: None,
    )

    result = CliRunner().invoke(stop_cmd)

    assert result.exit_code == 0, result.output
    # Compose only considers default services unless every profile is passed
    # explicitly; stop must enumerate them all so profile services go down too.
    assert "--profile" in calls[0]
    assert calls[0].count("--profile") == 2
    assert "api" in calls[0]
    assert "observability" in calls[0]
    assert calls[0][-2:] == ["down", "--remove-orphans"]


def test_services_stop_profile_with_volumes_uses_down(monkeypatch, tmp_path) -> None:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / "docker-compose.yml").write_text("services:\n  postgres: {}\n  phlo-api: {}\n")
    (phlo_dir / ".env").write_text("")
    monkeypatch.chdir(tmp_path)

    calls: list[list[str]] = []

    class FakeDiscovery:
        def get_available_profiles(self) -> set[str]:
            return {"api"}

    class FakeBackend:
        def list_project_containers(self, project_name: str):
            return []

    def _fake_run_compose(
        cmd: list[str],
        *,
        check: bool = False,
        capture_output: bool = False,
    ) -> CompletedProcess:
        calls.append(cmd)
        return CompletedProcess(cmd, 0)

    monkeypatch.setattr(
        "phlo.cli.commands.services.stop.require_container_backend",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr("phlo.cli.commands.services.stop.ensure_compose_project", lambda: phlo_dir)
    monkeypatch.setattr("phlo.cli.commands.services.stop.get_project_name", lambda: "demo")
    monkeypatch.setattr("phlo.cli.commands.services.stop.run_compose", _fake_run_compose)
    monkeypatch.setattr("phlo.cli.commands.services.stop.ServiceDiscovery", FakeDiscovery)
    monkeypatch.setattr(
        "phlo.cli.commands.services.stop.select_project_container_backend",
        lambda **_kwargs: FakeBackend(),
    )
    monkeypatch.setattr(
        "phlo.cli.commands.services.stop._emit_service_lifecycle_events",
        lambda *args, **kwargs: None,
    )

    result = CliRunner().invoke(stop_cmd, ["--profile", "api", "--volumes", "--yes"])

    assert result.exit_code == 0, result.output
    assert calls
    assert calls[0][-3:] == ["down", "--remove-orphans", "-v"]
    assert "--profile" in calls[0]
    assert "api" in calls[0]


def test_services_stop_fails_when_containers_remain(monkeypatch, tmp_path) -> None:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / "docker-compose.yml").write_text("services:\n  postgres: {}\n")
    (phlo_dir / ".env").write_text("")
    monkeypatch.chdir(tmp_path)

    def _fake_run_compose(
        cmd: list[str],
        *,
        check: bool = False,
        capture_output: bool = False,
    ) -> CompletedProcess:
        return CompletedProcess(cmd, 0)

    class FakeBackend:
        def list_project_containers(self, project_name: str):
            from phlo.cli.infrastructure.container_backend import ContainerInfo

            return [
                ContainerInfo(
                    service="postgres",
                    name=f"{project_name}-postgres-1",
                    state="running",
                    labels={},
                    ports="",
                )
            ]

    monkeypatch.setattr(
        "phlo.cli.commands.services.stop.require_container_backend",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr("phlo.cli.commands.services.stop.ensure_compose_project", lambda: phlo_dir)
    monkeypatch.setattr("phlo.cli.commands.services.stop.get_project_name", lambda: "demo")
    monkeypatch.setattr("phlo.cli.commands.services.stop.run_compose", _fake_run_compose)
    monkeypatch.setattr(
        "phlo.cli.commands.services.stop.select_project_container_backend",
        lambda **_kwargs: FakeBackend(),
    )
    monkeypatch.setattr(
        "phlo.cli.commands.services.stop._emit_service_lifecycle_events",
        lambda *args, **kwargs: None,
    )

    result = CliRunner().invoke(stop_cmd)

    assert result.exit_code != 0
    assert "containers still running" in result.output


def test_services_stop_requires_initialized_services(monkeypatch, tmp_path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "phlo.cli.commands.services.stop.require_container_backend",
        lambda *_args, **_kwargs: None,
    )

    result = CliRunner().invoke(stop_cmd)

    assert result.exit_code == 1
    assert "phlo services have not been initialized" in result.output
    assert "Run: phlo services init" in result.output


def test_services_stop_native_only_skips_container_backend(monkeypatch, tmp_path) -> None:
    from phlo.cli.commands.services import utils as service_utils

    monkeypatch.chdir(tmp_path)
    service_utils._save_native_state(tmp_path, {"api": {"pid": 123}})

    def process_is_already_gone(pid: int, sig: int) -> None:
        assert (pid, sig) == (123, signal.SIGTERM)
        raise ProcessLookupError

    monkeypatch.setattr(service_utils.os, "killpg", process_is_already_gone)
    monkeypatch.setattr(
        "phlo.cli.commands.services.stop.require_container_backend",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("backend unavailable")),
    )
    monkeypatch.setattr(
        "phlo.cli.commands.services.stop.run_compose",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("container command ran")),
    )

    result = CliRunner().invoke(stop_cmd, ["--native"])

    assert result.exit_code == 0, result.output
    assert "The services that ran as processes stopped" in result.output
    assert service_utils._load_native_state(tmp_path) == {}
    assert not service_utils.native_state_path(tmp_path).exists()


def test_services_stop_native_only_succeeds_without_tracked_processes(
    monkeypatch, tmp_path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "phlo.cli.commands.services.stop.require_container_backend",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("backend unavailable")),
    )

    result = CliRunner().invoke(stop_cmd, ["--native"])

    assert result.exit_code == 0, result.output
    assert "The services that ran as processes stopped" in result.output


def _stops_beside_processes(monkeypatch, tmp_path, args: list[str]) -> tuple[list[str], list[str]]:
    """What is stopped as a process, and what Compose is asked for."""
    from phlo.cli.commands.services import processes, stop

    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir()
    (phlo_dir / "docker-compose.yml").write_text(
        "services:\n  postgres: {}\n  observatory: {}\n  phlo-api: {}\n  trino: {}\n"
    )
    monkeypatch.chdir(tmp_path)
    processes._save_native_state(
        tmp_path,
        {
            "observatory": {"pid": 11, "started_at": 3},
            "phlo-api": {"pid": 12, "started_at": 2},
            "postgres": {"pid": 13, "started_at": 1},
        },
    )
    stopped: list[str] = []
    composed: list[list[str]] = []
    monkeypatch.setattr(stop, "get_profile_service_names", lambda _names: ["phlo-api"])
    monkeypatch.setattr(
        processes, "_stop_native_services", lambda _root, names, _request: stopped.extend(names)
    )
    monkeypatch.setattr(stop, "require_container_backend", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(stop, "ensure_compose_project", lambda: phlo_dir)
    monkeypatch.setattr(stop, "get_project_name", lambda: "demo")
    monkeypatch.setattr(stop, "_remaining_project_containers", lambda *_args: [])
    monkeypatch.setattr(stop, "_emit_service_lifecycle_events", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(stop, "stop_with_services", lambda _root: None)
    monkeypatch.setattr(
        stop,
        "run_compose",
        lambda cmd, **_kwargs: composed.append(cmd) or CompletedProcess(cmd, 0),
    )
    result = CliRunner().invoke(stop_cmd, args)
    assert result.exit_code == 0, result.output
    return stopped, composed[0]


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        # What needs the others stops first.
        ([], ["observatory", "phlo-api", "postgres"]),
        (["--service", "observatory"], ["observatory"]),
        (["--service", "trino"], []),
        (["--profile", "api"], ["phlo-api"]),
        # Deleting the volumes takes the whole project down.
        (["--profile", "api", "--volumes", "--yes"], ["observatory", "phlo-api", "postgres"]),
    ],
)
def test_stop_also_stops_the_processes_beside_the_containers(
    monkeypatch, tmp_path, args, expected
) -> None:
    stopped, composed = _stops_beside_processes(monkeypatch, tmp_path, args)

    assert stopped == expected
    assert "stop" in composed or "down" in composed


def test_a_process_that_is_stopped_is_told_from_one_that_ended(monkeypatch, tmp_path) -> None:
    from phlo.cli.commands.services import processes, stop

    up = {"phlo-api"}
    monkeypatch.setattr(processes, "running", lambda _root: sorted(up))
    monkeypatch.setattr(processes, "_pid_running", lambda _pid: True)
    _stops_beside_processes(monkeypatch, tmp_path, ["--service", "observatory"])
    assert stopped_processes(tmp_path) == ["observatory"]

    # What did not run was not stopped by anyone now.
    monkeypatch.setattr(stop, "_stop_native_services", lambda *_args: up.clear())
    assert CliRunner().invoke(stop_cmd, ["--native"]).exit_code == 0
    assert stopped_processes(tmp_path) == ["observatory", "phlo-api"]
