"""Change the ``semantic/*.yml`` files the way a person would: one place, the rest as it is."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from phlo.description_files import PlannedFile
from phlo.semantic.definitions import (
    SEMANTIC_DIRECTORY,
    Dimension,
    Measure,
    Metric,
    SemanticLayer,
    load_semantic_layer,
)
from phlo.semantic.errors import SemanticDefinitionError
from phlo.yaml_edit import YamlNotEditable, add, put
from phlo.yaml_reader import load_yaml

SemanticPart = Literal["model", "entity", "dimension", "measure", "metric"]
_LISTS: Mapping[str, str] = {
    "entity": "entities",
    "dimension": "dimensions",
    "measure": "measures",
}


@dataclass(frozen=True)
class Words:
    """A new description for one thing. ``model`` says where a part of a model is."""

    part: SemanticPart
    name: str
    text: str
    model: str | None = None


@dataclass(frozen=True)
class NewMetrics:
    """What to add for one table. The parts of its model go in the model that reads the table."""

    table: str
    model: str
    dimensions: Sequence[Dimension] = ()
    measures: Sequence[Measure] = ()
    metrics: Sequence[Metric] = ()
    description: str | None = field(default=None)


def plan_words(root: Path, words: Sequence[Words]) -> list[PlannedFile]:
    """The files with the new descriptions in them."""
    files = _texts(root)
    changed: dict[str, str] = {}
    for word in words:
        path, at = _where(files, word)
        files[path] = changed[path] = _edited(
            path, put, files[path], [*at, "description"], word.text
        )
    return [PlannedFile(path, text) for path, text in changed.items()]


def plan_metrics(root: Path, new: NewMetrics) -> PlannedFile:
    """The file with the new metrics in it. A table without a semantic model gets one."""
    files = _texts(root)
    found = next(
        (
            (path, index, model)
            for path, text in files.items()
            for index, model in enumerate((load_yaml(text) or {}).get("semantic_models") or [])
            if str(model.get("table", "")).lower() == new.table.lower()
        ),
        None,
    )
    parts = {
        "dimensions": [_said(item) for item in new.dimensions],
        "measures": [_said(item) for item in new.measures],
    }
    if found is None:
        path = f"{SEMANTIC_DIRECTORY}/{new.model}.yml"
        text = files.get(path, "")
        model = {
            "name": new.model,
            **({"description": new.description} if new.description else {}),
            "table": new.table,
            **{key: items for key, items in parts.items() if items},
        }
        text = _edited(path, add, text, ["semantic_models"], model)
    else:
        path, index, _ = found
        text = files[path]
        for key, items in parts.items():
            for item in items:
                text = _edited(path, add, text, ["semantic_models", index, key], item)
    for metric in new.metrics:
        text = _edited(path, add, text, ["metrics"], _said(metric))
    return PlannedFile(path, text)


def model_of_table(layer: SemanticLayer | None, table: str) -> str | None:
    """The semantic model that reads ``table``."""
    models = layer.models if layer else ()
    return next((model.name for model in models if model.table.lower() == table.lower()), None)


def _edited(path: str, edit: Any, *arguments: Any) -> str:
    try:
        return edit(*arguments)
    except YamlNotEditable as exc:
        raise SemanticDefinitionError(f"{path}: {exc}") from exc


def _said(item: Dimension | Measure | Metric) -> dict[str, Any]:
    """As people write it: only what is set, and names instead of small objects."""
    data = item.model_dump(exclude_defaults=True)
    for key in ("measure", "numerator", "denominator"):
        if key in data and set(data[key]) == {"name"}:
            data[key] = data[key]["name"]
    if "metrics" in data:
        data["metrics"] = [
            entry["name"] if set(entry) == {"name"} else entry for entry in data["metrics"]
        ]
    return data


def _texts(root: Path) -> dict[str, str]:
    layer = load_semantic_layer(root)
    return (
        {path: (root / path).read_text(encoding="utf-8") for path in layer.sources} if layer else {}
    )


def _where(files: Mapping[str, str], word: Words) -> tuple[str, list[str | int]]:
    top = "metrics" if word.part == "metric" else "semantic_models"
    owner = word.name if word.part in ("metric", "model") else word.model
    for path, text in files.items():
        for index, item in enumerate((load_yaml(text) or {}).get(top) or []):
            if item.get("name") != owner:
                continue
            if word.part in ("metric", "model"):
                return path, [top, index]
            key = _LISTS[word.part]
            for position, part in enumerate(item.get(key) or []):
                if part.get("name") == word.name:
                    return path, [top, index, key, position]
    raise SemanticDefinitionError(f"There is no {word.part} called {word.name!r}.")


__all__ = ["NewMetrics", "SemanticPart", "Words", "model_of_table", "plan_metrics", "plan_words"]
