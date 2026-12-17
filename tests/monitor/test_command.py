"""`phlo monitor`: where it refuses to start, and how it starts the screen."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import click
import pytest
from click.testing import CliRunner

from phlo.cli.commands import monitor as monitor_command
from phlo.cli.main import cli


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
    import phlo_monitor

    def missing() -> Path:
        raise phlo_monitor.ScreenMissing("Install Go and run it again.")

    monkeypatch.setattr(phlo_monitor, "binary_path", missing)
    with pytest.raises(click.ClickException) as raised:
        monitor_command._screen_binary()
    assert "phlo monitor cannot start" in raised.value.message
    assert "Install Go and run it again." in raised.value.message
