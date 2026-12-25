"""Write what a dbt model and its columns are in dbt's own YAML, where dbt docs read it.

This module never imports dbt, so the Phlo API can plan a change without loading it.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import yaml
from phlo.description_files import PlannedFile, WordsFor
from phlo.yaml_edit import add, put
from phlo.yaml_reader import load_yaml


def plan_descriptions(
    project: Path, folders: Sequence[Path], words: WordsFor
) -> list[PlannedFile] | None:
    """The file that describes the model with ``words`` in it, or None when it is not dbt's."""
    project = project.resolve()
    model = project / (words.model_file or "")
    folder = next((path for path in folders if model.is_relative_to(path.resolve())), None)
    if folder is None or not model.is_file():
        return None
    name = model.stem
    found = next(_entries(folder.resolve(), name), None)
    if found is None:
        path = model.with_suffix(".yml")
        text = path.read_text(encoding="utf-8") if path.is_file() else "version: 2\n"
        text = add(text, ["models"], _entry(name, words))
        return [PlannedFile(path.relative_to(project).as_posix(), text)]
    path, index, entry = found
    text = path.read_text(encoding="utf-8")
    at: list[str | int] = ["models", index]
    if words.description is not None:
        text = put(text, [*at, "description"], words.description)
    known = {
        str(column.get("name", "")).lower(): position
        for position, column in enumerate(entry.get("columns") or [])
        if isinstance(column, dict)
    }
    for column, said in words.columns.items():
        position = known.get(column.lower())
        if position is None:
            text = add(text, [*at, "columns"], {"name": column, "description": said})
        else:
            text = put(text, [*at, "columns", position, "description"], said)
    return [PlannedFile(path.relative_to(project).as_posix(), text)]


def _entry(name: str, words: WordsFor) -> dict[str, Any]:
    columns = [{"name": key, "description": text} for key, text in words.columns.items() if text]
    return {
        "name": name,
        **({"description": words.description} if words.description else {}),
        **({"columns": columns} if columns else {}),
    }


def _entries(folder: Path, name: str) -> Iterator[tuple[Path, int, dict[str, Any]]]:
    """Each place where dbt's YAML already says something about the model."""
    for path in sorted([*folder.rglob("*.yml"), *folder.rglob("*.yaml")]):
        try:
            data = load_yaml(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, yaml.YAMLError):
            continue
        models = data.get("models") if isinstance(data, dict) else None
        for index, entry in enumerate(models if isinstance(models, list) else []):
            if isinstance(entry, dict) and name in _files_of(entry):
                yield path, index, entry


def _files_of(entry: dict[str, Any]) -> set[str]:
    """The names, without ``.sql``, of the files that hold the model of ``entry``."""
    name = str(entry.get("name"))
    versions = [version for version in entry.get("versions") or () if isinstance(version, dict)]
    return {
        name,
        *(str(version.get("defined_in") or f"{name}_v{version.get('v')}") for version in versions),
    }


__all__ = ["plan_descriptions"]
