"""`phlo monitor`: where it refuses to start, and how it starts the screen."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import click
import pytest
from click.testing import CliRunner
from phlo.cli.main import cli

from phlo_monitor import cli as monitor_command


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / ".phlo").mkdir()
    (tmp_path / "phlo.yaml").write_text("name: fresh\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PHLO_PROJECT_ROOT", str(tmp_path))
    return tmp_path


def test_outside_a_project_it_says_where_to_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(monitor_command, "_screen_binary", lambda: pytest.fail("no screen"))
    monkeypatch.setattr("phlo.runs.journal.journal_root", lambda *args: None)
    result = CliRunner().invoke(cli, ["monitor"])
    assert result.exit_code != 0
    assert "not a phlo project" in result.output


def test_without_a_terminal_it_points_at_the_json_commands(project: Path) -> None:
    result = CliRunner().invoke(cli, ["monitor"])
    assert result.exit_code != 0
    assert "needs an interactive terminal" in result.output
    assert "phlo services status --json" in result.output


def test_the_screen_starts_the_feed_with_the_same_options(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[list[str]] = []
    monkeypatch.setattr(monitor_command.sys.stdout, "isatty", lambda: True, raising=False)
    monkeypatch.setattr(monitor_command.sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr(monitor_command, "_screen_binary", lambda: Path("/opt/phlo-monitor"))

    def run(command: list[str], check: bool) -> subprocess.CompletedProcess[str]:
        started.append(command)
        return subprocess.CompletedProcess(command, 3)

    monkeypatch.setattr(monitor_command.subprocess, "run", run)
    with pytest.raises(SystemExit) as ended:
        monitor_command.monitor_cmd.callback(
            env="prod", api_url=None, backend_name="docker", feed=False
        )
    assert ended.value.code == 3
    assert started == [
        [
            "/opt/phlo-monitor",
            "--",
            sys.executable,
            "-m",
            "phlo",
            "monitor",
            "--feed",
            "--env",
            "prod",
            "--backend",
            "docker",
        ]
    ]


def test_a_missing_screen_is_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing() -> Path:
        raise monitor_command.ScreenMissing("Install Go and run it again.")

    monkeypatch.setattr(monitor_command, "binary_path", missing)
    with pytest.raises(click.ClickException) as raised:
        monitor_command._screen_binary()
    assert "phlo monitor cannot start" in raised.value.message
    assert "Install Go and run it again." in raised.value.message


class _Runtime:
    """A container runtime that reports state and output, nothing else."""

    name = "docker"

    def __init__(self) -> None:
        self.output_asked: list[str] = []

    def check_available(self) -> tuple[bool, str | None]:
        return True, None

    def project_events(self, *args: object, **kwargs: object) -> list[object]:
        return []

    def project_container_details(self, project_name: str) -> list[object]:
        return []

    def container_output(self, container: str, **kwargs: object) -> list[object]:
        from types import SimpleNamespace

        self.output_asked.append(container)
        return [SimpleNamespace(at="2026-12-17T14:00:05.000Z", text="ready")]

    def watch_events_command(self) -> list[str]:
        return []


def _sources(tmp_path: Path):
    from phlo.monitor.feed import MonitorSources
    from phlo.monitor.runs import RunsSource

    return MonitorSources(project="x", services=None, runs=RunsSource(tmp_path), api=None)


def test_services_without_a_runtime_are_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_runtime(**kwargs: object) -> object:
        raise RuntimeError("docker is not installed")

    monkeypatch.setattr(
        "phlo.infrastructure.container_backend.select_project_container_backend", no_runtime
    )
    sources = _sources(tmp_path)
    monitor_command._attach_services(sources, None)
    assert sources.services is None
    assert (
        sources.services_note
        == "No container runtime, so services are not shown: docker is not installed"
    )


def test_a_backend_without_container_state_is_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    monkeypatch.setattr(
        "phlo.infrastructure.container_backend.select_project_container_backend",
        lambda **kwargs: SimpleNamespace(name="remote"),
    )
    monkeypatch.setattr("phlo.infrastructure.utils.get_project_name", lambda: "fresh")
    sources = _sources(tmp_path)
    monitor_command._attach_services(sources, None)
    assert sources.services_note == "The remote backend cannot report container state."


def test_a_runtime_gives_services_restart_and_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime = _Runtime()
    monkeypatch.setattr(
        "phlo.infrastructure.container_backend.select_project_container_backend",
        lambda **kwargs: runtime,
    )
    monkeypatch.setattr("phlo.infrastructure.utils.get_project_name", lambda: "fresh")
    ran: list[list[str]] = []
    monkeypatch.setattr(
        monitor_command.subprocess,
        "run",
        lambda command, **kwargs: ran.append(command) or subprocess.CompletedProcess(command, 0),
    )
    sources = _sources(tmp_path)
    monitor_command._attach_services(sources, "docker")
    assert sources.project == "fresh"
    assert sources.services is not None
    assert sources.service_output is not None and sources.restart is not None
    assert sources.service_output("fresh-trino-1") == ["14:00:05  ready"]
    sources.restart("trino")
    assert ran[0][-5:] == ["restart", "--service", "trino", "--backend", "docker"]


def test_a_stack_without_phlo_api_is_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from phlo.monitor.lakehouse import ApiError

    def no_api(*args: object, **kwargs: object) -> object:
        raise ApiError("This stack has no phlo-api.")

    monkeypatch.setattr("phlo.monitor.lakehouse.resolve_target", no_api)
    sources = _sources(tmp_path)
    env = monitor_command._attach_api(sources, tmp_path, env="dev", api_url=None, backend_name=None)
    assert env == "dev"
    assert sources.api is None
    assert sources.api_note == "This stack has no phlo-api."


def test_an_api_url_is_read_directly(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from phlo.monitor.lakehouse import ApiTarget

    monkeypatch.setattr(
        "phlo.monitor.lakehouse.resolve_target",
        lambda *args, **kwargs: ApiTarget(url=kwargs["api_url"], env="prod"),
    )
    sources = _sources(tmp_path)
    env = monitor_command._attach_api(
        sources, tmp_path, env=None, api_url="http://127.0.0.1:4100", backend_name=None
    )
    assert env == "prod"
    assert sources.api is not None
    sources.api.close()


def test_the_feed_runs_with_what_was_attached(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fed = []
    monkeypatch.setattr("phlo.monitor.feed.main", fed.append)
    monkeypatch.setattr(monitor_command, "_attach_services", lambda sources, backend: None)
    monkeypatch.setattr(
        monitor_command, "_attach_api", lambda sources, root, **kwargs: kwargs["env"]
    )
    result = CliRunner().invoke(cli, ["monitor", "--feed", "--env", "prod"])
    assert result.exit_code == 0, result.output
    (sources,) = fed
    assert sources.env == "prod"
    assert sources.runs.root == project / ".phlo" / "runs" / "journal"
