"""What people say about the project's tables and jobs, in ``descriptions/*.yml``.

One file says what a table and its columns are, who looks after it, which domain it is in
(:mod:`phlo.domains`), when it is late, and whether it is turned off::

    table: gold.daily_sales
    description: Sales for each day, city and category.
    owner: finance
    domain: Shop
    freshness_hours: 26
    turned_off: true
    columns:
      revenue: What customers paid, without the orders they sent back.

It works for every table, however it is made, and it wins over what the table's
own code says. A transformation provider with a home of its own for descriptions,
such as dbt's YAML, keeps the words there instead
(:meth:`~phlo.plugins.base.transformation_provider.TransformationProviderPlugin.plan_descriptions`).
The owner, the domain, the limit and whether it is turned off stay here, where phlo reads them at once
and no model has to be built again.

A file can be about a job instead, and say what people call it. ``job`` is the id that the
job has in its address in Observatory::

    job: schedule_0_6_*_*_*
    name: Nightly shop load
    description: Loads yesterday's orders and builds the reports on them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from phlo.description_files import PlannedFile, WordsFor
from phlo.exceptions import PhloConfigError
from phlo.logging_context import get_logger
from phlo.yaml_edit import Put, YamlNotEditable, edit
from phlo.yaml_reader import load_yaml
from phlo.yaml_writer import dump_yaml

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

logger = get_logger(__name__)

FOLDER = "descriptions"
JOB_FOLDER = f"{FOLDER}/jobs"
# It stands in lists, beside how the job went.
LONGEST_JOB_NAME = 120
# It is a heading in lists.
LONGEST_DOMAIN = 60
_FILE_NAME = re.compile(r"[^a-z0-9_.-]+")


class _File(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # ``schema.table``, or what phlo calls something that is no table.
    table: str = Field(min_length=1)
    description: str | None = None
    owner: str | None = None
    # What it is about, when that is not what phlo makes of it.
    domain: str | None = Field(default=None, max_length=LONGEST_DOMAIN)
    # It is late after this many hours without a load.
    freshness_hours: int | None = Field(default=None, ge=1, strict=True)
    # Nothing runs it. Not called ``off``, which YAML reads as the word for false.
    turned_off: bool = Field(default=False, strict=True)
    columns: dict[str, str | None] = Field(default_factory=dict)


class _JobFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job: str = Field(min_length=1)
    name: str | None = Field(default=None, max_length=LONGEST_JOB_NAME)
    description: str | None = None


@dataclass(frozen=True)
class DescribedJob:
    """What the project says about one job."""

    path: str
    name: str | None = None
    description: str | None = None


@dataclass(frozen=True)
class Described:
    """What the project says about one table. Names of columns are in lower case."""

    path: str
    description: str | None = None
    columns: Mapping[str, str] = field(default_factory=dict)
    owner: str | None = None
    freshness_hours: int | None = None
    turned_off: bool = False
    domain: str | None = None

    @property
    def has_words(self) -> bool:
        """Whether it says what the table is, and not only how phlo treats it."""
        return bool(self.description or self.columns)


_Signature = tuple[tuple[str, int, int], ...]


@dataclass(frozen=True)
class _Said:
    """Everything in the folder: tables by their name in lower case, and jobs by their id."""

    tables: dict[str, Described] = field(default_factory=dict)
    jobs: dict[str, DescribedJob] = field(default_factory=dict)

    def add(self, about: str, said: Described | DescribedJob) -> Described | DescribedJob | None:
        """Keep it, or give back the one that is about the same thing."""
        if isinstance(said, DescribedJob):
            there = self.jobs.setdefault(about, said)
        else:
            there = self.tables.setdefault(_known_as(about), said)
        return None if there is said else there


_kept: dict[Path, tuple[_Signature, _Said]] = {}


def read_descriptions(root: Path) -> dict[str, Described]:
    """Every description, by the table's name in lower case.

    Raises :class:`PhloConfigError` with the file that is not right.
    """
    found = _Said()
    for path in _files(root):
        name, said = _read(root, path)
        if there := found.add(name, said):
            raise PhloConfigError(
                message=f"{name} is described in two files",
                suggestions=[f"Keep one of {there.path} and {said.path}"],
            )
    return found.tables


def project_descriptions(root: Path) -> dict[str, Described]:
    """Every table's description that can be read. A file with a mistake is left out and logged."""
    return _said(root).tables


def project_jobs(root: Path) -> dict[str, DescribedJob]:
    """What the project says about its jobs, by their id, as far as it can be read."""
    return _said(root).jobs


def _said(root: Path) -> _Said:
    root = root.resolve()
    files = _files(root)
    signature = tuple(
        (str(path), stat.st_mtime_ns, stat.st_size) for path in files if (stat := path.stat())
    )
    kept = _kept.get(root)
    if kept is not None and kept[0] == signature:
        return kept[1]
    found = _Said()
    for path in files:
        try:
            name, said = _read(root, path)
        except PhloConfigError as exc:
            logger.warning("description_unreadable", file=str(path), reason=str(exc))
            continue
        found.add(name, said)
    _kept[root] = (signature, found)
    return found


def described(root: Path, *names: str | None) -> Described | None:
    """What the project says about the table that goes by one of ``names``."""
    known = project_descriptions(root)
    keys = [_known_as(name) for name in names if name]
    return next((known[key] for key in keys if key in known), None)


def _known_as(name: str) -> str:
    """``gold.sales`` and ``gold/sales`` are two ways to write one asset."""
    return name.lower().replace("/", ".")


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
                if (words.owner, words.domain, words.freshness_hours, words.turned_off) == (
                    None,
                    None,
                    None,
                    None,
                ):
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


def plan_job_words(
    root: Path, job: str, *, name: str | None = None, description: str | None = None
) -> list[PlannedFile]:
    """The file that says it about a job. An empty text takes the old one away.

    Raises :class:`PhloConfigError` when it takes a hand edit.
    """
    now = project_jobs(root).get(job)
    given = {
        key: text
        for key, text in {"name": name, "description": description}.items()
        if text is not None
    }
    if now is None:
        content = {"job": job, **{key: text for key, text in given.items() if text}}
        if len(content) == 1:
            return []
        return [PlannedFile(_new_job_file(root, job), dump_yaml(content))]
    text = (root / now.path).read_text(encoding="utf-8")
    edits = [Put([key], text or None) for key, text in given.items() if text or getattr(now, key)]
    try:
        return [PlannedFile(now.path, edit(text, edits))]
    except YamlNotEditable as exc:
        raise PhloConfigError(
            message=f"The name of {job} could not be written", suggestions=[str(exc)]
        ) from exc


def _new_job_file(root: Path, job: str) -> str:
    """A file that is free. Two schedules can differ only in signs that a file name leaves out."""
    stem = _FILE_NAME.sub("_", job.lower()).strip("._-") or "job"
    names = (f"{JOB_FOLDER}/{stem}{number}.yml" for number in ("", *map(str, range(2, 1000))))
    return next(name for name in names if not (root / name).exists())


def _planned(root: Path, words: WordsFor, now: Described | None) -> PlannedFile:
    if now is None:
        name = _FILE_NAME.sub("_", words.table.lower()).strip("._-") or "table"
        content = {
            "table": words.table,
            **({"description": words.description} if words.description else {}),
            **({"owner": words.owner} if words.owner else {}),
            **({"domain": words.domain} if words.domain else {}),
            **({"freshness_hours": words.freshness_hours} if words.freshness_hours else {}),
            **({"turned_off": True} if words.turned_off else {}),
            "columns": {key: text for key, text in words.columns.items() if text},
        }
        if not content["columns"]:
            del content["columns"]
        return PlannedFile(f"{FOLDER}/{name}.yml", dump_yaml(content))
    text = (root / now.path).read_text(encoding="utf-8")
    edits = [] if words.description is None else [Put(["description"], words.description)]
    if words.owner is not None:
        edits.append(Put(["owner"], words.owner))
    if words.domain is not None and (words.domain or now.domain):
        edits.append(Put(["domain"], words.domain or None))
    if words.freshness_hours is not None and (words.freshness_hours or now.freshness_hours):
        edits.append(Put(["freshness_hours"], words.freshness_hours or None))
    if words.turned_off is not None and words.turned_off != now.turned_off:
        edits.append(Put(["turned_off"], words.turned_off))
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


def _read(root: Path, path: Path) -> tuple[str, Described | DescribedJob]:
    shown = path.relative_to(root).as_posix()
    try:
        data = load_yaml(path.read_text(encoding="utf-8")) or {}
        about_a_job = isinstance(data, dict) and "job" in data
        file = (_JobFile if about_a_job else _File).model_validate(data)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise PhloConfigError(message=f"{shown} could not be read", suggestions=[str(exc)]) from exc
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(map(str, first["loc"]))
        raise PhloConfigError(
            message=f"{shown} is not right", suggestions=[f"{where}: {first['msg']}"]
        ) from exc
    if isinstance(file, _JobFile):
        return file.job, DescribedJob(shown, file.name or None, file.description or None)
    columns = {name.lower(): text for name, text in file.columns.items() if text}
    return file.table, Described(
        shown,
        file.description or None,
        columns,
        file.owner or None,
        file.freshness_hours,
        file.turned_off,
        " ".join((file.domain or "").split()) or None,
    )


__all__ = [
    "FOLDER",
    "LONGEST_DOMAIN",
    "LONGEST_JOB_NAME",
    "Described",
    "DescribedJob",
    "PlannedFile",
    "WordsFor",
    "described",
    "plan_job_words",
    "plan_words",
    "project_descriptions",
    "project_jobs",
    "read_descriptions",
]
