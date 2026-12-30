"""Which version of the project's code is in its folder: the git commit, if it is one.

Every run is marked with this (``work.started`` in the run journal, and
``code_version`` in the run evidence), so that a changed number can be traced
to the version that made it. A folder with uncommitted changes is not that
commit, and says so.
"""

from __future__ import annotations

import functools
import subprocess
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

_SHORT = 10
_GIT_SECONDS = 20
_MODIFIED = "-modified"


@dataclass(frozen=True, slots=True)
class CodeVersion:
    """A project's commit, the tag on it, and whether the folder differs from it."""

    commit: str
    name: str | None = None
    modified: bool = False

    @property
    def mark(self) -> str:
        """The version as one string to store; equal marks mean equal code, unless modified."""
        return self.commit + (_MODIFIED if self.modified else "")

    @property
    def label(self) -> str:
        """The version as a person knows it: its tag, else its short commit."""
        return (self.name or self.commit[:_SHORT]) + (
            " with uncommitted changes" if self.modified else ""
        )

    def as_attributes(self) -> dict[str, Any]:
        """What the run journal keeps."""
        kept: dict[str, Any] = {"code_version": self.mark}
        if self.name:
            kept["code_version_name"] = self.name
        return kept


def from_attributes(attributes: Mapping[str, Any]) -> CodeVersion | None:
    """The version an event of the run journal carries, or None."""
    mark = attributes.get("code_version")
    if not isinstance(mark, str) or not mark:
        return None
    name = attributes.get("code_version_name")
    return CodeVersion(
        commit=mark.removesuffix(_MODIFIED),
        name=str(name) if name else None,
        modified=mark.endswith(_MODIFIED),
    )


def git(root: Path, *arguments: str, timeout: float = _GIT_SECONDS) -> str | None:
    """What git answers about ``root``; None without git, a repository or a good answer."""
    try:
        done = subprocess.run(
            # The services mount the project with its host owner, whom git would distrust.
            # Reading takes no lock, so it never leaves or meets one.
            [
                "git",
                "--no-optional-locks",
                "-c",
                f"safe.directory={root}",
                "-C",
                str(root),
                *arguments,
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.rstrip("\n") if done.returncode == 0 else None


def tag_of(root: Path, commit: str) -> str | None:
    """The newest tag on ``commit``, or None."""
    tags = git(root, "tag", "--points-at", commit, "--sort=-creatordate")
    return tags.splitlines()[0] if tags else None


def read_code_version(root: Path) -> CodeVersion | None:
    """The version in the project's folder now; None when git cannot say."""
    root = root.resolve()
    commit = git(root, "rev-parse", "--verify", "HEAD^{commit}")
    if not commit:
        return None
    # Files outside the project's folder are not its code.
    changed = git(root, "status", "--porcelain", "--untracked-files=normal", "--", ".")
    if changed is None:
        return None
    return CodeVersion(commit=commit, name=tag_of(root, commit), modified=bool(changed))


@functools.cache
def _of_process(root: Path) -> CodeVersion | None:
    return read_code_version(root)


def running_code_version() -> CodeVersion | None:
    """The version this process runs: what the project's folder held at its first run.

    Kept for the life of the process, which imported the project's code once.
    """
    from phlo.config.env import resolve_project_root

    return _of_process(resolve_project_root(None))
