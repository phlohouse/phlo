"""Compare what two table stores hold for one table, from their Parquet exports.

Equal row counts do not show that the values arrived. Each column is summed up
as its number of nulls, its smallest and largest value and, for numbers, its
total; two exports of the same rows agree on all of them whatever order or file
layout each store uses. Types are compared by value, because stores may keep a
timestamp in another unit or an integer in another width.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo.capabilities.interfaces import TableExport

_PARTS = {
    "nulls": "the number of empty values",
    "smallest": "the lowest value",
    "largest": "the highest value",
    "total": "the total",
}


@dataclass(frozen=True, slots=True)
class ColumnSummary:
    """What one column holds, whatever order its rows are in."""

    nulls: int
    smallest: Any = None
    largest: Any = None
    total: Any = None


def summarise_export(export: TableExport) -> dict[str, ColumnSummary]:
    """Summarise every column of an exported table."""
    import pyarrow.dataset as ds

    summaries: dict[str, ColumnSummary] = {}
    if not export.files:
        return {name: ColumnSummary(nulls=0) for name in export.schema.names}
    dataset = ds.dataset([str(path) for path in export.files], format="parquet")
    for name in dataset.schema.names:
        nulls, low, high, total = 0, None, None, None
        for batch in dataset.to_batches(columns=[name]):
            column = batch.column(0)
            nulls += column.null_count
            part_low, part_high, part_total = _extent(column)
            if part_low is not None:
                low = part_low if low is None else min(low, part_low)
                high = part_high if high is None else max(high, part_high)
            if part_total is not None:
                total = part_total if total is None else total + part_total
        summaries[name] = ColumnSummary(nulls, low, high, total)
    return summaries


def differences(source: dict[str, ColumnSummary], target: dict[str, ColumnSummary]) -> list[str]:
    """Say in words where two summaries disagree; empty when they match."""
    found = [f"{name}: missing" for name in source if name not in target]
    found += [f"{name}: not in the source" for name in target if name not in source]
    for name, expected in source.items():
        actual = target.get(name)
        if actual is None:
            continue
        # The values themselves may be private, so they are not repeated.
        for part, what in _PARTS.items():
            if not _same(getattr(expected, part), getattr(actual, part)):
                found.append(f"{name}: {what} differs")
                break
    return found


def _extent(column: Any) -> tuple[Any, Any, Any]:
    """The smallest and largest value, and a number's total."""
    import pyarrow as pa
    import pyarrow.compute as pc

    kind = column.type
    if pa.types.is_boolean(kind):
        column, kind = pc.cast(column, pa.int64()), pa.int64()
    number = pa.types.is_integer(kind) or pa.types.is_floating(kind) or pa.types.is_decimal(kind)
    ordered = number or pa.types.is_temporal(kind) or _is_text(kind)
    if not ordered or pa.types.is_duration(kind) or pa.types.is_interval(kind):
        # Nested and binary values have no order here; their nulls are compared.
        return None, None, None
    if pa.types.is_timestamp(kind) and kind.unit == "ns":
        column = pc.cast(column, pa.timestamp("us", tz=kind.tz), safe=False)
    extent = pc.call_function("min_max", [column]).as_py()
    total = _total(column, kind) if number else None
    return _comparable(extent["min"]), _comparable(extent["max"]), total


def _total(column: Any, kind: Any) -> Any:
    import pyarrow as pa
    import pyarrow.compute as pc

    if pa.types.is_floating(kind):
        return pc.call_function("sum", [column]).as_py()
    # A decimal total cannot overflow, as a 64-bit one of large keys can.
    exact = pc.cast(column, pa.decimal256(76, kind.scale if pa.types.is_decimal(kind) else 0))
    return pc.call_function("sum", [exact]).as_py()


def _is_text(kind: Any) -> bool:
    import pyarrow as pa

    return bool(pa.types.is_string(kind) or pa.types.is_large_string(kind))


def _comparable(value: Any) -> Any:
    if isinstance(value, datetime):
        # Stores differ in whether a UTC time carries its zone.
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    if isinstance(value, float) and math.isnan(value):
        return None
    return value


def _same(before: Any, after: Any) -> bool:
    numbers = (int, float, Decimal)
    if isinstance(before, float) or isinstance(after, float):
        if not isinstance(before, numbers) or not isinstance(after, numbers):
            return before is after
        # Adding the same floats in another order differs in the last digits.
        both_nan = math.isnan(before) and math.isnan(after)
        return both_nan or math.isclose(float(before), float(after), rel_tol=1e-9, abs_tol=1e-9)
    return bool(before == after)
