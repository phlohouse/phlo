"""Whether there is a newer phlo, found on a copy of the project."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from phlo.upgrade import check
from phlo.upgrade.engine import CommandResult, UpgradeError

PACKAGE = '[[package]]\nname = "{}"\nversion = "{}"\nsource = {{ {} }}\n'
GIT = 'git = "https://x/phlo#{}"'
PYPI = 'registry = "https://pypi.org/simple"'


def _lock(*packages: tuple[str, str, str]) -> str:
    return "".join(PACKAGE.format(*package) for package in packages)


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "shop"\n', encoding="utf-8")
    monkeypatch.setattr(check.shutil, "which", lambda _name: "uv")
    return tmp_path


def _answer(
    root: Path, monkeypatch: pytest.MonkeyPatch, before: str, after: str, *, containers: bool
) -> dict:
    (root / "uv.lock").write_text(before, encoding="utf-8")

    def lock(_command: list[str], *, cwd: Path, **_options: object) -> CommandResult:
        assert cwd != root
        (cwd / "uv.lock").write_text(after, encoding="utf-8")
        return CommandResult(0, "", "")

    monkeypatch.setattr(check, "subprocess_runner", lock)
    monkeypatch.setattr(check, "runs_without_containers", lambda _root: not containers)
    found = check.look_for_newer(root)
    assert (root / "uv.lock").read_text("utf-8") == before
    return found


def test_a_newer_release(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    before = _lock(("phlo", "0.20.0", PYPI), ("phlo-api", "0.20.0", PYPI), ("other", "1", PYPI))
    after = _lock(("phlo", "0.21.0", PYPI), ("phlo-api", "0.20.0", PYPI), ("other", "2", PYPI))
    found = _answer(root, monkeypatch, before, after, containers=True)
    assert found == {"now": "0.20.0", "newest": "0.21.0", "newer": True, "packages": ["phlo"]}


@pytest.mark.parametrize("containers", [False, True])
def test_a_newer_commit_counts_only_where_an_upgrade_takes_it(
    root: Path, monkeypatch: pytest.MonkeyPatch, containers: bool
) -> None:
    before = _lock(("phlo", "0.20.0", GIT.format("a" * 40)))
    after = _lock(("phlo", "0.20.0", GIT.format("b" * 40)))
    found = _answer(root, monkeypatch, before, after, containers=containers)
    assert found["newer"] is not containers
    assert found["newest"] == ("0.20.0" if containers else "0.20.0 (bbbbbbb)")


def test_a_package_of_the_project_is_no_release(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = _lock(("phlo", "0.20.0", 'editable = "../phlo"'))
    with pytest.raises(UpgradeError, match="does not install phlo"):
        _answer(root, monkeypatch, lock, lock, containers=False)


def test_it_says_that_nobody_answered(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (root / "uv.lock").write_text(_lock(("phlo", "0.20.0", PYPI)), encoding="utf-8")

    def slow(*_args: object, **_options: object) -> CommandResult:
        raise subprocess.TimeoutExpired("uv", 300)

    monkeypatch.setattr(check, "subprocess_runner", slow)
    with pytest.raises(UpgradeError, match="nobody answered"):
        check.look_for_newer(root)
