"""The files of a project that a page may read, and the text files that it may write.

What could hold a password is not among them, nor what phlo and other programs keep
for themselves. A link counts as not there, because it can lead out of the project.
"""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from phlo.exceptions import PhloConfigError

if TYPE_CHECKING:
    from collections.abc import Iterator

MAX_TEXT_BYTES = 256 * 1024
#: In place of a digest, where there is no file yet.
NEW = "new"
#: Written by people to make the project what it is. Everything else counts as data.
CODE_KINDS = frozenset(
    {".py", ".sql", ".yml", ".yaml", ".toml", ".md", ".cfg", ".ini", ".sh", ".r", ".js", ".ts"}
)
_CODE_NAMES = frozenset({"Dockerfile", "Makefile"})
_LEFT_OUT = frozenset({"node_modules", "__pycache__", "venv", "site-packages"})
_SECRET = re.compile(
    r"(?:^|[._-])(?:secrets?|credentials?|passwords?|tokens?|id_rsa|id_ed25519)(?:[._-]|$)"
    r"|\.(?:pem|key|p12|pfx|env|keytab|jks)$",
    re.IGNORECASE,
)


class ProjectFileRefused(PhloConfigError):
    """A page may not have this file, or it is not there."""


@dataclass(frozen=True, slots=True)
class ProjectFile:
    """A file or folder, by its path in the project."""

    path: str
    folder: bool
    size: int


def is_code(path: str) -> bool:
    """Whether a file is a part of what makes the project, and not its data."""
    name = PurePosixPath(path)
    return name.suffix.lower() in CODE_KINDS or name.name in _CODE_NAMES


def digest(content: str) -> str:
    """Names exactly this text."""
    return hashlib.sha256(content.encode()).hexdigest()


def find_path(root: Path, path: str) -> Path:
    """Where ``path`` is, when a page may know of it. It need not be there yet."""
    plain = PurePosixPath(path.strip().removeprefix("./").rstrip("/") or ".")
    if plain.is_absolute() or "\\" in path or "\0" in path or ".." in plain.parts:
        raise ProjectFileRefused(message=f"{path} is not a path in this project")
    if any(not _is_open(part) for part in plain.parts):
        raise ProjectFileRefused(message=f"{path} is not for pages: it may hold secrets")
    target = root / plain
    if any((root / part).is_symlink() for part in (plain, *plain.parents) if part.parts):
        raise ProjectFileRefused(message=f"{path} is a link, and pages do not follow those")
    return target


def list_folder(root: Path, path: str = "", *, most: int = 400) -> list[ProjectFile]:
    """What is in a folder and in those below it, the folders nearest to it first."""
    top = find_path(root, path)
    if not top.is_dir():
        raise ProjectFileRefused(message=f"There is no folder {path} in this project")
    found: list[ProjectFile] = []
    waiting = [top]
    while waiting and len(found) < most:
        for entry in _entries(waiting.pop(0)):
            here = Path(entry.path)
            folder = entry.is_dir(follow_symlinks=False)
            size = 0 if folder else entry.stat(follow_symlinks=False).st_size
            found.append(ProjectFile(here.relative_to(root).as_posix(), folder, size))
            if folder:
                waiting.append(here)
    return found[:most]


def read_text(root: Path, path: str) -> str:
    """The text of a file."""
    target = find_path(root, path)
    if target.is_dir():
        raise ProjectFileRefused(message=f"{path} is a folder")
    try:
        with target.open("rb") as file:
            content = file.read(MAX_TEXT_BYTES + 1)
    except FileNotFoundError:
        raise ProjectFileRefused(message=f"There is no file {path} in this project") from None
    except OSError as exc:
        raise ProjectFileRefused(message=f"{path} cannot be read: {exc.strerror}") from exc
    if len(content) > MAX_TEXT_BYTES:
        raise ProjectFileRefused(message=f"{path} is larger than {MAX_TEXT_BYTES // 1024} KB")
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ProjectFileRefused(message=f"{path} is not a text file") from exc


def read_if_there(root: Path, path: str) -> str | None:
    """The text of a file, or None when there is none yet."""
    return read_text(root, path) if find_path(root, path).exists() else None


def _entries(folder: Path) -> Iterator[os.DirEntry[str]]:
    try:
        with os.scandir(folder) as entries:
            kept = [one for one in entries if _is_open(one.name) and not one.is_symlink()]
    except PermissionError:
        return
    yield from sorted(kept, key=lambda one: one.name)


def _is_open(name: str) -> bool:
    return not (name.startswith(".") or name in _LEFT_OUT or _SECRET.search(name))
