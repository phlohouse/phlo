"""A terminal starts with the project's environment active, whatever the person's own files do."""

from __future__ import annotations

import os
import shutil
import sys
import time
import venv

import pytest

pytest.importorskip("termios", reason="a terminal needs macOS or Linux")

import pty
from typing import TYPE_CHECKING

from phlo.hostjobs import terminal_shell
from phlo.hostjobs.terminal_shell import environment_folder, how_to_start

if TYPE_CHECKING:
    from pathlib import Path

# Each puts a folder with another phlo first, as a package manager's setup does.
FILES = {
    "bash": {".bash_profile": ". ~/.bashrc\n", ".bashrc": 'export PATH="$HOME/own:$PATH"\nOWN=1\n'},
    "zsh": {
        ".zshenv": "setopt no_unset\n",
        ".zprofile": 'export PATH="$HOME/own:$PATH"\n',
        ".zshrc": 'HISTFILE=${ZDOTDIR:-$HOME}/.mine; export PATH="$HOME/own:$PATH"\n',
        ".zlogin": "OWN=1\n",
    },
    "fish": {".config/fish/config.fish": 'set -gx PATH "$HOME/own" $PATH\nset OWN 1\n'},
    "sh": {".profile": 'export PATH="$HOME/own:$PATH"\nOWN=1\n'},
}


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    (home / "own").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    for name in ("ZDOTDIR", "ENV", "XDG_CONFIG_HOME", "VIRTUAL_ENV"):
        monkeypatch.delenv(name, raising=False)
    _program(home / "own" / "phlo")
    return home


@pytest.fixture
def project(tmp_path: Path) -> Path:
    # A quote and a space have to survive every shell.
    root = tmp_path / "Ada's shop"
    venv.create(root / ".venv", symlinks=True)
    _program(root / ".venv" / "bin" / "phlo")
    return root


def _program(path: Path) -> None:
    path.write_text("#!/bin/sh\n")
    path.chmod(0o755)


def _use(shell: str, monkeypatch: pytest.MonkeyPatch, home: Path) -> str:
    program = shutil.which(shell)
    if program is None:
        # reason: a computer has the shells that its people use, and CI has bash and sh.
        pytest.skip(f"{shell} is not installed")
    monkeypatch.setenv("SHELL", program)
    for name, content in FILES[shell].items():
        (home / name).parent.mkdir(parents=True, exist_ok=True)
        (home / name).write_text(content)
    return program


def _says(project: Path, folder: Path, typed: str) -> str:
    """What a terminal says after someone types this and leaves."""
    start = how_to_start(project, folder, {**os.environ, "TERM": "xterm"})
    pid, screen = pty.fork()
    if pid == 0:
        os.chdir(project)
        os.execve(start.program, start.arguments, start.environment)
    os.write(screen, f"{typed}\nexit\n".encode())
    said, until = b"", time.monotonic() + 20
    while time.monotonic() < until:
        try:
            part = os.read(screen, 4096)
        except OSError:
            break
        if not part:
            break
        # fish asks what the terminal can do, and waits for the answer.
        if b"\x1b[c" in part or b"\x1b[0c" in part:
            os.write(screen, b"\x1b[?62;c")
        said += part
    os.waitpid(pid, 0)
    os.close(screen)
    return said.decode(errors="replace")


@pytest.mark.parametrize("shell", FILES)
def test_the_environment_is_active_after_their_own_files(
    shell: str, home: Path, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use(shell, monkeypatch, home)
    out = tmp_path / "out"
    _says(
        project,
        tmp_path / "start",
        f'command -v phlo > {out}; echo "$VIRTUAL_ENV" >> {out}; echo "own=$OWN" >> {out}',
    )
    found, active, own = out.read_text().splitlines()
    assert found == str(project / ".venv/bin/phlo")
    assert active == str(project / ".venv")
    assert own == "own=1"


@pytest.mark.parametrize("own_folder", [False, True])
def test_zsh_keeps_the_folder_of_its_person(
    own_folder: bool, home: Path, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use("zsh", monkeypatch, home)
    folder = home
    if own_folder:
        # As people do who keep their files elsewhere: .zshenv says where.
        folder = home / ".config" / "zsh"
        folder.mkdir(parents=True)
        (home / ".zshrc").rename(folder / ".zshrc")
        (home / ".zprofile").rename(folder / ".zprofile")
        (home / ".zlogin").rename(folder / ".zlogin")
        (home / ".zshenv").write_text("export ZDOTDIR=$HOME/.config/zsh\n")
    out = tmp_path / "out"
    _says(
        project,
        tmp_path / "start",
        f'echo "${{ZDOTDIR-none}} $HISTFILE $OWN" > {out}; typeset -m "PHLO_*ZDOTDIR" >> {out}',
    )
    assert out.read_text() == f"{folder if own_folder else 'none'} {folder}/.mine 1\n"


@pytest.mark.parametrize("shell", FILES)
def test_without_an_environment_it_is_their_plain_login_shell(
    shell: str, home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    program = _use(shell, monkeypatch, home)
    monkeypatch.setattr(terminal_shell.sys, "prefix", sys.base_prefix)
    start = how_to_start(tmp_path, tmp_path / "start", {"PATH": "/bin", "TERM_PROGRAM": "Other"})
    assert (start.program, start.arguments) == (program, [f"-{shell}"])
    assert start.environment == {"PATH": "/bin"}
    assert not (tmp_path / "start").exists()


def test_a_project_without_its_own_uses_the_one_phlo_runs_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    elsewhere = tmp_path / "elsewhere"
    venv.create(elsewhere, symlinks=True)
    monkeypatch.setattr(terminal_shell.sys, "prefix", str(elsewhere))
    assert environment_folder(tmp_path) == elsewhere
