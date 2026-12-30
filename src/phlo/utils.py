"""Common utility functions for phlo.

compact_dict() drops None-valued keys; dedupe_preserve_order() keeps first
occurrences in input order.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping


def compact_dict(d: Mapping[str, Any]) -> dict[str, Any]:
    """Remove None values from a dictionary."""
    return {k: v for k, v in d.items() if v is not None}


def dedupe_preserve_order[T](values: Iterable[T]) -> list[T]:
    """Return unique values in input order."""
    seen: set[T] = set()
    deduped: list[T] = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        deduped.append(value)
    return deduped
