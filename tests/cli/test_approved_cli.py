"""``phlo approved`` does what someone approved on a page, and leaves no broken project."""

from __future__ import annotations

import json
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest
from click.testing import CliRunner, Result

from phlo.cli.commands import approved
from phlo.project_files import NEW, digest

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

BEFORE = "import phlo\n"
AFTER = "import phlo\n\nx = 1\n"


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "phlo.yaml").write_text("name: shop\n")
    (tmp_path / "domains").mkdir()
    (tmp_path / "domains/shop.py").write_text(BEFORE)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(approved, "_reload", lambda warnings: None)
    monkeypatch.setattr(approved, "_why_not_loaded", lambda: None)
    return tmp_path


def _write(text: str, *arguments: str) -> Result:
    return CliRunner().invoke(approved.approved_group, ["write", *arguments, "--json"], input=text)


def _loads_when(root: Path, fits: Callable[[str], bool]) -> Callable[[], str | None]:
    return lambda: None if fits((root / "domains/shop.py").read_text()) else "SyntaxError: no"


def test_a_file_is_written_undone_made_and_deleted(root: Path) -> None:
    file = root / "domains/shop.py"
    done = _write(AFTER, "domains/shop.py", "--was", digest(BEFORE))
    assert done.exit_code == 0, done.output
    assert json.loads(done.stdout)["data"]["path"] == "domains/shop.py"
    assert file.read_text() == AFTER
    assert _write(BEFORE, "domains/shop.py", "--was", digest(AFTER)).exit_code == 0
    assert file.read_text() == BEFORE

    assert _write("a = 1\n", "domains/more.py", "--was", NEW).exit_code == 0
    gone = _write("", "domains/more.py", "--was", digest("a = 1\n"), "--delete")
    assert gone.exit_code == 0, gone.output
    assert not (root / "domains/more.py").exists()


def test_a_file_that_changed_since_stays_as_it_is(root: Path) -> None:
    for was in (digest("something else"), NEW):
        refused = _write(AFTER, "domains/shop.py", "--was", was)
        assert refused.exit_code != 0
        assert "changed since this was written" in refused.output
    assert (root / "domains/shop.py").read_text() == BEFORE


def test_only_code_is_written(root: Path) -> None:
    for path in ("source/a.csv", ".phlo/secrets/.env", "../shop.py"):
        assert _write("x", path, "--was", NEW).exit_code != 0
        assert not (root / path).exists()


def test_a_change_that_breaks_the_project_is_taken_back(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(approved, "_why_not_loaded", _loads_when(root, lambda text: text == BEFORE))
    refused = _write(AFTER, "domains/shop.py", "--was", digest(BEFORE))
    assert "does not load with this change: SyntaxError: no" in refused.output
    assert (root / "domains/shop.py").read_text() == BEFORE


def test_a_project_that_was_broken_already_can_be_repaired_in_steps(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(approved, "_why_not_loaded", _loads_when(root, lambda _: False))
    done = _write(AFTER, "domains/shop.py", "--was", digest(BEFORE))
    assert done.exit_code == 0, done.output
    assert json.loads(done.stdout)["warnings"] == ["The project does not load yet: SyntaxError: no"]
    assert (root / "domains/shop.py").read_text() == AFTER


def test_a_change_is_committed_where_the_project_commits_them(root: Path) -> None:
    (root / "phlo.yaml").write_text("name: shop\nchanges:\n  commit: true\n")
    git = ["git", "-c", "user.name=ada", "-c", "user.email=ada@example.com"]
    for words in (["init", "-q"], ["add", "."], ["commit", "-qm", "Start"]):
        subprocess.run([*git, *words], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "ada"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.email", "ada@example.com"], cwd=root, check=True)
    done = _write(AFTER, "domains/shop.py", "--was", digest(BEFORE))
    assert json.loads(done.stdout)["data"]["commit"], done.output
    log = subprocess.run(
        ["git", "log", "-1", "--format=%s"], cwd=root, capture_output=True, text=True, check=True
    )
    assert log.stdout.strip() == "Change domains/shop.py"


def test_why_a_project_does_not_load_is_said_in_a_line(root: Path) -> None:
    said = (
        "Error: PhloDiscoveryError (PHLO-001): Pipeline discovery failed\n\n"
        f'  File "/somewhere/phlo/x.py", line 212, in f\n'
        f'  File "{root}/domains/shop.py", line 10, in <module>\n\n'
        "Caused by: ModuleNotFoundError: No module named 'nothing'\n"
    )
    assert approved._in_short(said) == (
        "ModuleNotFoundError: No module named 'nothing' (domains/shop.py, line 10)"
    )
    assert approved._in_short("Error: It is odd.\n\nSuggested actions:\n 1. Look") == "It is odd."


def _run(command: str, root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "phlo", "approved", "run"],
        input=command,
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def test_a_command_runs_in_the_project_with_its_own_environment(root: Path) -> None:
    done = _run('pwd; echo "two" | tr t T >&2; exit 3', root)
    assert done.returncode == 3
    assert done.stdout.split() == [str(root), "Two"]


def test_a_command_leaves_nothing_running(root: Path) -> None:
    done = _run("sleep 300 >/dev/null 2>&1 & echo $!", root)
    left = subprocess.run(["ps", "-o", "stat=", "-p", done.stdout.strip()], capture_output=True)
    assert left.stdout.strip() in {b"", b"Z", b"Z+"}


def test_a_command_ends_after_a_while(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(approved, "LONGEST_SECONDS", 0.2)
    done = CliRunner().invoke(approved.approved_group, ["run"], input="sleep 30")
    assert done.exit_code == 1
    assert "Stopped after" in done.output
