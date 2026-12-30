"""Versioned phlo.yaml formats and the rewrites between them.

``phlo.yaml`` carries ``format_version``; a file without one is version 1, the
format every release before versioning wrote. Each release that removes or
renames a key adds a :class:`ConfigStep` that rewrites the previous version
into the next. Releases read only the current format: an older file is
refused with a pointer to ``phlo migrate config``, and ``phlo upgrade apply``
runs the rewrite for you after a backup (ADR 0073).

A step rewrites the text, not a re-dump of the parsed YAML, so comments and
layout survive. In a project whose phlo.yaml includes other files, each file is
rewritten where its settings are. Every rewrite is checked: the rewritten texts
must parse to exactly the document the step's data transform produces, or the
step reports a blocker and nothing is written.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from phlo.config.project_file import (
    FORMAT_KEY,
    PROJECT_FILE,
    FileChange,
    ProjectFileError,
    ProjectFiles,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

CURRENT_FORMAT_VERSION = 2


class ConfigFormatError(ValueError):
    """phlo.yaml is in a format this release cannot read or rewrite."""


@dataclass(frozen=True)
class ConfigStep:
    """Rewrite phlo.yaml from ``version - 1`` to ``version``.

    ``transform`` maps the parsed document to the new one and is the
    specification; ``edit`` produces the same change on the text of one file, given
    what that file holds, and keeps comments; ``blockers`` lists what the step cannot decide for the user.
    """

    version: int
    name: str
    summary: str
    transform: Callable[[dict[str, Any]], dict[str, Any]]
    edit: Callable[[str, dict[str, Any]], str]
    blockers: Callable[[dict[str, Any]], list[str]] = lambda _document: []


def _top_level_line(key: str) -> re.Pattern[str]:
    # A top-level scalar on one line: `key: value  # comment`.
    return re.compile(rf"^{re.escape(key)}[ \t]*:[^\n]*\n?", re.MULTILINE)


def _regulated_transform(document: dict[str, Any]) -> dict[str, Any]:
    result = dict(document)
    if "regulated_mode" in result:
        value = result.pop("regulated_mode")
        result.setdefault("regulated", value)
    return result


def _regulated_edit(text: str, document: dict[str, Any]) -> str:
    if "regulated_mode" not in document:
        return text
    line = _top_level_line("regulated_mode")
    if "regulated" in document:
        # Same value under both keys (anything else is a blocker): drop the old one.
        return line.sub("", text, count=1)
    return re.sub(r"^regulated_mode(?=[ \t]*:)", "regulated", text, count=1, flags=re.MULTILINE)


def _regulated_blockers(document: dict[str, Any]) -> list[str]:
    if "regulated_mode" not in document:
        return []
    value = document["regulated_mode"]
    if not isinstance(value, bool) and value is not None:
        return ["regulated_mode must be true or false before it can become regulated"]
    if "regulated" in document and document["regulated"] != value:
        return [
            "regulated_mode and regulated disagree; delete the one that is wrong, "
            "then migrate again"
        ]
    return []


STEPS: tuple[ConfigStep, ...] = (
    ConfigStep(
        version=2,
        name="regulated_mode-to-regulated",
        summary="rename the removed regulated_mode key to regulated",
        transform=_regulated_transform,
        edit=_regulated_edit,
        blockers=_regulated_blockers,
    ),
)


def _parse(texts: Mapping[str, str]) -> ProjectFiles:
    try:
        return ProjectFiles.parse(texts)
    except ProjectFileError as exc:
        raise ConfigFormatError(str(exc)) from exc


def format_version(document: dict[str, Any]) -> int:
    """The format a parsed phlo.yaml declares; files without one are version 1."""
    value = document.get(FORMAT_KEY, 1)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ConfigFormatError(f"phlo.yaml {FORMAT_KEY} must be a positive whole number")
    return value


def _set_version(text: str, version: int) -> str:
    line = f"{FORMAT_KEY}: {version}\n"
    existing = _top_level_line(FORMAT_KEY)
    if existing.search(text):
        return existing.sub(line, text, count=1)
    # After leading comments and a document marker, so a header comment stays first.
    lines = text.splitlines(keepends=True)
    index = 0
    while index < len(lines) and (
        not lines[index].strip()
        or lines[index].lstrip().startswith("#")
        or lines[index].rstrip() == "---"
    ):
        index += 1
    if index == len(lines) and lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    lines.insert(index, line)
    return "".join(lines)


@dataclass
class ConfigMigration:
    """What migrating a project's phlo.yaml to the current format would do.

    ``steps`` lists only the steps that change a setting in the project; a
    pending migration with no steps only records ``format_version``.
    """

    from_version: int
    to_version: int
    steps: list[dict[str, Any]] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)
    changes: list[FileChange] = field(default_factory=list)

    @property
    def pending(self) -> bool:
        return self.from_version < self.to_version

    @property
    def new_sha256(self) -> str:
        after = {change.path: change.after for change in self.changes}
        return hashlib.sha256(json.dumps(after, sort_keys=True).encode("utf-8")).hexdigest()

    def diff(self) -> str:
        return "".join(
            line
            for change in self.changes
            for line in difflib.unified_diff(
                change.before.splitlines(keepends=True),
                change.after.splitlines(keepends=True),
                change.path,
                f"{change.path} (migrated)",
            )
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "from_version": self.from_version,
            "to_version": self.to_version,
            "state": "blocked" if self.blockers else ("pending" if self.pending else "current"),
            "steps": self.steps,
            "blockers": self.blockers,
            "diff": self.diff(),
            "changes": [asdict(change) for change in self.changes],
            "new_sha256": self.new_sha256 if self.pending and not self.blockers else None,
        }


def plan_config_migration(
    texts: Mapping[str, str], steps: tuple[ConfigStep, ...] = STEPS
) -> ConfigMigration:
    """Rewrite the project's files to the current format in memory; nothing is written.

    ``texts`` has phlo.yaml and the files it includes, as ``ProjectFiles.texts`` does.
    """
    target = max((step.version for step in steps), default=1)
    files = original = _parse(texts)
    document = files.document
    version = format_version(document)
    if version > target:
        raise ConfigFormatError(
            f"phlo.yaml is format {version}, written by a newer phlo; this release reads "
            f"format {target}. Upgrade phlo, or restore the phlo.yaml from before that upgrade"
        )
    migration = ConfigMigration(version, target)
    for step in sorted(steps, key=lambda item: item.version):
        if step.version <= version:
            continue
        blockers = step.blockers(document)
        if blockers:
            migration.blockers += [f"{step.name}: {blocker}" for blocker in blockers]
            break
        expected = step.transform(document)
        expected[FORMAT_KEY] = step.version
        rewritten = _rewritten(files, step)
        if rewritten is None or rewritten.document != expected:
            migration.blockers.append(
                f"{step.name}: phlo.yaml could not be rewritten without changing other "
                f"settings; {step.summary} by hand and set {FORMAT_KEY}: {step.version}"
            )
            break
        # A step with nothing to change in this project only moves the number on.
        if step.transform(document) != document:
            migration.steps.append(
                {"version": step.version, "name": step.name, "summary": step.summary}
            )
        files, document = rewritten, expected
    if not migration.blockers:
        migration.changes = original.changes_to(files)
    return migration


def _rewritten(files: ProjectFiles, step: ConfigStep) -> ProjectFiles | None:
    texts = {name: step.edit(text, files.documents[name]) for name, text in files.texts.items()}
    texts[PROJECT_FILE] = _set_version(texts[PROJECT_FILE], step.version)
    try:
        return ProjectFiles.parse(texts)
    except ProjectFileError:
        return None


def migrate_document(
    document: dict[str, Any], steps: tuple[ConfigStep, ...] = STEPS
) -> dict[str, Any]:
    """Apply the data transforms only (no text), for reading an older format in memory."""
    version = format_version(document)
    for step in sorted(steps, key=lambda item: item.version):
        if step.version <= version:
            continue
        if step.blockers(document):
            return document
        document = {**step.transform(document), FORMAT_KEY: step.version}
    return document
