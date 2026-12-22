"""``phlo test --coverage`` measures the project's workflows in a fresh project."""

from __future__ import annotations

import subprocess

import pytest
from click.testing import CliRunner

from phlo.cli import main as cli_main


@pytest.mark.parametrize("coverage", [True, False])
def test_coverage_brings_its_plugin_and_measures_workflows(tmp_path, monkeypatch, coverage) -> None:
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'shop'\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli_main.shutil, "which", lambda _name: "/usr/bin/uv")
    commands: list[list[str]] = []

    def run(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(cli_main.subprocess, "run", run)

    result = CliRunner().invoke(cli_main.test, ["--coverage"] if coverage else [])

    assert result.exit_code == 0, result.output
    (command,) = commands
    if coverage:
        assert command[:5] == ["uv", "run", "--with", "pytest-cov", "pytest"]
        assert "--cov=workflows" in command
    else:
        assert command == ["uv", "run", "pytest"]
