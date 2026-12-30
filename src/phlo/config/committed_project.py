"""phlo.yaml and the files it includes, as a commit has them."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from phlo.config.project_file import PROJECT_FILE, ProjectFileError, names_in, read_files
from phlo.config.split_files import matching
from phlo.runs.code_version import git

if TYPE_CHECKING:
    from pathlib import Path


def read_committed_document(root: Path, commit: str) -> dict[str, Any]:
    """The settings of that version; empty when it has no phlo.yaml."""
    if git(root, "show", f"{commit}:./{PROJECT_FILE}") is None:
        return {}
    return read_files(_Committed(root, commit)).document


def committed_file_names(root: Path, commit: str) -> list[str]:
    """The files that hold the settings of that version."""
    try:
        return names_in(_Committed(root, commit))
    except ProjectFileError:
        return [PROJECT_FILE]  # Reading the settings reports it.


@dataclass(frozen=True, slots=True)
class _Committed:
    root: Path
    commit: str

    def find(self, pattern: str) -> list[str]:
        """The files of the commit that match."""
        listed = git(self.root, "ls-tree", "-r", "-z", "--name-only", self.commit) or ""
        return matching(listed.split("\0"), pattern)

    def read(self, name: str) -> str:
        """The text that a file has there."""
        return git(self.root, "show", f"{self.commit}:./{name}") or ""
