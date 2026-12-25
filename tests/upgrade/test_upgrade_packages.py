"""New packages for a lakehouse without containers: a backup first, and back when it fails."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from phlo.upgrade import packages
from phlo.upgrade.engine import UpgradeError
from phlo.upgrade.packages import upgrade_packages

OLD = '[[package]]\nname = "phlo"\nversion = "1.0"\nsource = {git = "https://x/phlo#aaaaaaaaaa"}\n'
NEW = OLD.replace("aaaaaaaaaa", "bbbbbbbbbb") + '[[package]]\nname = "more"\nversion = "2"\n'


class Computer:
    """Runs nothing, and keeps what it was asked to run."""

    def __init__(self, root: Path) -> None:
        self.root, self.ran, self.newest = root, [], NEW
        self.fails: tuple[str, ...] = ()
        self.states = {"postgres": "running", "observatory": "stopped"}

    def run(self, command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        words = " ".join(command[1:]).removeprefix("-m ")
        self.ran.append(words)
        if words == "lock --upgrade":
            (self.root / "uv.lock").write_text(self.newest)
        if words in self.fails:
            return subprocess.CompletedProcess(command, 1, "", "No room.\n")
        data: Any = {"backup_id": "monday"}
        if "status" in words:
            data = [{"service": name, "state": state} for name, state in self.states.items()]
        return subprocess.CompletedProcess(command, 0, json.dumps({"data": data}), "")


@pytest.fixture
def computer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Computer:
    (tmp_path / "uv.lock").write_text(OLD)
    computer = Computer(tmp_path)
    monkeypatch.setattr(packages, "require_uv_project", lambda _root: "uv")
    monkeypatch.setattr(packages.subprocess, "run", computer.run)
    return computer


def test_it_backs_up_and_starts_what_ran(computer: Computer) -> None:
    said: list[str] = []
    done = upgrade_packages(computer.root, said.append)
    assert (done.before, done.after) == ("1.0 (aaaaaaa)", "1.0 (bbbbbbb)")
    assert (done.changed, done.backup_id) == (2, "monday")
    assert computer.ran == [
        "lock --upgrade",
        "phlo services status --json",
        "phlo backup create --reason upgrade --json",
        "phlo services stop",
        "sync",
        "phlo services start --service postgres",
    ]
    assert said[-1] == "Starting the services"


def test_a_stopped_lakehouse_stays_stopped(computer: Computer) -> None:
    computer.states = {}
    upgrade_packages(computer.root, lambda _line: None)
    assert computer.ran[-1] == "sync"
    assert "phlo services stop" not in computer.ran


def test_nothing_newer_changes_nothing(computer: Computer) -> None:
    computer.newest = OLD + "\n"
    done = upgrade_packages(computer.root, lambda _line: None)
    assert (done.changed, done.backup_id) == (0, None)
    assert computer.ran == ["lock --upgrade"]
    assert (computer.root / "uv.lock").read_text() == OLD


@pytest.mark.parametrize("step", ["lock --upgrade", "phlo backup create --reason upgrade --json"])
def test_a_failure_before_anything_stops_leaves_the_project_alone(
    computer: Computer, step: str
) -> None:
    computer.fails = (step,)
    with pytest.raises(UpgradeError, match="No room"):
        upgrade_packages(computer.root, lambda _line: None)
    assert (computer.root / "uv.lock").read_text() == OLD
    assert "phlo services stop" not in computer.ran


def test_a_failure_puts_the_packages_of_before_back(computer: Computer) -> None:
    computer.fails = ("sync",)
    with pytest.raises(UpgradeError, match="packages of before are back") as failure:
        upgrade_packages(computer.root, lambda _line: None)
    assert "phlo restore monday" in (failure.value.hint or "")
    assert (computer.root / "uv.lock").read_text() == OLD
    assert computer.ran[-3:] == [
        "sync --frozen",
        "phlo services stop",
        "phlo services start --service postgres",
    ]


def test_it_says_what_to_do_when_going_back_fails_too(computer: Computer) -> None:
    computer.fails = ("sync", "sync --frozen")
    with pytest.raises(UpgradeError, match="going back stopped too") as failure:
        upgrade_packages(computer.root, lambda _line: None)
    assert "uv sync" in (failure.value.hint or "")
