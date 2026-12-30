"""Fit Arrow columns to what a table store or database can hold, where no value changes."""

from __future__ import annotations

from contextlib import suppress
from typing import TYPE_CHECKING, Any

import pyarrow as pa
import pyarrow.compute as pc

if TYPE_CHECKING:
    from collections.abc import Callable

# The column for a ``Decimal`` field that sets no size, which is also what a loader stages.
DEFAULT_DECIMAL = pa.decimal128(38, 9)
# Pandera's precision and scale for such a field.
_UNSET_DECIMAL = (28, 0)
# A float is the nearest one of its width to a decimal, so a tiny difference from
# the decimal it is stored as is that rounding, and not a digit that gets lost.
_FLOAT_NOISE = 5e-10
_RELATIVE_FLOAT_NOISE = {16: 1e-3, 32: 1.2e-7, 64: 1e-15}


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


def declared_decimal(dtype: object) -> pa.DataType:
    """The type of a ``Decimal`` column, with the precision and scale that its field sets.

    ``dtype`` is the data type of the column in a Pandera schema.
    """
    size = (getattr(dtype, "precision", None), getattr(dtype, "scale", None))
    if None in size or size == _UNSET_DECIMAL:
        return DEFAULT_DECIMAL
    return pa.decimal128(*size)


def is_number(value: pa.DataType) -> bool:
    """Whether :func:`to_decimal` takes the type."""
    return pa.types.is_integer(value) or pa.types.is_floating(value) or pa.types.is_decimal(value)


def to_decimal(column: pa.ChunkedArray, target: pa.DataType) -> pa.ChunkedArray:
    """Convert numbers to the decimal type ``target``.

    Raises ``pyarrow.ArrowInvalid`` for a value that ``target`` cannot hold with every digit.
    """
    if pa.types.is_decimal(column.type):
        return column.cast(target, safe=True)
    if not pa.types.is_floating(column.type):
        # Arrow asks for room for the widest integer, so go through a wide decimal.
        return column.cast(pa.decimal256(76, target.scale)).cast(target, safe=True)
    noise = _RELATIVE_FLOAT_NOISE[column.type.bit_width]
    column = column.cast(pa.float64())
    stored = column.cast(target)
    error = _compute("abs", _compute("subtract", stored.cast(pa.float64()), column))
    allowed = _compute("add", _compute("multiply", _compute("abs", column), noise), _FLOAT_NOISE)
    lost = column.filter(_compute("greater", error, allowed))
    if len(lost):
        raise pa.ArrowInvalid(f"{lost[0]} does not fit {target} without losing digits")
    return stored


def exact_decimals(table: pa.Table, wanted: pa.Schema, *, table_name: str) -> pa.Table:
    """Convert numbers to the decimal columns that ``wanted`` has for them.

    For a table store that would round them. Raises ValueError for a value that does not fit.
    """
    for index, field in enumerate(table.schema):
        position = wanted.get_field_index(field.name)
        if position < 0 or not pa.types.is_decimal(target := wanted.field(position).type):
            continue
        if field.type == target or not is_number(field.type):
            continue
        try:
            column = to_decimal(table.column(index), target)
        except pa.ArrowInvalid as exc:
            raise ValueError(f"Unsafe cast for {table_name}.{field.name}: {exc}") from exc
        table = table.set_column(index, pa.field(field.name, target, field.nullable), column)
    return table


def _compute(function: str, *arguments: object) -> pa.ChunkedArray:
    return pc.call_function(function, list(arguments))
