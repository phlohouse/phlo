"""Compile bounded typed preview predicates without accepting SQL fragments."""

import re
from collections.abc import Mapping
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    TypeAdapter,
)


class ComparisonFilter(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    column: str = Field(min_length=1, max_length=256)
    operator: Literal["eq", "ne", "lt", "lte", "gt", "gte"]
    value: StrictStr | StrictInt | StrictFloat | StrictBool


class NullFilter(BaseModel):
    model_config = ConfigDict(extra="forbid")
    column: str = Field(min_length=1, max_length=256)
    operator: Literal["is_null", "is_not_null"]


PreviewFilter = ComparisonFilter | NullFilter
preview_filters = TypeAdapter(Annotated[list[PreviewFilter], Field(max_length=20)])


# Types whose values an engine cannot turn into text.
_NOT_TEXT = re.compile(r"list|array|map|struct|row|\[\]|binary|blob|bytea|fixed", re.IGNORECASE)


def _quoted(column: str) -> str:
    return '"' + column.replace('"', '""') + '"'


def _mentions(find: str, columns: Mapping[str, str]) -> str:
    """A row that has the text in any column, in any case."""
    if "\x00" in find:
        raise ValueError("The text to find is not valid.")
    text = find.lower()
    for special in ("!", "%", "_"):
        text = text.replace(special, "!" + special)
    literal = "'%" + text.replace("'", "''") + "%'"
    readable = [name for name, kind in columns.items() if not _NOT_TEXT.search(kind)]
    if not readable:
        raise ValueError("The table has no column to look in.")
    return (
        "("
        + " OR ".join(
            f"LOWER(CAST({_quoted(name)} AS VARCHAR)) LIKE {literal} ESCAPE '!'"
            for name in readable
        )
        + ")"
    )


def preview_where(filters: list[PreviewFilter], columns: Mapping[str, str], find: str = "") -> str:
    predicates = []
    operators = {"eq": "=", "ne": "<>", "lt": "<", "lte": "<=", "gt": ">", "gte": ">="}
    for predicate in filters:
        if predicate.column not in columns or "\x00" in predicate.column:
            raise ValueError("Filter column is not in the selected table schema.")
        column = _quoted(predicate.column)
        if isinstance(predicate, NullFilter):
            expression = "IS NULL" if predicate.operator == "is_null" else "IS NOT NULL"
        else:
            value = predicate.value
            if isinstance(value, str):
                if len(value) > 2048 or "\x00" in value:
                    raise ValueError("Filter value exceeds the supported text budget.")
                literal = "'" + value.replace("'", "''") + "'"
            elif isinstance(value, bool):
                literal = "TRUE" if value else "FALSE"
            else:
                literal = str(value)
            expression = f"{operators[predicate.operator]} {literal}"
        predicates.append(f"{column} {expression}")
    if find:
        predicates.append(_mentions(find, columns))
    return " WHERE " + " AND ".join(predicates) if predicates else ""
