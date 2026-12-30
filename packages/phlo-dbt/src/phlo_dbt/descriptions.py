"""Write what a dbt model and its columns are in dbt's own YAML, where dbt docs read it.

This module never imports dbt, so the phlo API can plan a change without loading it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import yaml
from phlo.description_files import PlannedFile, WordsFor
from phlo.yaml_edit import Add, Put, edit
from phlo.yaml_reader import load_yaml

if TYPE_CHECKING:
    from collections.abc import Collection, Iterator, Sequence
    from pathlib import Path


def plan_descriptions(
    project: Path, folders: Sequence[Path], several: Sequence[WordsFor]
) -> tuple[list[PlannedFile], list[WordsFor]]:
    """The files that describe models with the new words in them, and the words that are not
    for a dbt model."""
    project = project.resolve()
    ours: dict[Path, dict[str, WordsFor]] = {}
    left = []
    for words in several:
        model = project / (words.model_file or "")
        folder = next((path for path in folders if model.is_relative_to(path.resolve())), None)
        if folder is None or not model.is_file():
            left.append(words)
        else:
            ours.setdefault(folder.resolve(), {})[model.stem] = words
    edits: dict[Path, list[Put | Add]] = {}
    for folder, by_name in ours.items():
        there: dict[str, tuple[Path, list[str | int], dict[str, Any]]] = {}
        for name, path, at, entry in _entries(folder, by_name):
            there.setdefault(name, (path, at, entry))
        for name, words in by_name.items():
            if name in there:
                path, at, entry = there[name]
                edits.setdefault(path, []).extend(_edits(at, entry, words))
            else:
                path = (project / (words.model_file or "")).with_suffix(".yml")
                edits.setdefault(path, []).append(Add(["models"], [_entry(name, words)]))
    planned = []
    for path, changes in edits.items():
        text = path.read_text(encoding="utf-8") if path.is_file() else "version: 2\n"
        planned.append(PlannedFile(path.relative_to(project).as_posix(), edit(text, changes)))
    return planned, left


def _edits(at: list[str | int], entry: dict[str, Any], words: WordsFor) -> Iterator[Put | Add]:
    if words.description is not None:
        yield Put([*at, "description"], words.description)
    known = {
        str(column.get("name", "")).lower(): position
        for position, column in enumerate(entry.get("columns") or [])
        if isinstance(column, dict)
    }
    new = []
    for column, said in words.columns.items():
        position = known.get(column.lower())
        if position is None:
            new.append({"name": column, "description": said})
        else:
            yield Put([*at, "columns", position, "description"], said)
    if new:
        yield Add([*at, "columns"], new)


def _entry(name: str, words: WordsFor) -> dict[str, Any]:
    columns = [{"name": key, "description": text} for key, text in words.columns.items() if text]
    return {
        "name": name,
        **({"description": words.description} if words.description else {}),
        **({"columns": columns} if columns else {}),
    }


def _entries(
    folder: Path, names: Collection[str]
) -> Iterator[tuple[str, Path, list[str | int], dict[str, Any]]]:
    """Each place where dbt's YAML already says something about the models in the files ``names``."""
    for path in sorted([*folder.rglob("*.yml"), *folder.rglob("*.yaml")]):
        try:
            data = load_yaml(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, yaml.YAMLError):
            continue
        models = data.get("models") if isinstance(data, dict) else None
        for index, entry in enumerate(models if isinstance(models, list) else []):
            if not isinstance(entry, dict):
                continue
            # What a version does not say itself, dbt takes from the model.
            for position, version in enumerate(entry.get("versions") or ()):
                if not isinstance(version, dict):
                    continue
                name = str(version.get("defined_in") or f"{entry.get('name')}_v{version.get('v')}")
                if name in names:
                    yield name, path, ["models", index, "versions", position], version
            if entry.get("name") in names:
                yield str(entry["name"]), path, ["models", index], entry


__all__ = ["plan_descriptions"]
