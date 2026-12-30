"""Keep the roles that people were given in Observatory when another version goes live.

``access/roles.yaml`` and ``access/policies.yaml`` are in git, and a role given to somebody
changes them in the folder that runs. A deploy keeps such a change, as ``git checkout`` would,
unless the new version changes the same file. Then a person has to bring the two together.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from typing import TYPE_CHECKING

from phlo.config.layout import POLICIES_FILE, ROLES_FILE
from phlo.deploy import hold as holds

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

FILES = (ROLES_FILE, POLICIES_FILE)
_ASIDE = "roles-kept.json"


@dataclass(frozen=True, slots=True)
class ChangedFile:
    """What the folder's version has, and what the folder has; None without the file."""

    base: str | None
    now: str | None


def _git(root: Path, *arguments: str) -> str | None:
    """What git prints, to the last byte."""
    done = subprocess.run(
        ["git", "-c", f"safe.directory={root}", "-C", str(root), *arguments],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=False,
    )
    return done.stdout.decode("utf-8", "replace") if done.returncode == 0 else None


def committed(root: Path, commit: str, path: str) -> str | None:
    """The file as a version has it."""
    return _git(root, "show", f"{commit}:{path}")


def _here(root: Path, path: str) -> str | None:
    try:
        return (root / path).read_bytes().decode("utf-8", "replace")
    except FileNotFoundError:
        return None


def changed(root: Path) -> dict[str, ChangedFile]:
    """The files that differ from the version in the folder."""
    return {
        path: ChangedFile(committed(root, "HEAD", path), _here(root, path))
        for path in FILES
        # Git knows best: it may write lines with other ends than it keeps them.
        if _git(root, "status", "--porcelain", "--", path)
    }


def in_the_way(root: Path, commit: str) -> dict[str, ChangedFile]:
    """Those of them that ``commit`` changes too, and into something else."""
    return {
        path: file
        for path, file in changed(root).items()
        if committed(root, commit, path) not in {file.base, file.now}
    }


def set_aside(root: Path) -> None:
    """Remember what the folder has, until the deploy has ended. The first time counts."""
    kept = holds.deploy_dir(root) / _ASIDE
    if not kept.exists():
        now = {path: file.now for path, file in changed(root).items()}
        holds.write_file(kept, json.dumps(now) + "\n")


def forget(root: Path) -> None:
    """The deploy has ended."""
    (holds.deploy_dir(root) / _ASIDE).unlink(missing_ok=True)


def clear(root: Path) -> None:
    """Give the folder the files of its version, so that git lets another take their place."""
    _write(root, {path: file.base for path, file in changed(root).items()})


def put_back(root: Path, before: str, now: str) -> None:
    """Give a folder that went from ``before`` to ``now`` what was set aside.

    A file that differs between the two stays as ``now`` has it.
    """
    kept: Mapping[str, str | None] = json.loads(
        (holds.deploy_dir(root) / _ASIDE).read_text("utf-8")
    )
    same = {
        path: text
        for path, text in kept.items()
        if before == now or committed(root, before, path) == committed(root, now, path)
    }
    _write(root, same)


def _write(root: Path, files: Mapping[str, str | None]) -> None:
    for path, text in files.items():
        if text is None:
            (root / path).unlink(missing_ok=True)
        else:
            (root / path).parent.mkdir(exist_ok=True)
            (root / path).write_bytes(text.encode())
