"""The settings of ``phlo.yaml``, from the shape that phlo checks the file against."""

from __future__ import annotations

from collections.abc import Mapping
from functools import cache
from typing import Any

from phlo.config_schema import ProjectConfig

from phlo_api.assistant.lookups import LookupRefused


@cache
def _shape() -> dict[str, Any]:
    return ProjectConfig.model_json_schema()


def setting_names() -> list[str]:
    """What stands at the top of the file."""
    return sorted(_shape()["properties"])


def about_setting(path: str) -> str:
    """What one setting is, such as ``schedules.cron``, and what goes in it.

    Raises :class:`LookupRefused` when phlo has no such setting, with those that are there.
    """
    found: Mapping[str, Any] = _shape()
    walked: list[str] = []
    for part in filter(None, path.split(".")):
        inside, names = _inside(found)
        if part not in inside and names is None:
            where = ".".join(walked) or "phlo.yaml"
            raise LookupRefused(
                f"phlo has no setting `{part}` in {where}. "
                + (f"There are: {', '.join(sorted(inside))}." if inside else "It holds one value.")
            )
        found = inside.get(part) or names or {}
        walked.append(part)
    inside, names = _inside(found)
    title = ".".join(walked) or "phlo.yaml"
    lines = [f"{title}: {_says(found)}"]
    lines += [f"- {name}: {_says(shape)}" for name, shape in sorted(inside.items())]
    if names is not None:
        lines.append(f"- a name that you choose: {_says(names)}")
        lines += [f"  - {name}: {_says(shape)}" for name, shape in _inside(names)[0].items()]
    return "\n".join(lines)


def _parts(shape: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The shapes that a value may have, with what they refer to looked up."""
    if "$ref" in shape:
        named = _shape()["$defs"][shape["$ref"].rsplit("/", 1)[-1]]
        return _parts(named)
    either = shape.get("anyOf") or shape.get("allOf") or shape.get("oneOf")
    return [part for one in either for part in _parts(one)] if either else [shape]


def _inside(
    shape: Mapping[str, Any],
) -> tuple[dict[str, Mapping[str, Any]], Mapping[str, Any] | None]:
    """The settings within a setting, and the shape of those that people name themselves."""
    known: dict[str, Mapping[str, Any]] = {}
    names: Mapping[str, Any] | None = None
    for part in _parts(shape):
        known |= part.get("properties", {})
        more = part.get("additionalProperties")
        patterns = part.get("patternProperties", {})
        names = names or (more if isinstance(more, dict) and more else None)
        names = names or next(iter(patterns.values()), None)
    return known, names


def _says(shape: Mapping[str, Any]) -> str:
    parts = _parts(shape)
    kinds = dict.fromkeys(
        " or ".join(map(repr, part["enum"])) if "enum" in part else str(part["type"])
        for part in parts
        if "enum" in part or "type" in part
    )
    about = shape.get("description") or next(
        (part["description"] for part in parts if part.get("description")), ""
    )
    default = shape.get("default")
    words = [
        " ".join(str(about).split()),
        f"({', '.join(kind for kind in kinds if kind != 'null') or 'anything'}"
        + (f", {default!r} unless you say otherwise)" if default not in (None, {}, []) else ")"),
    ]
    return " ".join(filter(None, words))


__all__ = ["about_setting", "setting_names"]
