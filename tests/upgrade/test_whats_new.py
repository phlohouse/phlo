"""The release notes between two versions of phlo, read from a real repository."""

from __future__ import annotations

import os
import subprocess
from typing import TYPE_CHECKING

import pytest

from phlo.upgrade import whats_new as module
from phlo.upgrade.whats_new import whats_new

if TYPE_CHECKING:
    from pathlib import Path

OLD_RELEASE = """## [Unreleased]

## [phlo 1.0] - 2026-01-01

### Added
- phlo: a title of a pull request ([#1](https://x/1))

### Release notes

#### Added
- phlo: the first thing
"""


@pytest.fixture
def repository(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Three commits: release 1.0, a change after it, and release 1.1 with that change."""
    folder = tmp_path / "phlo"
    (folder / "changes").mkdir(parents=True)
    monkeypatch.setattr(module, "_PUBLISHED_FROM", folder.as_uri())
    _git(folder, "init", "--quiet")
    _git(folder, "config", "uploadpack.allowFilter", "true")
    _git(folder, "config", "uploadpack.allowAnySHA1InWant", "true")
    (folder / "CHANGELOG.md").write_text(OLD_RELEASE)
    (folder / "changes" / "README.md").write_text("### Added\n- phlo: an example\n")
    _commit(folder, "v1.0")
    (folder / "changes" / "README.md").write_text("### Added\n- phlo: another example\n")
    (folder / "changes" / "new.md").write_text(
        "### Added\n\n- phlo, phlo-api: read `phlo why`\n  from a [page](https://x) (ADR 0148)\n"
        "- phlo-trino: something about Trino\n- ci: a faster lane\n\n"
        "### Fixed\n- A sentence without a name\n"
    )
    _commit(folder, "middle")
    notes = (folder / "changes" / "new.md").read_text().replace("### ", "#### ")
    released = f"## [phlo 1.1]\n\n### Added\n- phlo: a title\n\n### Release notes\n\n{notes}\n## [phlo 1.0]"
    (folder / "CHANGELOG.md").write_text(OLD_RELEASE.replace("## [phlo 1.0]", released))
    (folder / "changes" / "new.md").unlink()
    _commit(folder, "v1.1")
    return folder


def _git(folder: Path, *arguments: str) -> str:
    who = {
        f"GIT_{role}_{what}": "a@b"
        for role in ("AUTHOR", "COMMITTER")
        for what in ("NAME", "EMAIL")
    }
    done = subprocess.run(
        ["git", *arguments],
        cwd=folder,
        env={**os.environ, **who},
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


def _commit(folder: Path, tag: str) -> None:
    _git(folder, "add", "--all")
    _git(folder, "commit", "--quiet", "--no-gpg-sign", "--message", tag)
    _git(folder, "tag", "--no-sign", tag)


def _lock(source: str, version: str = "1.0") -> bytes:
    return "".join(
        f'[[package]]\nname = "{name}"\nversion = "{version}"\nsource = {source}\n'
        for name in ("phlo", "phlo-api")
    ).encode()


def _published(version: str) -> bytes:
    return _lock('{ registry = "https://pypi.org/simple" }', version)


def _from_git(folder: Path, tag: str) -> bytes:
    commit = _git(folder, "rev-parse", tag)
    return _lock(f'{{ git = "{folder.as_uri()}?rev=main&subdirectory=x#{commit}" }}')


def test_it_lists_what_a_release_brings_to_this_project(repository: Path) -> None:
    found = whats_new(_published("1.0"), _published("1.1"))
    assert found is not None
    assert found["problem"] is None
    assert found["sections"] == [
        {
            "name": "Added",
            "count": 1,
            "notes": [{"about": ["phlo-api"], "text": "Read `phlo why` from a page"}],
        },
        {
            "name": "Fixed",
            "count": 1,
            "notes": [{"about": [], "text": "A sentence without a name"}],
        },
    ]
    assert found["left_out"] == 2
    assert found["from_at"] and found["to_at"]


def test_commits_before_and_after_a_release_compare_too(repository: Path) -> None:
    same = whats_new(_from_git(repository, "v1.0"), _from_git(repository, "middle"))
    assert same is not None
    assert [section["name"] for section in same["sections"]] == ["Added", "Fixed"]
    # The release only moved the notes to another file.
    moved = whats_new(_from_git(repository, "middle"), _from_git(repository, "v1.1"))
    assert moved is not None
    assert (moved["sections"], moved["left_out"]) == ([], 0)


def test_notes_about_how_phlo_is_made_are_left_out() -> None:
    made = [
        "Added `scripts/check_slow_tests.py` to flag slow tests",
        "Added `make test-leaks`",
        "Added a Hypothesis machine for launches",
        "tests: something faster",
    ]
    kept = ["`phlo metrics` counts the runs that test a model", "phlo-observatory: a new page"]
    found = module._arranged([("Added", note) for note in made + kept], {"phlo-observatory"})
    assert found["left_out"] == len(made)
    assert found["sections"][0]["notes"] == [
        {"about": [], "text": kept[0]},
        {"about": ["Observatory"], "text": "A new page"},
    ]


def test_a_long_section_is_cut_and_counted(
    repository: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(module, "_SHOWN", 0)
    found = whats_new(_published("1.0"), _published("1.1"))
    assert found is not None
    assert (found["sections"][0]["count"], found["sections"][0]["notes"]) == (1, [])


def test_there_is_nothing_to_say_when_phlo_stays() -> None:
    assert whats_new(_published("1.0"), _published("1.0")) is None
    assert whats_new(_lock('{ editable = "../phlo" }'), _published("1.0")) is None


def test_notes_that_cannot_be_read_are_a_problem_and_not_an_error(
    repository: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    found = whats_new(_published("1.0"), _published("9.9"))
    assert found is not None
    assert "could not be read" in found["problem"]
    monkeypatch.setattr(module.shutil, "which", lambda _name: None)
    found = whats_new(_published("1.0"), _published("1.1"))
    assert found is not None
    assert "Git is not installed" in found["problem"]


def test_it_links_to_every_change_on_github() -> None:
    link = module._link(
        module._Source("https://github.com/phlohouse/phlo", "refs/tags/v1.0"),
        module._Source("https://github.com/phlohouse/phlo", "abc"),
    )
    assert link == "https://github.com/phlohouse/phlo/compare/v1.0...abc"
    private = module._Source("https://git.example.com/phlo", "abc")
    assert module._link(private, private) is None
