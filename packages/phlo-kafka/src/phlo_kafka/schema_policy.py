"""Check a batch's values against the types a Kafka consumer asset declares.

New fields may be added through opted-in table stores. A value that does not fit
the declared type of its field halts the consumer: the offsets stay uncommitted
and the records that do not fit go to the dead-letter topic, so an explicit schema
migration is required before the pipeline resumes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import pyarrow as pa
from phlo.exceptions import PhloConfigError

if TYPE_CHECKING:
    from collections.abc import Mapping

# Each declared type: the kinds of JSON value it holds, and its Arrow type. The
# Arrow type is None where the values themselves decide it.
_WHOLE = frozenset({"int"})
_NUMBER = frozenset({"int", "float"})
_NESTED = frozenset({"object", "array"})
DECLARED_TYPES: dict[str, tuple[frozenset[str], pa.DataType | None]] = {
    "int": (_WHOLE, pa.int64()),
    "integer": (_WHOLE, pa.int64()),
    "long": (_WHOLE, pa.int64()),
    "bigint": (_WHOLE, pa.int64()),
    "float": (_NUMBER, pa.float64()),
    "double": (_NUMBER, pa.float64()),
    "string": (frozenset({"string"}), pa.string()),
    "boolean": (frozenset({"boolean"}), pa.bool_()),
    "object": (_NESTED, None),
    "array": (_NESTED, None),
}


@dataclass(frozen=True)
class SchemaDecision:
    """Outcome of checking records against the declared field types."""

    decision: str  # "compatible" | "incompatible"
    reason: str | None = None
    offending: list[dict[str, Any]] = field(default_factory=list)


def check_declared_types(schema: Mapping[str, str]) -> None:
    """Refuse a declared type that no JSON value can be checked against."""
    unknown = {name: kind for name, kind in schema.items() if kind.lower() not in DECLARED_TYPES}
    if unknown:
        name, kind = next(iter(unknown.items()))
        raise PhloConfigError(
            message=f"Kafka schema declares {name!r} as {kind!r}, which is not a known type",
            suggestions=[f"Use one of: {', '.join(DECLARED_TYPES)}"],
        )


def _kind(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    if isinstance(value, str):
        return "string"
    return "array" if isinstance(value, list) else "object"


def evaluate_field_types(
    *, existing_schema: Mapping[str, str], records: list[dict[str, Any]]
) -> SchemaDecision:
    """Compare record values against the declared types, and name the records that do not fit."""
    reason: str | None = None
    offending: list[dict[str, Any]] = []
    for record in records:
        for name, value in record.items():
            declared = existing_schema.get(name)
            if declared is None or value is None:
                continue
            if (kind := _kind(value)) not in DECLARED_TYPES[declared.lower()][0]:
                reason = reason or (
                    f"Field {name!r} changed from {declared!r} to {kind!r}; "
                    "a schema migration is required."
                )
                offending.append(record)
                break
    if offending:
        return SchemaDecision(decision="incompatible", reason=reason, offending=offending)
    return SchemaDecision(decision="compatible")


def records_table(records: list[dict[str, Any]], schema: Mapping[str, str]) -> pa.Table:
    """The records as Arrow, with every field that any of them has, in its declared type."""
    names = list(dict.fromkeys(name for record in records for name in record))
    return pa.table(
        {
            name: pa.array(
                [record.get(name) for record in records],
                DECLARED_TYPES[schema[name].lower()][1] if name in schema else None,
            )
            for name in names
        }
    )
