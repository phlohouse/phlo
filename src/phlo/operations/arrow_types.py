"""Fit Arrow columns to what a table store or database can hold, where no value changes."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress
from typing import Any

import pyarrow as pa


def _same_kind(staged: pa.DataType, wanted: pa.DataType) -> bool:
    """Whether two types write the same kind of value, only in another width."""

    def number(value: pa.DataType) -> bool:
        return pa.types.is_integer(value) or pa.types.is_floating(value)

    return (
        pa.types.is_null(staged)
        or (number(staged) and number(wanted))
        or (pa.types.is_decimal(staged) and pa.types.is_decimal(wanted))
        or (pa.types.is_timestamp(staged) and pa.types.is_timestamp(wanted))
        or (pa.types.is_time(staged) and pa.types.is_time(wanted))
    )


def differing_widths(
    staged: pa.Schema, wanted: pa.Schema, *, column_name: Callable[[str], str] = str
) -> dict[int, pa.DataType]:
    """Return, per position in ``staged``, the wanted type of each column in another width."""
    types: dict[str, Any] = {field.name: field.type for field in wanted}
    return {
        index: target
        for index, field in enumerate(staged)
        if (target := types.get(column_name(field.name))) is not None
        and field.type != target
        and _same_kind(field.type, target)
    }


def conform_table(
    table: pa.Table, wanted: pa.Schema, *, column_name: Callable[[str], str] = str
) -> pa.Table:
    """Cast the columns of ``table`` to the types ``wanted`` has for them.

    Only between widths of one kind (``int64`` to ``int32``, ``decimal(3, 2)`` to
    ``decimal(38, 9)``). A column with a value that does not fit stays as it is, so
    that the table store refuses it. ``column_name`` turns a staged name into the
    name of its column.
    """
    for index, target in differing_widths(table.schema, wanted, column_name=column_name).items():
        field = table.schema.field(index)
        with suppress(pa.ArrowInvalid, pa.ArrowNotImplementedError):
            table = table.set_column(
                index,
                pa.field(field.name, target, field.nullable),
                table.column(index).cast(target),
            )
    return table


def plain_columns(table: pa.Table) -> pa.Table:
    """Return ``table`` with its extension columns as the plain type they stand for.

    Sling and DuckDB write UUID and JSON columns to Parquet as such, and a table
    store or an export destination has no column type for them. A UUID becomes text.
    """
    for index, field in enumerate(table.schema):
        if not isinstance(field.type, pa.BaseExtensionType):
            continue
        column = table.column(index)
        if isinstance(field.type, pa.UuidType):
            values = [None if value is None else str(value) for value in column.to_pylist()]
            plain = pa.chunked_array([pa.array(values, pa.string())])
        else:
            plain = column.cast(field.type.storage_type)
        table = table.set_column(index, field.name, plain)
    return table
