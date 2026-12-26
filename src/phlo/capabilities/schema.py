"""Default schema change classification, and the columns a schema class declares.

Provides conservative (lowest-common-denominator) classification rules that
storage providers can override via ``SchemaMigrator.classify_change``.
Imported by the phlo CLI schema-registry command and phlo.schema_migration planning.
"""

from __future__ import annotations

from typing import Any, get_type_hints

_DEFAULT_CLASSIFICATIONS: dict[str, str] = {
    "add": "safe",
    "drop": "breaking",
    "rename": "warning",
    "widen_type": "safe",
    "narrow_type": "breaking",
    "reorder": "safe",
    "nullability_relaxed": "safe",
    "nullability_tightened": "breaking",
}

CLASSIFICATION_ORDER = ("safe", "warning", "breaking")


def default_classify_change(change_type: str, **details: Any) -> str:
    """Classify a schema change using conservative defaults, returning ``"safe"``,
    ``"warning"``, or ``"breaking"`` based on change_type and extra context
    such as nullability or default presence.
    """
    if change_type == "add":
        nullable = details.get("nullable", True)
        has_default = details.get("has_default", False)
        if not nullable and not has_default:
            return "breaking"
        if not nullable and has_default:
            return "warning"
        return "safe"

    return _DEFAULT_CLASSIFICATIONS.get(change_type, "breaking")


def worst_classification(classifications: list[str]) -> str:
    """Return the most severe classification present in the list."""
    if not classifications:
        return "safe"
    worst_idx = max(CLASSIFICATION_ORDER.index(c) for c in classifications)
    return CLASSIFICATION_ORDER[worst_idx]


def column_annotations(model: type[Any]) -> dict[str, Any]:
    """Return the annotation of each column of a Pandera model, by the column's own name.

    That is the field's ``alias`` when it has one: on a model's class, a field
    reads as the name of its column.
    """
    found: dict[str, Any] = {}
    for attribute, annotation in get_type_hints(model).items():
        if attribute.startswith("__") or attribute == "Config":
            continue
        name = getattr(model, attribute, None)
        found[name if isinstance(name, str) else attribute] = annotation
    return found
