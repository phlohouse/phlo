"""Which changes only say something about tables, so that no table has to be built for them."""

from __future__ import annotations

from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from phlo import home_graphs
from phlo.changes.copy_of_project import with_change
from phlo.changes.records import Change, ChangedFile
from phlo.descriptions import FOLDER, read_descriptions
from phlo.exceptions import PhloConfigError
from phlo.project_layout import METRICS, is_part
from phlo.semantic.compiler import check_metrics
from phlo.semantic.definitions import load_semantic_layer
from phlo.semantic.errors import SemanticError
from phlo.yaml_reader import load_yaml

# Says nothing by itself about what a table holds.
_NAMES = frozenset({"name", "version"})


def builds(change: Change) -> bool:
    """Whether the change can make a table hold something else."""
    return bool(models_to_build(change))


def models_to_build(change: Change) -> list[str]:
    """The models of the change whose tables can hold something else."""
    return [
        model
        for model in change.models
        if any(not _only_words(file) for file in change.files_of(model))
    ]


def only_for_phlo(file: ChangedFile) -> bool:
    """Whether only phlo reads the file, and reads it anew each time."""
    return (
        file.path == home_graphs.FILE
        or PurePosixPath(file.path).parts[0] == FOLDER
        or is_part(file.path, METRICS)
    )


def turns_on_or_off(file: ChangedFile) -> bool:
    """Whether the file starts or stops saying that something is turned off."""
    if PurePosixPath(file.path).parts[0] != FOLDER:
        return False
    before, after = (_turned_off(text) for text in (file.before, file.content))
    return before != after


def _turned_off(text: str | None) -> bool:
    try:
        said = load_yaml(text or "")
    except yaml.YAMLError:
        return False
    return isinstance(said, dict) and said.get("turned_off") is True


def check(root: Path, change: Change) -> None:
    """Refuse a change that would leave descriptions, metrics or graphs that cannot be read."""
    if not any(only_for_phlo(file) for file in change.files):
        return
    with with_change(root, change) as copy:
        read_descriptions(copy)
        try:
            if (layer := load_semantic_layer(copy)) is not None:
                check_metrics(layer)
            # A metric can go although Home shows it. Home then says so.
            if any(file.path == home_graphs.FILE for file in change.files):
                home_graphs.check_graphs(copy, layer)
        except SemanticError as exc:
            raise PhloConfigError(
                message=f"{change.id} cannot go live", suggestions=[str(exc)]
            ) from exc


def _only_words(file: ChangedFile) -> bool:
    if only_for_phlo(file) or file.path.endswith(".md"):
        return True
    if not file.path.endswith((".yml", ".yaml")):
        return False
    try:
        before, after = (_meaning(load_yaml(text or "")) for text in (file.before, file.content))
    except yaml.YAMLError:
        return False
    # A file that is new, and one that says nothing, mean the same.
    return (before or {}) == (after or {})


def _meaning(data: Any) -> Any:
    """``data`` without its descriptions, and without what is only named to be described."""
    if isinstance(data, dict):
        kept = {
            key: said
            for key, value in data.items()
            if key != "description" and (said := _meaning(value)) not in (None, [], {})
        }
        return {} if set(kept) <= _NAMES else kept
    if isinstance(data, list):
        return [said for item in data if (said := _meaning(item)) not in (None, [], {})]
    return data


__all__ = ["builds", "check", "models_to_build", "only_for_phlo", "turns_on_or_off"]
