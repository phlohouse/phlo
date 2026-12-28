"""What people say about the project's tables, in ``descriptions/*.yml``.

One file says what a table and its columns are, who looks after it, and when it is late::

    table: gold.daily_sales
    description: Sales for each day, city and category.
    owner: finance
    freshness_hours: 26
    columns:
      revenue: What customers paid, without the orders they sent back.

It works for every table, however it is made, and it wins over what the table's
own code says. A transformation provider with a home of its own for descriptions,
such as dbt's YAML, keeps the words there instead
(:meth:`~phlo.plugins.base.transformation_provider.TransformationProviderPlugin.plan_descriptions`).
The owner and the limit stay here, where phlo reads them at once and no model has to be
built again.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from phlo.description_files import PlannedFile, WordsFor
from phlo.exceptions import PhloConfigError
from phlo.logging_context import get_logger
from phlo.yaml_edit import Put, YamlNotEditable, edit
from phlo.yaml_reader import load_yaml
from phlo.yaml_writer import dump_yaml

logger = get_logger(__name__)

FOLDER = "descriptions"
_FILE_NAME = re.compile(r"[^a-z0-9_.-]+")


class _File(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # ``schema.table``, or what phlo calls something that is no table.
    table: str = Field(min_length=1)
    description: str | None = None
    owner: str | None = None
    # It is late after this many hours without a load.
    freshness_hours: int | None = Field(default=None, ge=1, strict=True)
    columns: dict[str, str | None] = Field(default_factory=dict)


@dataclass(frozen=True)
class Described:
    """What the project says about one table. Names of columns are in lower case."""

    path: str
    description: str | None = None
    columns: Mapping[str, str] = field(default_factory=dict)
    owner: str | None = None
    freshness_hours: int | None = None

    @property
    def has_words(self) -> bool:
        """Whether it says what the table is, and not only who owns it or when it is late."""
        return bool(self.description or self.columns)


_Signature = tuple[tuple[str, int, int], ...]
_kept: dict[Path, tuple[_Signature, dict[str, Described]]] = {}


def read_descriptions(root: Path) -> dict[str, Described]:
    """Every description, by the table's name in lower case.

    Raises :class:`PhloConfigError` with the file that is not right.
    """
    found: dict[str, Described] = {}
    for path in _files(root):
        described = _read(root, path)
        name = described[0].lower()
        if name in found:
            raise PhloConfigError(
                message=f"{name} is described in two files",
                suggestions=[f"Keep one of {found[name].path} and {described[1].path}"],
            )
        found[name] = described[1]
    return found


def project_descriptions(root: Path) -> dict[str, Described]:
    """Every description that can be read. A file with a mistake is left out and logged."""
    root = root.resolve()
    files = _files(root)
    signature = tuple(
        (str(path), stat.st_mtime_ns, stat.st_size) for path in files if (stat := path.stat())
    )
    kept = _kept.get(root)
    if kept is not None and kept[0] == signature:
        return kept[1]
    found: dict[str, Described] = {}
    for path in files:
        try:
            name, described = _read(root, path)
        except PhloConfigError as exc:
            logger.warning("description_unreadable", file=str(path), reason=str(exc))
            continue
        found.setdefault(name.lower(), described)
    _kept[root] = (signature, found)
    return found


def described(root: Path, *names: str | None) -> Described | None:
    """What the project says about the table that goes by one of ``names``."""
    known = project_descriptions(root)
    return next((known[name.lower()] for name in names if name and name.lower() in known), None)


def plan_words(root: Path, several: Sequence[WordsFor]) -> list[PlannedFile]:
    """The files that say all of it, a table each.

    Raises :class:`PhloConfigError` when it takes a hand edit.
    """
    from phlo.capabilities.model_promotion import TRANSFORMATION_PROVIDER_GROUP
    from phlo.installed_packages import entry_points

    now = [(words, described(root, words.table, words.asset)) for words in several]
    left = [
        words
        for words, there in now
        if (there is None or not there.has_words)
        and words.model_file
        and (words.description is not None or words.columns)
    ]
    elsewhere = list(left)
    planned: list[PlannedFile] = []
    try:
        for entry_point in entry_points(group=TRANSFORMATION_PROVIDER_GROUP) if left else ():
            files, left = entry_point.load()().plan_descriptions(root, left)
            planned += files
        for words, there in now:
            if words in elsewhere and words not in left:
                # The model's own file says what it is.
                if words.owner is None and words.freshness_hours is None:
                    continue
                words = replace(words, description=None, columns={})
            planned.append(_planned(root, words, there))
    except YamlNotEditable as exc:
        names = several[0].table if len(several) == 1 else f"{len(several)} tables"
        raise PhloConfigError(
            message=f"The description of {names} could not be written",
            suggestions=[str(exc)],
        ) from exc
    return planned


def _planned(root: Path, words: WordsFor, now: Described | None) -> PlannedFile:
    if now is None:
        name = _FILE_NAME.sub("_", words.table.lower()).strip("._-") or "table"
        content = {
            "table": words.table,
            **({"description": words.description} if words.description else {}),
            **({"owner": words.owner} if words.owner else {}),
            **({"freshness_hours": words.freshness_hours} if words.freshness_hours else {}),
            "columns": {key: text for key, text in words.columns.items() if text},
        }
        if not content["columns"]:
            del content["columns"]
        return PlannedFile(f"{FOLDER}/{name}.yml", dump_yaml(content))
    text = (root / now.path).read_text(encoding="utf-8")
    edits = [] if words.description is None else [Put(["description"], words.description)]
    if words.owner is not None:
        edits.append(Put(["owner"], words.owner))
    if words.freshness_hours is not None and (words.freshness_hours or now.freshness_hours):
        edits.append(Put(["freshness_hours"], words.freshness_hours or None))
    if words.columns:
        written = load_yaml(text).get("columns")
        if not written:
            # Nothing there yet that could be laid out in a way of its own.
            data = load_yaml(edit(text, edits))
            data.pop("columns", None)
            return PlannedFile(now.path, dump_yaml({**data, "columns": dict(words.columns)}))
        names = {name.lower(): name for name in written}
        edits += [
            Put(["columns", names.get(name.lower(), name)], said)
            for name, said in words.columns.items()
        ]
    return PlannedFile(now.path, edit(text, edits))


def _files(root: Path) -> list[Path]:
    folder = root / FOLDER
    return sorted(
        path for path in folder.rglob("*") if path.suffix in {".yml", ".yaml"} and path.is_file()
    )


def _read(root: Path, path: Path) -> tuple[str, Described]:
    shown = path.relative_to(root).as_posix()
    try:
        file = _File.model_validate(load_yaml(path.read_text(encoding="utf-8")) or {})
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise PhloConfigError(message=f"{shown} could not be read", suggestions=[str(exc)]) from exc
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(map(str, first["loc"]))
        raise PhloConfigError(
            message=f"{shown} is not right", suggestions=[f"{where}: {first['msg']}"]
        ) from exc
    columns = {name.lower(): text for name, text in file.columns.items() if text}
    return file.table, Described(
        shown, file.description or None, columns, file.owner or None, file.freshness_hours
    )


__all__ = [
    "FOLDER",
    "Described",
    "PlannedFile",
    "WordsFor",
    "described",
    "plan_words",
    "project_descriptions",
    "read_descriptions",
]
