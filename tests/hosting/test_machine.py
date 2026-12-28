"""The scripts that a hosted project's machine has before it has the project."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from phlo.hosting import machine


@pytest.fixture
def scripts(tmp_path: Path) -> Path:
    """The machine's files, in a folder of the test's."""
    for name, text in machine.boot_files(["HOST_TOKEN"]).files.items():
        moved = text.replace("/data", f"{tmp_path}/data").replace("/run/phlo", f"{tmp_path}/run")
        (tmp_path / Path(name).name).write_text(moved.replace("/phlo/", f"{tmp_path}/"))
    (tmp_path / "data").mkdir()
    return tmp_path


@pytest.mark.parametrize(
    "text", ["echo 'it'\"'\"'s $((1+1)) \"fine\"'", "printf 'a  b\\n'; exit 7"]
)
def test_a_command_arrives_as_it_was_written(scripts: Path, text: str) -> None:
    argv = machine.as_command(text).replace("/phlo/", f"{scripts}/").split()
    there = subprocess.run(argv, capture_output=True, text=True, check=False)
    here = subprocess.run(["sh", "-c", text], capture_output=True, text=True, check=False)
    assert (there.stdout, there.returncode) == (here.stdout, here.returncode)


def test_a_command_does_not_see_the_hosts_token_and_counts_while_it_runs(scripts: Path) -> None:
    argv = machine.as_command('echo "[$HOST_TOKEN]"; ls "$HOME/../../run/sessions"; echo $$')
    done = subprocess.run(
        argv.replace("/phlo/", f"{scripts}/").split(),
        env={"HOST_TOKEN": "secret", "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=True,
    )
    token, session, process = done.stdout.split()
    assert token == "[]" and session == process


def test_the_machine_waits_for_the_first_version_and_then_runs_it(scripts: Path) -> None:
    project = scripts / "data" / "project"
    python = project / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text("#!/bin/sh\necho started $*\n")
    python.chmod(0o755)
    (project / machine.MARK).parent.mkdir(parents=True)
    (project / machine.MARK).touch()
    done = subprocess.run(
        ["sh", str(scripts / "start.sh")], capture_output=True, text=True, check=True
    )
    assert done.stdout.split() == ["started", "-m", "phlo.hosting.keeper"]


def test_a_name_that_is_no_variable_is_refused() -> None:
    with pytest.raises(ValueError, match="X; rm"):
        machine.boot_files(["X; rm -rf /"])
