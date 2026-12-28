"""The report files of a project: their names, settings and text."""

from __future__ import annotations

import os
import re
import tempfile
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from phlo.exceptions import PhloConfigError
from phlo.project_files import digest
from phlo.workflow_validation import cron_problems
from phlo.yaml_reader import load_yaml_once
from phlo.yaml_writer import dump_yaml

REPORTS = "reports"
MAX_REPORT_BYTES = 1024 * 1024
_NAME = re.compile(r"[a-z][a-z0-9_]{0,63}")


class ReportRefused(PhloConfigError):
    """This report cannot be read or written as asked."""


class ReportChanged(ReportRefused):
    """Somebody else changed the report since it was read."""


class ReportNotFound(ReportRefused):
    """There is no report of this name."""


class People(BaseModel):
    """Who something is for: names that people sign in with, roles, or everyone."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    users: tuple[str, ...] = ()
    roles: tuple[str, ...] = ()
    everyone: bool = False

    @field_validator("users", "roles")
    @classmethod
    def _named(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        cleaned = tuple(dict.fromkeys(item.strip() for item in value))
        if any(not item or len(item) > 256 for item in cleaned):
            raise ValueError("needs names that are not empty")
        return cleaned


class Editors(People):
    """Who may change the report, besides its author. Never everyone."""

    @model_validator(mode="after")
    def _by_name(self) -> Editors:
        if self.everyone:
            raise ValueError("name the people or roles that may change it")
        return self


class ReportSettings(BaseModel):
    """What ``reports/<name>.yml`` may say."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    readers: People = Field(default_factory=People)
    editors: Editors = Field(default_factory=Editors)
    # Built at these times, and otherwise after its tables load.
    cron: str | None = None
    deliver_to: tuple[str, ...] = ()
    pdf: bool = False

    @field_validator("cron")
    @classmethod
    def _five_fields(cls, value: str | None) -> str | None:
        if value is not None and (problems := cron_problems(value)):
            raise ValueError(" ".join(problems))
        return value


@dataclass(frozen=True, slots=True)
class ReportFile:
    """One report as its files have it now."""

    name: str
    path: Path
    text: str
    settings: ReportSettings
    settings_text: str

    @property
    def digest(self) -> str:
        """Names exactly these two files."""
        return digest(f"{digest(self.text)}{digest(self.settings_text)}")


def reports_folder(root: Path) -> Path:
    """Where the project's reports are."""
    return root / REPORTS


def report_path(root: Path, name: str) -> Path:
    """The file of a report, which need not be there yet."""
    if not _NAME.fullmatch(name):
        raise ReportRefused(
            message=f"{name!r} cannot be a report's name",
            suggestions=["Use small letters, digits and _, and start with a letter"],
        )
    return reports_folder(root) / f"{name}.md"


def report_names(root: Path) -> list[str]:
    """Every report of the project. Files with other names are for reports to include."""
    folder = reports_folder(root)
    if not folder.is_dir():
        return []
    return sorted(
        file.stem
        for file in folder.glob("*.md")
        if _NAME.fullmatch(file.stem) and file.is_file() and not file.is_symlink()
    )


def read_report(root: Path, name: str) -> ReportFile:
    """A report's text and settings."""
    path = report_path(root, name)
    if path.is_symlink() or not path.is_file():
        raise ReportNotFound(message=f"There is no report {name!r}")
    settings_text = _text(path.with_suffix(".yml"))
    return ReportFile(name, path, _text(path), parse_settings(name, settings_text), settings_text)


def parse_settings(name: str, text: str) -> ReportSettings:
    """Read the settings of a report. No text means that they are all as phlo has them."""
    try:
        data = load_yaml_once(text)
        return ReportSettings.model_validate(data if data is not None else {})
    except yaml.YAMLError as exc:
        raise ReportRefused(message=f"{REPORTS}/{name}.yml is not valid YAML: {exc}") from exc
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(part) for part in first["loc"])
        said = first["msg"].removeprefix("Value error, ")
        raise ReportRefused(message=f"{REPORTS}/{name}.yml: {where}: {said}") from exc


def settings_as_text(settings: ReportSettings) -> str:
    """The settings as YAML, without what is as phlo has it anyway."""
    data: dict[str, Any] = settings.model_dump(mode="json", exclude_defaults=True)
    return dump_yaml(data) if data else ""


def write_report(
    root: Path, name: str, text: str, settings: ReportSettings, *, expected: str | None
) -> ReportFile:
    """Save a report. ``expected`` is the digest that was read, or None for a new report."""
    path = report_path(root, name)
    # As a file is read, so that it is found to be what was saved.
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if len(text.encode()) > MAX_REPORT_BYTES:
        raise ReportRefused(message="A report can be at most 1 MB")
    settings_text = settings_as_text(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _one_at_a_time(path.parent):
        _check_unchanged(root, name, expected)
        _replace(path, text)
        beside = path.with_suffix(".yml")
        if settings_text:
            _replace(beside, settings_text)
        else:
            beside.unlink(missing_ok=True)
    return ReportFile(name, path, text, settings, settings_text)


def delete_report(root: Path, name: str, *, expected: str) -> None:
    """Remove a report's files. What was built of it stays until somebody removes that."""
    path = report_path(root, name)
    with _one_at_a_time(path.parent):
        _check_unchanged(root, name, expected)
        path.unlink()
        path.with_suffix(".yml").unlink(missing_ok=True)


def _check_unchanged(root: Path, name: str, expected: str | None) -> None:
    path = report_path(root, name)
    if any(file.is_symlink() for file in (path, path.with_suffix(".yml"))):
        raise ReportRefused(message=f"{REPORTS}/{name} is a link, which phlo does not write to")
    if not path.exists():
        if expected is not None:
            raise ReportNotFound(message=f"There is no report {name!r}")
        return
    # By its text, so that a report with a mistake in its settings can be put right.
    if expected != current_digest(root, name):
        raise ReportChanged(
            message=f"The report {name!r} changed since you opened it"
            if expected is not None
            else f"There already is a report {name!r}"
        )


def current_digest(root: Path, name: str) -> str:
    """The digest of a report's files as they are now, also when its settings are wrong."""
    path = report_path(root, name)
    return digest(f"{digest(_text(path))}{digest(_text(path.with_suffix('.yml')))}")


def _text(path: Path) -> str:
    if path.is_symlink() or not path.exists():
        return ""
    if path.stat().st_size > MAX_REPORT_BYTES:
        raise ReportRefused(message=f"{path.name} is larger than 1 MB")
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ReportRefused(message=f"{path.name} cannot be read: {exc}") from exc


def _replace(path: Path, text: str) -> None:
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".report-")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="") as file:
            file.write(text)
        # mkstemp keeps others out, and the orchestrator may be another user.
        Path(temporary).chmod(0o644)
        Path(temporary).replace(path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


@contextmanager
def _one_at_a_time(folder: Path) -> Generator[None]:
    """Let one save at a time check and replace, across the API's threads and processes."""
    from phlo.process_lock import wait_for_lock

    with wait_for_lock(folder / ".lock"):
        yield
