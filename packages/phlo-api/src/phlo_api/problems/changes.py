"""What people changed in the project's code shortly before something went wrong."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath

from phlo.runs.code_version import git

_BEFORE = timedelta(days=7)
_MOST_COMMITS = 200
_SECONDS = 10
_COMMIT, _FIELD = "\x1e", "\x1f"


@dataclass(frozen=True, slots=True)
class FileChange:
    """One change to a file that has to do with a table."""

    commit: str
    at: datetime
    by: str
    about: str
    path: str
    # The table that the file makes or describes.
    asset_id: str


def _names(asset_id: str) -> set[str]:
    return {asset_id.rsplit("/", 1)[-1], asset_id}


def _tables_of(root: Path, paths: set[str], assets: Iterable[str]) -> dict[str, str]:
    """The file's table: the one it is named after, or for Python the one it names."""
    found: dict[str, str] = {}
    for asset in assets:
        names = _names(asset)
        named = {path for path in paths if PurePosixPath(path).stem in names}
        python = [path for path in paths if path.endswith(".py")]
        if python:
            words = [part for name in sorted(names) for part in ("-e", name)]
            lines = git(root, "grep", "-l", "-w", "-F", *words, "--", *python, timeout=_SECONDS)
            named.update((lines or "").splitlines())
        for path in named:
            found.setdefault(path, asset)
    return found


def changes_before(root: Path, assets: Iterable[str], at: datetime) -> list[FileChange]:
    """The changes of the week before ``at`` to what makes these tables, the latest first.

    The first of ``assets`` wins where a file has to do with several of them.
    """
    said = git(
        root,
        "log",
        "--no-merges",
        "--relative",
        "--name-only",
        f"--max-count={_MOST_COMMITS}",
        f"--since={(at - _BEFORE).isoformat()}",
        f"--until={at.isoformat()}",
        f"--format={_COMMIT}%H{_FIELD}%cI{_FIELD}%an{_FIELD}%s",
        "--",
        ".",
        timeout=_SECONDS,
    )
    commits: list[tuple[list[str], list[str]]] = []
    for part in (said or "").split(_COMMIT)[1:]:
        head, *lines = part.splitlines()
        commits.append((head.split(_FIELD, 3), [line for line in lines if line]))
    tables = _tables_of(root, {path for _, paths in commits for path in paths}, assets)
    return [
        FileChange(
            commit=commit,
            at=datetime.fromisoformat(when),
            by=who,
            about=about,
            path=path,
            asset_id=tables[path],
        )
        for (commit, when, who, about), paths in commits
        for path in paths
        if path in tables
    ]
