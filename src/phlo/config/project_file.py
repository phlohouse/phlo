"""phlo.yaml and the files it includes: reading them as one, and changing the right one.

Everything that reads or changes the project's settings goes through here, so that no
command sees only a part of a split project (:mod:`phlo.config.split_files` has the rules).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from phlo.config.split_files import (
    INCLUDE,
    Files,
    Folder,
    SplitError,
    SplitFormat,
    matching,
    merge,
    share_out,
)
from phlo.config.yaml_blocks import render_changes
from phlo.yaml_reader import load_yaml

PROJECT_FILE = "phlo.yaml"
FORMAT_KEY = "format_version"
# Who may read which tables, usually one file per table.
ACCESS_TABLES = "access/tables"
_FORMAT = SplitFormat(
    main=PROJECT_FILE,
    suffixes=(".yaml", ".yml"),
    parse=load_yaml,
    always=(f"{ACCESS_TABLES}/**/*.yaml", f"{ACCESS_TABLES}/**/*.yml"),
    joined=("access_policies",),
)


class ProjectFileError(yaml.YAMLError, ValueError):
    """The project's settings cannot be read; the message names the file."""


@dataclass(frozen=True, slots=True)
class FileChange:
    """One of the project's settings files, before and after a change."""

    path: str
    before: str
    after: str


@dataclass(frozen=True, slots=True)
class ProjectFiles:
    """The text of each settings file, ``phlo.yaml`` first."""

    texts: dict[str, str]
    documents: dict[str, dict[str, Any]]

    @classmethod
    def parse(cls, texts: Mapping[str, str]) -> ProjectFiles:
        """Take texts that are already read."""
        documents = {name: _document(name, text) for name, text in texts.items()}
        files = cls(dict(texts), documents)
        _ = files.document  # A setting in two files is found now, not at its first use.
        return files

    @property
    def document(self) -> dict[str, Any]:
        """All settings as one document, without ``include``."""
        try:
            return merge(self.documents, _FORMAT.joined)
        except SplitError as exc:
            raise ProjectFileError(str(exc)) from exc

    def file_of(self, path: Sequence[Any]) -> str:
        """The file that has the setting at ``path``, or the most of the way to it."""

        def depth(document: Any) -> int:
            for index, key in enumerate(path):
                if not isinstance(document, Mapping) or key not in document:
                    return index
                document = document[key]
            return len(path)

        return max(self.documents, key=lambda name: depth(self.documents[name]))

    def holding(self, updated: Mapping[str, Any]) -> ProjectFiles:
        """These files changed to hold ``updated``, each setting in the file that has it.

        Only the lines of changed settings are written anew, so comments stay.
        """
        shares = share_out(updated, self.documents, _FORMAT.joined)
        if INCLUDE in self.documents[PROJECT_FILE]:
            main = shares[PROJECT_FILE]
            main[INCLUDE] = self.documents[PROJECT_FILE][INCLUDE]
            order = [*self.documents[PROJECT_FILE], *main]
            shares[PROJECT_FILE] = {key: main[key] for key in dict.fromkeys(order) if key in main}
        changed = ProjectFiles.parse(
            {
                name: text
                if shares[name] == self.documents[name]
                else render_changes(text, shares[name])
                for name, text in self.texts.items()
            }
        )
        if changed.document != dict(updated):
            raise ProjectFileError("the change does not fit the project's settings files")
        return changed

    def changes_to(self, after: ProjectFiles) -> list[FileChange]:
        """The files that are different afterwards."""
        return [
            FileChange(name, self.texts.get(name, ""), text)
            for name, text in after.texts.items()
            if text != self.texts.get(name, "")
        ]

    def changed(self, updated: Mapping[str, Any]) -> list[FileChange]:
        """What writing ``updated`` does to the files. Nothing is written."""
        return self.changes_to(self.holding(updated))


def _document(name: str, text: str) -> dict[str, Any]:
    try:
        document = _FORMAT.document(name, text)
    except yaml.YAMLError as exc:
        raise ProjectFileError(f"{name} contains invalid YAML: {exc}") from exc
    except SplitError as exc:
        raise ProjectFileError(str(exc)) from exc
    if name != PROJECT_FILE and FORMAT_KEY in document:
        raise ProjectFileError(f"{name}: {FORMAT_KEY} belongs in {PROJECT_FILE}")
    return document


def read_files(files: Files) -> ProjectFiles:
    """Read a project's settings from wherever its files are."""
    main = files.read(PROJECT_FILE)
    try:
        names = _FORMAT.names(_document(PROJECT_FILE, main), files)
    except SplitError as exc:
        raise ProjectFileError(str(exc)) from exc
    return ProjectFiles.parse({PROJECT_FILE: main, **{name: files.read(name) for name in names}})


def read_project_files(root: Path) -> ProjectFiles:
    """Read phlo.yaml and what it includes.

    Raises OSError when there is no phlo.yaml, and ProjectFileError (a ``yaml.YAMLError``)
    when the files cannot be read as one configuration.
    """
    return read_files(Folder(root))


def project_files_or_new(root: Path) -> ProjectFiles:
    """The same, and a new, empty phlo.yaml where there is none yet."""
    if (root / PROJECT_FILE).is_file():
        return read_project_files(root)
    return ProjectFiles.parse({PROJECT_FILE: ""})


def read_project_document(root: Path) -> dict[str, Any]:
    """The project's settings as one document, not validated. Raises as read_project_files."""
    return read_project_files(root).document


def settings_or_empty(root: Path) -> dict[str, Any]:
    """The same for a caller that goes on without settings; others report what is wrong."""
    try:
        return read_project_document(root)
    except (OSError, ValueError, yaml.YAMLError):
        return {}


def read_committed_document(root: Path, commit: str) -> dict[str, Any]:
    """The settings as a commit has them; empty when it has no phlo.yaml."""
    from phlo.runs.code_version import git

    if git(root, "show", f"{commit}:./{PROJECT_FILE}") is None:
        return {}
    return read_files(_Committed(root, commit)).document


def committed_file_names(root: Path, commit: str) -> list[str]:
    """phlo.yaml and the files it includes, as a commit has them."""
    files = _Committed(root, commit)
    try:
        others = _FORMAT.names(_document(PROJECT_FILE, files.read(PROJECT_FILE)), files)
    except (ProjectFileError, SplitError):
        others = []  # Reading the settings reports it.
    return [PROJECT_FILE, *others]


@dataclass(frozen=True, slots=True)
class _Committed:
    root: Path
    commit: str

    def find(self, pattern: str) -> list[str]:
        from phlo.runs.code_version import git

        listed = git(self.root, "ls-tree", "-r", "-z", "--name-only", self.commit) or ""
        return matching(listed.split("\0"), pattern)

    def read(self, name: str) -> str:
        from phlo.runs.code_version import git

        return git(self.root, "show", f"{self.commit}:./{name}") or ""


def write_changes(root: Path, changes: Iterable[FileChange]) -> None:
    """Write what :meth:`ProjectFiles.changed` worked out.

    Nothing is written when someone edited one of the files in the meantime.
    """
    changes = list(changes)
    for change in changes:
        path = root / change.path
        if (path.read_text(encoding="utf-8") if path.is_file() else "") != change.before:
            raise ProjectFileError(
                f"{change.path} was edited in the meantime, so nothing was changed; try again"
            )
    for change in changes:
        (root / change.path).write_text(change.after, encoding="utf-8")


def write_project_document(root: Path, updated: Mapping[str, Any]) -> list[FileChange]:
    """Change the project's files to hold ``updated``; say which ones changed."""
    changes = read_project_files(root).changed(updated)
    write_changes(root, changes)
    return changes


def project_file_names(root: Path) -> list[str]:
    """phlo.yaml and the files it includes, as far as they can be told.

    For what copies, compares or watches them. A list that cannot be read counts as none:
    whoever reads the settings reports it.
    """
    try:
        info = (root / PROJECT_FILE).stat()
    except OSError:
        return [PROJECT_FILE]
    try:
        included = _included(root, info.st_mtime_ns, info.st_size)
        others = _FORMAT.names({INCLUDE: included}, Folder(root))
    except (OSError, ValueError, yaml.YAMLError):
        others = []
    return [PROJECT_FILE, *others]


def is_project_file(root: Path, name: str) -> bool:
    """Whether a file called ``name`` is, or would be, read as the project's settings."""
    try:
        text = (root / PROJECT_FILE).read_text(encoding="utf-8")
    except FileNotFoundError:
        text = ""
    return name == PROJECT_FILE or _FORMAT.reads(_document(PROJECT_FILE, text), name)


@lru_cache(maxsize=16)
def _included(root: Path, _mtime_ns: int, _size: int) -> Any:
    """The ``include`` list as the file had it at that time and size."""
    text = (root / PROJECT_FILE).read_text(encoding="utf-8")
    return _document(PROJECT_FILE, text).get(INCLUDE) if INCLUDE in text else None


def project_file_stamps(root: Path) -> tuple[tuple[str, int, int] | None, ...]:
    """Time and size of each file, to see whether one changed since."""
    stamps: list[tuple[str, int, int] | None] = []
    for name in project_file_names(root):
        try:
            info = (root / name).stat()
        except OSError:
            stamps.append(None)
        else:
            stamps.append((name, info.st_mtime_ns, info.st_size))
    return tuple(stamps)


def changed_names(changes: Iterable[FileChange]) -> str:
    """The changed files by name, to tell someone."""
    return ", ".join(change.path for change in changes) or PROJECT_FILE
