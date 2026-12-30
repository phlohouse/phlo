"""What changed in phlo between two locked releases, in the words of its release notes.

Every change to phlo comes with a note under ``changes/``. A release folds those into
``CHANGELOG.md``. So the notes of the newer phlo that the installed one does not have
are what is new, for published releases and for commits alike. Git fetches only the
notes of the two, which is quick and needs no copy of the repository.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.logging import get_logger

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

logger = get_logger(__name__)

_PUBLISHED_FROM = "https://github.com/phlohouse/phlo"
_NOTES, _CHANGELOG = "changes", "CHANGELOG.md"
_WRITTEN = "Release notes"
_SECTIONS = ("Added", "Changed", "Deprecated", "Removed", "Fixed", "Security")
# About how phlo itself is made, which changes nothing for a project.
_INSIDE = frozenset(
    {"ci", "development", "docs", "phlo-testing", "renovate", "repo", "testing", "tests"}
)
# The same in a note that does not name what it is about.
_ABOUT_MAKING = re.compile(
    r"`(?:scripts|tests|\.github|docs/contributing)/|`make |`test_\w+\.py|phlo_testing"
    r"|reset_for_tests|\b(?:pytest|Hypothesis|mutmut|mutation testing|test (?:time|suites?))\b"
)
_OBSERVATORY = frozenset({"observatory", "phlo-observatory"})
_SECONDS = 60
# Enough of a section to read. A page asks for the plan again and again.
_SHOWN = 40
_HEADING = re.compile(r"^(#{2,4}) (.+?)\s*$")
_ABOUT = re.compile(r"^((?:[a-z][a-z0-9-]*|Observatory)(?:, (?:[a-z][a-z0-9-]*|Observatory))*): +")
# Numbers of pull requests and decisions, which say nothing to a reader.
_NUMBERS = re.compile(r"\s*\((?:\[#\d+\]\([^)]*\)|#\d+|(?:ADR|issue) #?\d+)\)")
_MARKDOWN_LINK = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_ON_GITHUB = re.compile(r"^https://github\.com/([\w.-]+/[\w.-]+?)(?:\.git)?/?$")


class NotesUnreadable(Exception):
    """The release notes of one of the two could not be read."""


@dataclass(frozen=True, slots=True)
class _Source:
    """Where one phlo comes from: a repository, and a commit or tag in it."""

    url: str
    ref: str

    @property
    def shown(self) -> str:
        return self.ref.removeprefix("refs/tags/")


def whats_new(before: bytes, after: bytes) -> dict[str, Any] | None:
    """The notes between the phlo of two ``uv.lock`` files, or None if phlo itself stays.

    Notes that cannot be read never stop an upgrade: ``problem`` says so instead.
    """
    old, _ = _phlo_in(before)
    new, installed = _phlo_in(after)
    if old is None or new is None or old == new:
        return None
    found: dict[str, Any] = {
        "problem": None,
        "from_at": None,
        "to_at": None,
        "link": _link(old, new),
        "sections": [],
        "left_out": 0,
    }
    try:
        with tempfile.TemporaryDirectory(prefix="phlo-notes-") as folder:
            repository = _Repository(Path(folder))
            old_commit, found["from_at"] = repository.fetch(old)
            new_commit, found["to_at"] = repository.fetch(new)
            had, has = repository.changed_notes(old_commit, new_commit)
    except NotesUnreadable as exc:
        return {**found, "problem": str(exc)}
    known = {entry for _, entry in _entries(had)}
    fresh = dict.fromkeys(item for item in _entries(has) if item[1] not in known)
    return {**found, **_arranged(fresh, installed)}


def _phlo_in(lock: bytes) -> tuple[_Source | None, set[str]]:
    """Where a lock file gets phlo from, and the names of all its packages."""
    packages = tomllib.loads(lock.decode()).get("package", [])
    names = {str(package["name"]) for package in packages}
    phlo = next((package for package in packages if package["name"] == "phlo"), {})
    source = phlo.get("source", {})
    if git := source.get("git"):
        address, _, commit = str(git).rpartition("#")
        return _Source(address.partition("?")[0], commit), names
    if "registry" in source:
        return _Source(_PUBLISHED_FROM, f"refs/tags/v{phlo['version']}"), names
    return None, names


def _link(old: _Source, new: _Source) -> str | None:
    """A page with every change between the two, where the repository has one."""
    found = _ON_GITHUB.match(new.url)
    if not found or old.url != new.url:
        return None
    return f"https://github.com/{found[1]}/compare/{old.shown}...{new.shown}"


class _Repository:
    """An empty repository that fetches no more than the notes of a few commits."""

    def __init__(self, folder: Path) -> None:
        self._git_path = shutil.which("git")
        if self._git_path is None:
            raise NotesUnreadable("Git is not installed here, and phlo reads its notes with it.")
        self._folder = folder
        self._git("init", "--quiet", "--bare", ".")

    def fetch(self, source: _Source) -> tuple[str, str]:
        """The commit and its time, without its files."""
        self._git(
            *("fetch", "--quiet", "--depth", "1", "--filter=blob:none", "--no-tags"),
            *("--", source.url, source.ref),
        )
        said = self._git("log", "-1", "--format=%H %cI", "FETCH_HEAD").decode()
        commit, _, moment = said.strip().partition(" ")
        return commit, moment

    def changed_notes(self, old: str, new: str) -> tuple[dict[str, str], dict[str, str]]:
        """The files with notes that differ, as each of the two has them."""
        between = ("diff", "--no-renames", "--no-ext-diff", old, new)
        where = ("--", _NOTES, _CHANGELOG)
        # Asking for the text first fetches every file at once, and not one by one.
        self._git(*between, "--patch", *where)
        had: dict[str, str] = {}
        has: dict[str, str] = {}
        wanted: list[tuple[dict[str, str], str, str]] = []
        for line in self._git(*between, "--raw", "--no-abbrev", *where).decode().splitlines():
            about, _, path = line.partition("\t")
            _, _, old_file, new_file, _ = about.split()
            for files, file in ((had, old_file), (has, new_file)):
                if file.strip("0") and path != f"{_NOTES}/README.md":
                    wanted.append((files, path, file))
        texts = self._texts([file for _, _, file in wanted])
        for (files, path, _), text in zip(wanted, texts, strict=True):
            files[path] = text
        return had, has

    def _texts(self, files: list[str]) -> Iterator[str]:
        answer = self._git("cat-file", "--batch", said="".join(f"{file}\n" for file in files))
        at = 0
        for _ in files:
            # Each starts with a line that ends in its size, and ends with a line break.
            start = answer.index(b"\n", at) + 1
            end = start + int(answer[at:start].split()[-1])
            yield answer[start:end].decode("utf-8", "replace")
            at = end + 1

    def _git(self, *arguments: str, said: str = "") -> bytes:
        assert self._git_path is not None
        env = {
            **os.environ,
            "GIT_TERMINAL_PROMPT": "0",
            # A repository on this computer too, which Git does not read bit by bit otherwise.
            "GIT_ALLOW_PROTOCOL": "file:git:http:https:ssh",
            "GIT_SSH_COMMAND": os.environ.get("GIT_SSH_COMMAND", "ssh -oBatchMode=yes"),
        }
        try:
            done = subprocess.run(
                [self._git_path, *arguments],
                cwd=self._folder,
                env=env,
                input=said.encode(),
                capture_output=True,
                check=False,
                timeout=_SECONDS,
            )
        except subprocess.TimeoutExpired as exc:
            raise NotesUnreadable("Reading the release notes took too long.") from exc
        if done.returncode != 0:
            logger.warning("release_notes_unreadable", step=arguments[0], code=done.returncode)
            raise NotesUnreadable("The release notes of these two versions could not be read.")
        return done.stdout


def _entries(files: dict[str, str]) -> Iterator[tuple[str, str]]:
    """Each note in some files, with its section."""
    for path, text in files.items():
        if path == _CHANGELOG:
            for release in re.split(r"^(?=## )", text, flags=re.MULTILINE):
                automatic, _, written = release.partition(f"### {_WRITTEN}\n")
                # What people wrote says more than the titles of pull requests.
                yield from list(_listed(written)) or _listed(automatic)
        else:
            yield from _listed(text)


def _listed(text: str) -> Iterator[tuple[str, str]]:
    section, entry = None, ""
    for line in [*text.splitlines(), "# "]:
        goes_on = line.startswith("  ") and entry
        if goes_on:
            entry += f" {line.strip()}"
            continue
        if entry and section:
            yield section, entry
        entry = line[2:].strip() if line.startswith("- ") else ""
        if heading := _HEADING.match(line):
            section = heading[2] if heading[2] in _SECTIONS else None


def _arranged(notes: Iterable[tuple[str, str]], installed: set[str]) -> dict[str, Any]:
    """The notes that matter to a project with these packages, by section."""
    sections: dict[str, list[dict[str, Any]]] = {name: [] for name in _SECTIONS}
    left_out = 0
    for section, entry in notes:
        text = _MARKDOWN_LINK.sub(r"\1", _NUMBERS.sub("", entry))
        named = _ABOUT.match(text)
        about = named[1].split(", ") if named else []
        inside = _ABOUT_MAKING.search(text) if not about else None
        if inside or (about and not any(_matters(name, installed) for name in about)):
            left_out += 1
            continue
        said = text[named.end() :] if named else text
        tools = [name for name in about if name != "phlo" and _matters(name, installed)]
        sections[section].append(
            {
                "about": ["Observatory" if name in _OBSERVATORY else name for name in tools],
                "text": f"{said[:1].upper()}{said[1:]}",
            }
        )
    return {
        "sections": [
            {"name": name, "count": len(found), "notes": found[:_SHOWN]}
            for name, found in sections.items()
            if found
        ],
        "left_out": left_out,
    }


def _matters(name: str, installed: set[str]) -> bool:
    if name in _INSIDE:
        return False
    return not name.startswith("phlo-") or name in installed
