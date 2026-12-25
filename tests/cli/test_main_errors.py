"""A phlo error raised inside a command is shown as its message, not a traceback."""

from __future__ import annotations

import shlex
import subprocess
import sys

import click
import httpx
import pytest
from click.testing import CliRunner

from phlo.cli import main as cli_main
from phlo.config.project_file import ProjectFileError
from phlo.exceptions import PhloConfigError
from phlo.infrastructure.container_backend import ContainerRuntimeUnavailable


def test_a_phlo_error_is_shown_without_a_traceback(monkeypatch, capsys):
    def refuse():
        raise PhloConfigError(
            message="WAP materialization requires a catalog with refs",
            suggestions=["Set wap.enabled: false in phlo.yaml"],
        )

    monkeypatch.setattr(cli_main, "cli", refuse)

    with pytest.raises(SystemExit) as exited:
        cli_main.main()

    assert exited.value.code == 1
    err = capsys.readouterr().err
    assert err.startswith("Error: PhloConfigError")
    assert "Set wap.enabled: false" in err
    assert "Traceback" not in err


def test_settings_that_cannot_be_read_are_shown_without_a_traceback(monkeypatch, capsys):
    def refuse():
        raise ProjectFileError("name is set in both phlo.yaml and more.yaml; keep one of them")

    monkeypatch.setattr(cli_main, "cli", refuse)

    with pytest.raises(SystemExit) as exited:
        cli_main.main()

    assert exited.value.code == 1
    assert capsys.readouterr().err.startswith("Error: name is set in both phlo.yaml and more.yaml")


def test_a_reader_that_stops_early_gets_no_traceback():
    done = subprocess.run(
        f"{shlex.quote(sys.executable)} -m phlo commands --json | head -c 10",
        shell=True,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.stdout == '{\n  "data"' and "Traceback" not in done.stderr


@pytest.mark.parametrize("below", [("test",), ("backup", "list"), ("plugin", "list")])
def test_a_command_inside_a_project_names_the_projects_folder(tmp_path, monkeypatch, below):
    (tmp_path / "phlo.yaml").write_text("name: shop\n")
    (tmp_path / "workflows").mkdir()
    monkeypatch.chdir(tmp_path / "workflows")
    result = CliRunner().invoke(cli_main.cli, below)
    assert result.exit_code == 1
    assert f"cd {tmp_path}" in result.output

    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path / "workflows"))
    assert "is inside the project" in CliRunner().invoke(cli_main.cli, below).output
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    assert "is inside the project" not in CliRunner().invoke(cli_main.cli, below).output


def test_help_works_anywhere(tmp_path, monkeypatch):
    (tmp_path / "phlo.yaml").write_text("name: shop\n")
    (tmp_path / "workflows").mkdir()
    monkeypatch.chdir(tmp_path / "workflows")
    assert CliRunner().invoke(cli_main.cli, ["backup", "list", "--help"]).exit_code == 0


@pytest.mark.parametrize("words", [["status"], ["status", "--json"]])
@pytest.mark.parametrize(
    ("raised", "containers", "said"),
    [
        (
            httpx.ConnectError("no", request=httpx.Request("GET", "http://x:1/y")),
            True,
            "http://x:1/y",
        ),
        (ConnectionRefusedError(111, "refused"), True, "does not answer"),
        (ContainerRuntimeUnavailable("Docker isn't reachable"), True, "Docker isn't reachable"),
        (ContainerRuntimeUnavailable("Docker isn't reachable"), False, "without containers"),
    ],
)
def test_nothing_that_answers_is_no_traceback(
    tmp_path, monkeypatch, words, raised, containers, said
):
    backend = "docker" if containers else "none"
    (tmp_path / "phlo.yaml").write_text(f"infrastructure: {{container_backend: {backend}}}\n")
    monkeypatch.chdir(tmp_path)

    def fail(output_json=False):
        raise raised

    command = click.Command("status", callback=fail)
    monkeypatch.setitem(cli_main.cli.commands, "status", command)
    result = CliRunner().invoke(cli_main.cli, words)
    assert result.exit_code == 1 and said in result.output
