"""Commit notebooks (and models promoted from them) to the project's git repository.

Opt-in with ``PHLO_NOTEBOOK_GIT_COMMIT=1``. Only notebook files and models
promoted from notebooks (in the transformation provider's notebooks folder) can be committed, only those paths go into the commit
(anything else already staged is left alone), and never on a protected branch
or a detached HEAD. The commit's author is the signed-in person; the committer
and any signing follow the repository's own git configuration (the author also
commits when the repository names no committer).
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from phlo.capabilities.model_promotion import active_model_promotion

from phlo_api import notebook_files as files

_PROMOTED_NAME = re.compile(r"^[a-z_][a-z0-9_]{0,63}\.[a-z]{1,8}$")


def promoted_dir(project: Path) -> str | None:
    """The folder models promoted from notebooks go to, or None when there is none."""
    found = active_model_promotion(project)
    return found.directory if found is not None else None


class GitUnavailable(RuntimeError):
    """The project is not a git checkout, or git is missing."""


class GitRefused(ValueError):
    """The commit is not allowed: protected branch, detached HEAD or a disallowed path."""


@dataclass(frozen=True)
class GitStatus:
    branch: str | None
    protected: bool
    changed: list[str]


async def _git(project: Path, *args: str, timeout: float = 30) -> str:
    try:
        process = await asyncio.create_subprocess_exec(
            "git",
            "-C",
            str(project),
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError as exc:
        raise GitUnavailable("git is not installed on the API host.") from exc
    try:
        out, err = await asyncio.wait_for(process.communicate(), timeout)
    except TimeoutError as exc:
        process.kill()
        raise GitUnavailable("git did not answer in time.") from exc
    if process.returncode != 0:
        message = err.decode(errors="replace").strip().splitlines()
        raise GitUnavailable(message[-1] if message else "git failed.")
    return out.decode(errors="replace")


def allowed_path(path: str, models_dir: str | None) -> str:
    """A project-relative path that may be committed from Observatory."""
    clean = PurePosixPath(path).as_posix()
    if clean.startswith(f"{files.NOTEBOOK_DIR}/"):
        files.resolve_notebook_path(Path("/"), clean[len(files.NOTEBOOK_DIR) + 1 :])
        return clean
    if models_dir is not None:
        parent, _, name = clean.rpartition("/")
        if parent == models_dir and _PROMOTED_NAME.fullmatch(name):
            return clean
    raise GitRefused(f"{path} cannot be committed from Observatory.")


async def status(project: Path, protected: set[str]) -> GitStatus:
    await _git(project, "rev-parse", "--is-inside-work-tree")
    branch = (await _git(project, "branch", "--show-current")).strip() or None
    porcelain = await _git(
        project,
        "status",
        "--porcelain=v1",
        "-z",
        "--untracked-files=all",
        "--",
        files.NOTEBOOK_DIR,
        *([models_dir] if (models_dir := promoted_dir(project)) else []),
    )
    prefix = (await _git(project, "rev-parse", "--show-prefix")).strip()
    changed = []
    for entry in porcelain.split("\0"):
        if len(entry) > 3:
            path = entry[3:]
            if prefix and path.startswith(prefix):
                path = path[len(prefix) :]
            changed.append(path)
    return GitStatus(
        branch=branch, protected=branch is None or branch in protected, changed=sorted(changed)
    )


_AUTHOR = re.compile(r"^(?P<name>[^<>]+?)\s*<(?P<email>[^<>\s]+)>$")


async def _committer(project: Path, author: str) -> list[str]:
    """Return git options that make the author the committer when git names nobody.

    The API container has no user git configuration, so a repository that
    does not set ``user.name`` and ``user.email`` itself would refuse the
    commit; the repository's own identity still wins when it has one.
    """
    try:
        await _git(project, "config", "user.email")
        await _git(project, "config", "user.name")
    except GitUnavailable:
        match = _AUTHOR.match(author)
        if match is None:
            raise GitRefused("The signed-in person has no name and email for git.") from None
        return ["-c", f"user.name={match['name']}", "-c", f"user.email={match['email']}"]
    return []


async def commit(
    project: Path,
    paths: list[str],
    message: str,
    *,
    author: str,
    protected: set[str],
) -> tuple[str, str]:
    """Commit exactly ``paths`` and return ``(branch, commit sha)``."""
    if not paths:
        raise GitRefused("Choose at least one file to commit.")
    models_dir = promoted_dir(project)
    targets = sorted({allowed_path(path, models_dir) for path in paths})
    current = await status(project, protected)
    if current.branch is None:
        raise GitRefused("The project is on a detached HEAD. Check out a branch first.")
    if current.protected:
        raise GitRefused(
            f"Notebooks are not committed to {current.branch} from Observatory. "
            "Switch the project to a working branch."
        )
    unchanged = [path for path in targets if path not in current.changed]
    if unchanged:
        raise GitRefused(f"No changes to commit in {', '.join(unchanged)}.")
    text = message.strip()
    if not text or len(text) > 2000:
        raise GitRefused("Write a commit message.")
    await _git(project, "add", "-A", "--", *targets)
    await _git(
        project,
        *await _committer(project, author),
        "commit",
        "--only",
        f"--author={author}",
        "-m",
        text,
        "--",
        *targets,
    )
    sha = (await _git(project, "rev-parse", "HEAD")).strip()
    return current.branch, sha
