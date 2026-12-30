"""Keep infinite numbers on their way through DLT.

DLT passes rows on as JSON, which has no infinity, and writes null instead. Text gets
through, and DLT turns the text ``inf`` back into the number in a column that holds
doubles. DataFrames and Arrow tables do not go through JSON.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

import dlt

if TYPE_CHECKING:
    from dlt.common.schema.typing import TColumnSchema

_INFINITE = (float("inf"), float("-inf"))


def _as_text(row: dict[str, Any], prefix: str, found: set[str]) -> dict[str, Any]:
    """``row`` with infinite numbers as text; ``found`` collects the columns they are in."""
    changed: dict[str, Any] = {}
    for name, value in row.items():
        if type(value) is float:
            if value in _INFINITE:
                changed[name] = str(value)
                found.add(f"{prefix}{name}")
        elif (
            type(value) is dict
            and (inner := _as_text(value, f"{prefix}{name}__", found)) is not value
        ):
            changed[name] = inner
    return {**row, **changed} if changed else row


def _step(typed: set[str], column_name: Callable[[str], str]) -> Callable[[Any], Any]:
    def convert(item: Any, meta: Any = None) -> Any:
        if meta is not None:
            return item  # The source sends hints or a table name of its own along.
        found: set[str] = set()
        if type(item) is dict:
            kept: Any = _as_text(item, "", found)
        elif type(item) is list and item and type(item[0]) is dict:
            kept = [_as_text(row, "", found) if type(row) is dict else row for row in item]
        else:
            return item
        # A column that was declared as another type cannot hold the number.
        if not found or any(column_name(name) in typed for name in found):
            return item
        columns: list[TColumnSchema] = [
            {"name": name, "data_type": "double"} for name in sorted(found)
        ]
        return dlt.mark.with_hints(kept, dlt.mark.make_hints(columns=columns))

    return convert


def keep_infinities(dlt_source: Any) -> Any:
    """Add the step to every resource of a DLT source, or to one resource."""
    resources = getattr(dlt_source, "resources", None)
    selected = list(resources.selected.values()) if resources is not None else [dlt_source]
    for resource in selected:
        if not callable(getattr(resource, "add_step", None)):
            continue
        naming = dlt.Schema("names").naming
        declared = resource.columns if isinstance(resource.columns, Mapping) else {}
        typed = {
            naming.normalize_path(name)
            for name, column in declared.items()
            if column.get("data_type") not in (None, "double")
        }
        resource.add_step(_step(typed, naming.normalize_path))
    return dlt_source


__all__ = ["keep_infinities"]
