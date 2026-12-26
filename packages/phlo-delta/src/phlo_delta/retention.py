"""Retention enforcement for Delta tables: age-based row delete and history expiry.

Backs the ``RetentionTableStore`` capability that the Delta table store
declares. Counting and deleting share one predicate, formatted for the
column's own type, so a dry run counts exactly what a real run deletes.
History expiry is a Delta vacuum: data files that only older versions still
reference are removed, so deleted rows stop being readable by time travel.
"""

from __future__ import annotations

import importlib
from datetime import UTC, datetime, timedelta
from typing import Any

import pyarrow as pa
from phlo.exceptions import PhloConfigError

from phlo_delta.settings import get_settings
from phlo_delta.tables import (
    _load_deltalake,
    _resolve_table_uri,
    quote_identifier,
    retry_conflicts,
)


def _literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def retention_predicate(schema: pa.Schema, column: str, cutoff: datetime) -> str:
    """Return the Delta SQL filter for rows of ``column`` before ``cutoff``.

    Raises: PhloConfigError when the column is missing or is not a date,
    timestamp or ISO-8601 date string; ValueError for a naive cutoff.
    """
    if cutoff.tzinfo is None:
        raise ValueError("Retention cutoff must be timezone-aware")
    if column not in schema.names:
        raise PhloConfigError(
            message=f"retention column {column!r} is not in the table",
            suggestions=["Name an existing date or timestamp column"],
        )
    column_type = schema.field(column).type
    moment = cutoff.astimezone(UTC)
    if pa.types.is_timestamp(column_type):
        literal = moment.isoformat() if column_type.tz else moment.replace(tzinfo=None).isoformat()
    elif pa.types.is_date(column_type):
        literal = moment.date().isoformat()
    elif pa.types.is_string(column_type) or pa.types.is_large_string(column_type):
        # ISO-8601 text sorts chronologically (for example _phlo_partition_date).
        literal = moment.date().isoformat()
    else:
        raise PhloConfigError(
            message=f"retention column {column!r} is {column_type}, not a date or timestamp",
            suggestions=["Age rows by a date, timestamp or ISO date string column"],
        )
    return f"{quote_identifier(column)} < {_literal(literal)}"


def _open(table_name: str) -> Any:
    delta_table_cls, _ = _load_deltalake()
    uri = _resolve_table_uri(table_name)
    options = get_settings().get_storage_options()
    try:
        return delta_table_cls(uri, storage_options=options)
    except Exception as exc:
        if type(exc).__name__ == "TableNotFoundError":
            raise LookupError(f"table {table_name} does not exist yet") from exc
        raise


def _schema(table: Any) -> pa.Schema:
    return table.to_pyarrow_dataset().schema


def _count(table: Any, predicate: str) -> int:
    query_builder = importlib.import_module("deltalake").QueryBuilder
    result = (
        query_builder()
        .register("retained", table)
        .execute(f"SELECT count(*) AS matched FROM retained WHERE {predicate}")
        .read_all()
    )
    return int(pa.table(result).column("matched")[0].as_py())


def _older_than(table: Any, table_name: str, column: str, cutoff: datetime) -> str:
    """The filter for the old rows; refuses text that does not sort by age."""
    schema = _schema(table)
    predicate = retention_predicate(schema, column, cutoff)
    column_type = schema.field(column).type
    if pa.types.is_string(column_type) or pa.types.is_large_string(column_type):
        ident = quote_identifier(column)
        others = _count(
            table,
            f"{ident} IS NOT NULL AND NOT regexp_like({ident}, '^[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}')",
        )
        if others:
            raise PhloConfigError(
                message=f"{table_name}.{column} has {others} value(s) that do not start with a "
                "date such as 2026-12-01, so phlo cannot tell which rows are old. "
                "Nothing was deleted.",
                suggestions=[
                    "Age rows by a date or timestamp column, or write the text as 2026-12-01"
                ],
            )
    return predicate


def count_rows_older_than(*, table_name: str, column: str, cutoff: datetime) -> int:
    """Count rows with ``column`` before ``cutoff``; LookupError when the table is absent."""
    table = _open(table_name)
    return _count(table, _older_than(table, table_name, column, cutoff))


def delete_rows_older_than(*, table_name: str, column: str, cutoff: datetime) -> dict[str, int]:
    """Delete rows with ``column`` before ``cutoff`` and return ``rows_deleted``."""

    def delete() -> dict[str, Any]:
        table = _open(table_name)
        return table.delete(_older_than(table, table_name, column, cutoff))

    metrics = retry_conflicts(delete)
    return {"rows_deleted": int(metrics.get("num_deleted_rows") or 0)}


def expire_history(*, table_name: str, older_than_hours: int, dry_run: bool) -> dict[str, Any]:
    """Vacuum data files that only versions older than the window still reference.

    ``snapshots_expired`` counts the table versions older than the window that
    lose their unique files; the current version is never affected.
    """
    if older_than_hours < 0:
        raise PhloConfigError("older_than_hours must be non-negative")
    table = _open(table_name)
    window_start = datetime.now(UTC) - timedelta(hours=older_than_hours)
    current = table.version()
    old_versions = [
        entry
        for entry in table.history()
        if entry.get("version") != current
        and not str(entry.get("operation") or "").startswith("VACUUM")
        and datetime.fromtimestamp(int(entry.get("timestamp") or 0) / 1000, UTC) < window_start
    ]
    files = table.vacuum(
        retention_hours=older_than_hours,
        dry_run=dry_run,
        enforce_retention_duration=False,
    )
    if not files:
        return {"status": "noop", "snapshots_expired": 0}
    return {
        "status": "planned" if dry_run else "succeeded",
        "snapshots_expired": len(old_versions),
        "detail": f"{len(files)} data file(s) {'would be ' if dry_run else ''}removed by vacuum",
    }
