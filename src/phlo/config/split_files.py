"""One configuration kept in several files, with a main file that includes the others.

``phlo.yaml`` and ``phlo.toml`` can both be split this way. The rules are the same for
both, and the transform engine follows them for ``phlo.toml`` too:

* ``include``, a list at the top of the main file, names files or patterns (``*``, ``?``
  and ``**``) inside the project. An entry that finds nothing is an error.
* Every file has the same keys as the main file, and together they are one document.
* A setting may be in one file only. Which of two would win is not something to guess.
* A few settings are lists of rules, and each file can add its own.
"""

from __future__ import annotations

import difflib
import os
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Any, Protocol

INCLUDE = "include"


class SplitError(ValueError):
    """The files cannot be read as one configuration."""


class Files(Protocol):
    """Where the files are: a folder, or a version of it in git."""

    def find(self, pattern: str) -> Iterable[str]:
        """The files that match, relative to the main file's folder."""
        ...

    def read(self, name: str) -> str:
        """The text of one file."""
        ...


@lru_cache(maxsize=256)
def _pattern(pattern: str) -> re.Pattern[str]:
    parts = re.split(r"(\*\*/|\*|\?)", pattern)
    wild = {"**/": "(?:[^/]+/)*", "*": "[^/]*", "?": "[^/]"}
    return re.compile("".join(wild.get(part) or re.escape(part) for part in parts))


def matching(names: Iterable[str], pattern: str) -> list[str]:
    """Those of ``names`` that the pattern of an ``include`` list means."""
    fits = _pattern(pattern).fullmatch
    return sorted(name for name in names if fits(name))


@dataclass(frozen=True, slots=True)
class Folder:
    """Files on this machine."""

    root: Path

    def find(self, pattern: str) -> list[str]:
        """The files that match, sorted."""
        if not re.search(r"[*?]", pattern):
            return [self._inside(pattern)] if (self.root / pattern).is_file() else []
        # Only the folder before the first wildcard can hold a match.
        start = re.split(r"[*?]", pattern)[0].rpartition("/")[0]
        found = []
        for folder, below, files in os.walk(self.root / start, followlinks=True):
            if "**" not in pattern:
                deepest = pattern.count("/")
                depth = len(Path(folder).relative_to(self.root).parts)
                if depth >= deepest:
                    below.clear()
            here = Path(folder).relative_to(self.root)
            for name in below:
                if (self.root / here / name).is_symlink():
                    self._inside((here / name).as_posix())
            found += [(here / name).as_posix() for name in files]
        return [self._inside(name) for name in matching(found, pattern)]

    def _inside(self, name: str) -> str:
        """``name``, unless a link on the way leads out of the folder."""
        if not (self.root / name).resolve().is_relative_to(self.root.resolve()):
            raise SplitError(f"{name} is a link that leads out of this project")
        return name

    def read(self, name: str) -> str:
        """The text of one file."""
        return (self.root / name).read_text(encoding="utf-8")


@dataclass(frozen=True, slots=True)
class SplitFormat:
    """How one kind of configuration is written and which files it is in."""

    main: str
    suffixes: tuple[str, ...]
    parse: Callable[[str], Any]
    # Read without being included, such as the folder for contracts.
    always: tuple[str, ...] = ()
    # Lists at the top that files share: together they are one list, in the order of the files.
    joined: tuple[str, ...] = ()

    def names(self, main_document: Mapping[str, Any], files: Files) -> list[str]:
        """Every file besides the main one, in the order they are read."""
        found = {name for pattern in self.always for name in files.find(pattern)}
        for pattern in self._included(main_document):
            names = list(files.find(pattern))
            if not names:
                raise SplitError(
                    f"{self.main}: `{INCLUDE}` names {pattern}, and there is no such file"
                )
            found.update(names)
        return sorted(found - {self.main})

    def reads(self, main_document: Mapping[str, Any], name: str) -> bool:
        """Whether a file called ``name`` is one of the others, also when it is not there yet."""
        patterns = [*self.always, *self._included(main_document)]
        return any(matching([name], pattern) for pattern in patterns)

    def _included(self, document: Mapping[str, Any]) -> list[str]:
        listed = document.get(INCLUDE)
        if listed is None:
            return []
        if not isinstance(listed, list) or not all(isinstance(item, str) for item in listed):
            raise SplitError(
                f"{self.main}: `{INCLUDE}` is a list of files, such as "
                f'["config/*{self.suffixes[0]}"]'
            )
        # ``./config/a.yaml`` is the same file as ``config/a.yaml``.
        paths = [PurePosixPath(pattern) for pattern in listed]
        for pattern, path in zip(listed, paths, strict=True):
            if (
                path.is_absolute()
                or ".." in path.parts
                or re.search(r"[\\\[\]{}]", pattern)
                or not pattern.endswith(self.suffixes)
            ):
                raise SplitError(
                    f"{self.main}: `{INCLUDE}` names {pattern}; name {self.suffixes[0]} files in "
                    f"this project, such as config/*{self.suffixes[0]}"
                )
        return [path.as_posix() for path in paths]

    def document(self, name: str, text: str) -> dict[str, Any]:
        """One file by itself. An empty one holds nothing."""
        document = self.parse(text)
        if document is None:
            return {}
        if not isinstance(document, dict):
            raise SplitError(f"{name} root must be a mapping")
        if name != self.main and INCLUDE in document:
            raise SplitError(f"{name}: only {self.main} can include other files")
        return document


def merge(documents: Mapping[str, Mapping[str, Any]], joined: Iterable[str] = ()) -> dict[str, Any]:
    """The one document that several files hold, by file name. ``include`` is not in it."""
    merged: dict[str, Any] = {}
    owners: dict[tuple[Any, ...], str] = {}
    for name, document in documents.items():
        rest = dict(document)
        for key in joined:
            if isinstance(merged.get(key), list) and isinstance(rest.get(key), list):
                merged[key] = [*merged[key], *rest.pop(key)]
        _merge(merged, rest, name, (), owners)
    merged.pop(INCLUDE, None)
    return merged


def _merge(
    into: dict[str, Any],
    more: Mapping[str, Any],
    name: str,
    path: tuple[Any, ...],
    owners: dict[tuple[Any, ...], str],
) -> None:
    for key, value in more.items():
        here = (*path, key)
        if key not in into:
            owners[here] = name
            if isinstance(value, Mapping):
                into[key] = {}
                _merge(into[key], value, name, here, owners)
            else:
                into[key] = value
        elif isinstance(into[key], dict) and isinstance(value, Mapping):
            _merge(into[key], value, name, here, owners)
        else:
            raise SplitError(
                f"{'.'.join(map(str, here))} is set in both {owners[here]} and {name}; "
                "keep one of them"
            )


def share_out(
    updated: Mapping[str, Any],
    documents: Mapping[str, Mapping[str, Any]],
    joined: Iterable[str] = (),
) -> dict[str, dict[str, Any]]:
    """Give each part of ``updated`` to the file that holds it now.

    What is new goes to the file with the block it is in, and a new block to the main file,
    which comes first in ``documents``.
    """
    shares = _share(updated, documents)
    for key in joined:
        lists = {name: part[key] for name, part in documents.items() if key in part}
        if len(lists) > 1 and isinstance(updated.get(key), list):
            for share in shares.values():
                share.pop(key, None)
            for name, items in _share_list(updated[key], lists).items():
                shares[name][key] = items
    return {name: _in_order_of(documents[name], shares[name]) for name in documents}


def _share(
    updated: Mapping[str, Any], holding: Mapping[str, Mapping[str, Any]]
) -> dict[str, dict[str, Any]]:
    shares: dict[str, dict[str, Any]] = {name: {} for name in holding}
    for key, value in updated.items():
        holders = {name: part[key] for name, part in holding.items() if key in part}
        first = next(iter(holders or holding))
        if not (
            value
            and holders
            and isinstance(value, Mapping)
            and all(isinstance(part, Mapping) for part in holders.values())
        ):
            shares[first][key] = value
            continue
        for name, part in _share(value, holders).items():
            # A block that was empty all along may stay so; one that lost all it had goes.
            if part or not holders[name]:
                shares[name][key] = part
    return shares


def _share_list(updated: list[Any], lists: Mapping[str, list[Any]]) -> dict[str, list[Any]]:
    """The items for each file. A new one goes to the file with the item before it."""
    owners = [name for name, items in lists.items() for _ in items]
    before = [repr(item) for items in lists.values() for item in items]
    after = [repr(item) for item in updated]
    first = next(iter(lists))
    shares: dict[str, list[Any]] = {}
    for _, start, end, new_start, new_end in difflib.SequenceMatcher(
        None, before, after, autojunk=False
    ).get_opcodes():
        for position in range(new_start, new_end):
            old = start + position - new_start
            # Past what it replaces, an item joins the last one there, or the one before it.
            old = old if old < end else end - 1
            name = owners[old] if old >= 0 else first
            shares.setdefault(name, []).append(updated[position])
    return shares or {first: []}


def _in_order_of(old: Mapping[str, Any], new: Mapping[str, Any]) -> dict[str, Any]:
    """``new`` with the keys it shares with ``old`` in the same order, so that lines can stay."""
    ordered = [*(key for key in old if key in new), *(key for key in new if key not in old)]
    return {
        key: _in_order_of(old[key], new[key])
        if isinstance(new[key], Mapping) and isinstance(old.get(key), Mapping)
        else new[key]
        for key in ordered
    }
