"""The tables that a stencil fills, and the rows that one workbook gives each of them.

A stencil fills one table with a row for each workbook, called what the stencil is
called, holding every single value. Each table, list or group of names and values
in the workbook gets a table of its own, ``<stencil>_<field>``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

import pyarrow as pa
from phlo.exceptions import PhloConfigError
from phlo_files import FilledTable
from stencilpy.inspection import Inspection
from stencilpy.schema import FieldDef, StencilSchema

from phlo_stencil.stencils import FOLDER, SUFFIX, schema_name

VERSION_COLUMN = "stencil_version"

_ARROW = {
    "str": pa.string(),
    "int": pa.int64(),
    "float": pa.float64(),
    "bool": pa.bool_(),
    "date": pa.date32(),
    "datetime": pa.timestamp("us"),
}

_PYTHON = {pa.int64(): int, pa.bool_(): bool, pa.date32(): date, pa.timestamp("us"): datetime}


@dataclass
class _Table:
    """A table that is being put together from every version of a stencil."""

    description: str
    columns: dict[str, pa.DataType] = field(default_factory=dict)


def snake_case(name: str) -> str:
    """Turn the name of a field or column into the name of a column in the store."""
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name.strip()).lower()
    clean = re.sub(r"[^a-z0-9]+", "_", words).strip("_")
    if not clean:
        raise PhloConfigError(message=f"{name!r} cannot name a column: it has no letters or digits")
    return clean if clean[0].isalpha() else f"n{clean}"


def stencil_name(schema: StencilSchema) -> str:
    """Return what a stencil and its first table are called, refusing what cannot name a table."""
    name = schema_name(schema)
    if name != snake_case(name):
        raise PhloConfigError(
            message=f"{FOLDER}/{name}{SUFFIX} cannot name a table",
            suggestions=[f"Call it {snake_case(name)}{SUFFIX}"],
        )
    return name


def tables_of(schema: StencilSchema) -> list[FilledTable]:
    """Return the tables that a stencil fills, with the columns of all of its versions."""
    name = stencil_name(schema)
    tables = {
        name: _Table(
            schema.description or f"One row for each {name} workbook.",
            {VERSION_COLUMN: pa.string()},
        )
    }
    fills: dict[str, str] = {}
    for version in schema.versions.values():
        for definition in version.fields.values():
            table, columns = _columns(name, definition)
            shape = fills.setdefault(snake_case(definition.name), table)
            if shape != table:
                raise PhloConfigError(
                    message=f"{name}: {definition.name} is one value in one version and "
                    "several in another",
                    suggestions=["Give the field another name in one of them"],
                )
            known = tables.setdefault(
                table, _Table(f"{definition.name} from each {name} workbook.")
            ).columns
            for column, kind in columns.items():
                if known.setdefault(column, kind) != kind:
                    raise PhloConfigError(
                        message=f"{name}: {column} of {table} is {_word(kind)} in one version "
                        f"and {_word(known[column])} in another",
                        suggestions=["Give it the same type in every version"],
                    )
    return [
        FilledTable(table, pa.schema(list(said.columns.items())), said.description)
        for table, said in tables.items()
    ]


def rows_of(inspection: Inspection) -> dict[str, list[dict[str, Any]]]:
    """Return the rows that one workbook gives each table."""
    name = stencil_name(inspection.schema)
    main: dict[str, Any] = {VERSION_COLUMN: inspection.version.version_key}
    rows: dict[str, list[dict[str, Any]]] = {name: [main]}
    for definition in inspection.fields.values():
        table, columns = _columns(name, definition)
        value = inspection.values.get(definition.name)
        if table == name:
            ((column, kind),) = columns.items()
            main[column] = _fit(value, kind)
        else:
            rows[table] = [
                {column: _fit(record.get(column), kind) for column, kind in columns.items()}
                for record in _records(definition, value)
            ]
    return rows


def marks_of(inspection: Inspection) -> dict[str, dict[str, tuple[str, str | None]]]:
    """Return what the stencil itself calls the columns of each table."""
    name = stencil_name(inspection.schema)
    marks: dict[str, dict[str, tuple[str, str | None]]] = {name: {}}
    for definition in inspection.fields.values():
        table, columns = _columns(name, definition)
        said = {snake_case(column): column for column in (definition.columns or {}).values()}
        marks.setdefault(table, {}).update(
            {column: (definition.name, said.get(column)) for column in columns}
        )
    return marks


def _columns(stencil: str, definition: FieldDef) -> tuple[str, dict[str, pa.DataType]]:
    """Return the table that a field goes into, and the columns it fills there."""
    column = snake_case(definition.name)
    table = f"{stencil}_{column}"
    where = f"{stencil}: {definition.name}"
    if definition.is_table:
        if not definition.columns:
            raise PhloConfigError(
                message=f"{where} does not name its columns",
                suggestions=["Name them in the stencil, so that every workbook fills the same"],
            )
        types: dict[str, pa.DataType] = {}
        said: dict[str, str] = {}
        for name in dict.fromkeys(definition.columns.values()):
            key = snake_case(name)
            if said.setdefault(key, name) != name:
                raise PhloConfigError(message=f"{where} has two columns called {key}")
            types[key] = _ARROW[definition.column_types.get(name, "str")]
        return table, types
    if definition.is_dict:
        return table, {"name": pa.string(), "value": pa.string()}
    if definition.is_list:
        return table, {"value": _ARROW[definition.resolved_type_str[5:-1]]}
    if definition.type_str is None or definition.type_str in _ARROW:
        return stencil, {column: _ARROW[definition.type_str or "str"]}
    raise PhloConfigError(
        message=f"{where} has the type {definition.type_str}, which phlo cannot load",
        suggestions=[f"Use one of {', '.join(_ARROW)}, a list of one, a table or dict[str, str]"],
    )


def _records(definition: FieldDef, value: Any) -> Iterable[Mapping[str, Any]]:
    if definition.is_dict:
        return [{"name": key, "value": item} for key, item in (value or {}).items()]
    if definition.is_list:
        return [{"value": item} for item in value or ()]
    return [
        {snake_case(name): item for name, item in record.items() if name in names}
        for names in [set((definition.columns or {}).values())]
        for record in value or ()
    ]


def _fit(value: Any, kind: pa.DataType) -> Any:
    """Return a value as its column holds it. Only text and computed values need a change."""
    if value is None or value == "":
        return None
    if pa.types.is_string(kind):
        if isinstance(value, bool):
            return str(value).lower()
        return value.isoformat() if isinstance(value, (date, datetime)) else str(value)
    # A computed value has whatever type its formula gave it.
    if pa.types.is_floating(kind):
        return float(value)
    if pa.types.is_integer(kind) and value == int(value):
        return int(value)
    if isinstance(value, _PYTHON[kind]):
        return value
    raise ValueError(f"{value!r} is not {_word(kind)}")


def column_words(schema: pa.Schema) -> list[tuple[str, str]]:
    """Return each column with its type as a stencil writes it."""
    return [(field.name, _word(field.type)) for field in schema]


def _word(kind: pa.DataType) -> str:
    return next(word for word, arrow in _ARROW.items() if arrow == kind)
