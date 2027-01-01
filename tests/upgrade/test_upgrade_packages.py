"""New packages for a lakehouse without containers: a backup first, and back when it fails."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from phlo.upgrade import packages
from phlo.upgrade.engine import UpgradeError, subprocess_runner
from phlo.upgrade.follow import follow_releases
from phlo.upgrade.overview import overview
from phlo.upgrade.packages import plan_packages, planned_packages, upgrade_packages

OLD = '[[package]]\nname = "phlo"\nversion = "1.0"\nsource = {git = "https://x/phlo#aaaaaaaaaa"}\n'
NEW = OLD.replace("aaaaaaaaaa", "bbbbbbbbbb") + '[[package]]\nname = "more"\nversion = "2"\n'
RELEASED = '[[package]]\nname = "phlo"\nversion = "1.1"\n'
FROM_GIT = """[project]
name = "shop"
dependencies = [
    "phlo[puddle,dbos] @ git+https://github.com/phlohouse/phlo@aaaaaaa",
    "polars @ git+https://github.com/pola-rs/polars",
]

[tool.uv.sources]
phlo-postgres = { git = "https://github.com/phlohouse/phlo", subdirectory = "packages/phlo-postgres" }
mine = { git = "https://x/mine" }
"""
FROM_RELEASES = """[project]
name = "shop"
dependencies = [
    "phlo[puddle,dbos]",
    "polars @ git+https://github.com/pola-rs/polars",
]

[tool.uv.sources]
mine = { git = "https://x/mine" }
"""
BACKUP = "phlo backup create --reason upgrade --leave-stopped --json"


class Computer:
    """Runs nothing, and keeps what it was asked to run."""

    def __init__(self, root: Path) -> None:
        self.root, self.ran, self.newest = root, [], NEW
        self.fails: tuple[str, ...] = ()
        self.says = "No room.\n"
        self.stops = True
        self.states = {"postgres": "running", "observatory": "stopped"}

    def run(self, command: list[str], _root: Path) -> tuple[int, str, str]:
        words = " ".join(command[1:]).removeprefix("-m ")
        if words == BACKUP and self.stops:
            self.states = dict.fromkeys(self.states, "stopped")
        self.ran.append(words)
        if words == "lock --upgrade":
            (self.root / "uv.lock").write_text(self.newest)
        if words in self.fails:
            return 1, "", self.says
        data: Any = {"backup_id": "monday"}
        if "status" in words:
            data = [{"service": name, "state": state} for name, state in self.states.items()]
        return 0, json.dumps({"data": data}), ""


@pytest.fixture
def computer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Computer:
    (tmp_path / "uv.lock").write_text(OLD)
    (tmp_path / "pyproject.toml").write_text(FROM_GIT)
    monkeypatch.setattr("phlo.upgrade.overview.runs_without_containers", lambda _root: True)
    computer = Computer(tmp_path)
    monkeypatch.setattr(packages, "require_uv_project", lambda _root: "uv")
    monkeypatch.setattr(packages, "_finished", computer.run)
    return computer


def test_it_backs_up_and_starts_what_ran(computer: Computer) -> None:
    said: list[str] = []
    done = upgrade_packages(computer.root, said.append)
    assert (done.before, done.after) == ("1.0 (aaaaaaa)", "1.0 (bbbbbbb)")
    assert (done.changed, done.backup_id) == (2, "monday")
    assert computer.ran == [
        "lock --upgrade",
        "phlo services status --json",
        BACKUP,
        "sync",
        "phlo services start --service postgres",
    ]
    assert said[-1] == "Starting the services"


def test_a_stopped_lakehouse_stays_stopped(computer: Computer) -> None:
    computer.states = {}
    upgrade_packages(computer.root, lambda _line: None)
    assert computer.ran[-1] == "sync"


def test_nothing_newer_changes_nothing(computer: Computer) -> None:
    computer.newest = OLD + "\n"
    done = upgrade_packages(computer.root, lambda _line: None)
    assert (done.changed, done.backup_id) == (0, None)
    assert computer.ran == ["lock --upgrade"]
    assert (computer.root / "uv.lock").read_text() == OLD


@pytest.mark.parametrize("step", ["lock --upgrade", BACKUP])
def test_a_failure_before_anything_stops_leaves_the_project_alone(
    computer: Computer, step: str
) -> None:
    computer.fails, computer.stops = (step,), False
    with pytest.raises(UpgradeError, match="No room"):
        upgrade_packages(computer.root, lambda _line: None)
    assert (computer.root / "uv.lock").read_text() == OLD
    assert not [words for words in computer.ran if "stop " in words or "start" in words]


def test_a_backup_that_fails_its_check_does_not_leave_the_services_stopped(
    computer: Computer,
) -> None:
    computer.fails = (BACKUP,)
    with pytest.raises(UpgradeError, match="No room"):
        upgrade_packages(computer.root, lambda _line: None)
    assert (computer.root / "uv.lock").read_text() == OLD
    assert computer.ran[-1] == "phlo services start --service postgres"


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


def test_a_failure_gives_the_whole_message_of_phlo(computer: Computer) -> None:
    said = "Working\nError: The code is in an old folder\n\nSuggested actions:\n  1. A\n  2. B\n  3. C\n"
    computer.fails, computer.says = ("phlo services start --service postgres",), said
    with pytest.raises(UpgradeError, match="going back stopped too") as failure:
        upgrade_packages(computer.root, lambda _line: None)
    cause = str(failure.value.__context__)
    assert "failed: The code is in an old folder\nSuggested actions:\n  1. A" in cause


def test_it_says_what_to_do_when_going_back_fails_too(computer: Computer) -> None:
    computer.fails = ("sync", "sync --frozen")
    with pytest.raises(UpgradeError, match="going back stopped too") as failure:
        upgrade_packages(computer.root, lambda _line: None)
    assert "uv sync" in (failure.value.hint or "")


@pytest.fixture
def notes(computer: Computer, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    (computer.root / "pyproject.toml").write_text("")
    found = {"problem": None, "sections": [], "left_out": 0, "link": None}
    monkeypatch.setattr(packages, "whats_new", lambda _before, _after: found)
    return found


def test_a_plan_installs_nothing_and_says_what_is_new(
    computer: Computer, notes: dict[str, Any]
) -> None:
    plan = plan_packages(computer.root, lambda _line: None)
    assert plan is not None
    assert (plan["from"], plan["to"]) == ("1.0 (aaaaaaa)", "1.0 (bbbbbbb)")
    assert plan["packages"][0] == {"name": "more", "before": None, "after": "2"}
    assert plan["whats_new"] == notes
    assert computer.ran == ["lock --upgrade"]
    assert (computer.root / "uv.lock").read_text() == OLD
    seen = overview(computer.root)
    assert (seen["release"], seen["newer"]) == ("1.0 (aaaaaaa)", plan)
    assert seen["upgrades"] == []


def test_a_plan_with_nothing_newer_forgets_the_one_before(
    computer: Computer, notes: dict[str, Any]
) -> None:
    plan_packages(computer.root, lambda _line: None)
    computer.newest = OLD
    assert plan_packages(computer.root, lambda _line: None) is None
    assert planned_packages(computer.root) is None


def test_it_installs_what_was_shown_and_not_what_came_out_since(
    computer: Computer, notes: dict[str, Any]
) -> None:
    plan = plan_packages(computer.root, lambda _line: None)
    assert plan is not None
    computer.newest = NEW.replace("bbbbbbbbbb", "cccccccccc")
    done = upgrade_packages(computer.root, lambda _line: None, plan["token"])
    assert done.after == "1.0 (bbbbbbb)"
    assert (computer.root / "uv.lock").read_text() == NEW
    assert computer.ran.count("lock --upgrade") == 1
    # It is installed now, so it is not newer any more.
    assert planned_packages(computer.root) is None


def test_a_plan_from_before_a_change_is_refused(computer: Computer, notes: dict[str, Any]) -> None:
    plan = plan_packages(computer.root, lambda _line: None)
    assert plan is not None
    (computer.root / "pyproject.toml").write_text("[project]")
    with pytest.raises(UpgradeError, match="packages changed") as failure:
        upgrade_packages(computer.root, lambda _line: None, plan["token"])
    assert "phlo upgrade plan" in (failure.value.hint or "")
    assert (computer.root / "uv.lock").read_text() == OLD


def test_uv_asks_git_for_the_newest_commit(tmp_path: Path) -> None:
    """GitHub's API can name an older one for a while after a merge."""
    asked = [sys.executable, "-c", "import os; print(os.environ['UV_NO_GITHUB_FAST_PATH'])"]
    assert packages._finished(asked, tmp_path)[:2] == (0, "1\n")
    assert subprocess_runner(asked, cwd=tmp_path).stdout == "1\n"


def test_a_project_from_git_moves_to_the_releases(
    computer: Computer, notes: dict[str, Any]
) -> None:
    computer.newest, settings = RELEASED, computer.root / "pyproject.toml"
    settings.write_text(FROM_GIT)
    plan = plan_packages(computer.root, lambda _line: None, released=True)
    assert plan is not None
    assert settings.read_text() == FROM_GIT
    done = upgrade_packages(computer.root, lambda _line: None, plan["token"])
    assert (done.before, done.after) == ("1.0 (aaaaaaa)", "1.1")
    assert settings.read_text() == FROM_RELEASES


def test_a_failed_move_to_the_releases_puts_both_files_back(computer: Computer) -> None:
    computer.newest, computer.fails = RELEASED, ("sync",)
    with pytest.raises(UpgradeError):
        upgrade_packages(computer.root, lambda _line: None, released=True)
    assert (computer.root / "pyproject.toml").read_text() == FROM_GIT
    assert (computer.root / "uv.lock").read_text() == OLD


@pytest.mark.parametrize(
    ("newest", "says"),
    [(RELEASED.replace("1.1", "1.0"), "newest release is 1.0"), (NEW, "still takes phlo from Git")],
)
def test_it_does_not_move_to_a_release_that_is_not_newer(
    computer: Computer, newest: str, says: str
) -> None:
    computer.newest = newest
    with pytest.raises(UpgradeError, match=says):
        plan_packages(computer.root, lambda _line: None, released=True)
    assert (computer.root / "pyproject.toml").read_text() == FROM_GIT


def test_a_plan_without_released_does_not_move_to_the_releases(
    computer: Computer, notes: dict[str, Any]
) -> None:
    plan = plan_packages(computer.root, lambda _line: None)
    assert plan is not None
    with pytest.raises(UpgradeError, match="does not move the project"):
        upgrade_packages(computer.root, lambda _line: None, plan["token"], released=True)


def test_it_takes_out_a_source_with_a_table_of_its_own() -> None:
    kept = '[project]\nname = "shop"\n\n[tool.uv.sources.mine]\ngit = "https://x/mine"\n\n'
    phlo = '[tool.uv.sources.phlo-postgres]\ngit = "https://x/phlo"\nrev = "aaaaaaa"\n\n'
    last = "[tool.ruff]\nline-length = 100\n"
    assert follow_releases(kept + phlo + last) == kept + last
