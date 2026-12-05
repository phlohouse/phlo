"""Retention enforcement for Iceberg tables: age-based row delete and history expiry.

Backs the ``RetentionTableStore`` capability that the Iceberg table store
declares. Row counts come from a filtered scan (PyIceberg does not report
delete counts); history expiry goes through the guarded plan/execute contract
of ``IcebergResource.expire_snapshots`` and the ``maintenance_executor``
capability, never a hard-wired engine.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pyiceberg.exceptions import NoSuchTableError
from pyiceberg.schema import Schema
from pyiceberg.types import DateType, TimestampType, TimestamptzType

from phlo.capabilities import resolve_capability
from phlo.exceptions import PhloConfigError
from phlo_iceberg.catalog import get_catalog

DEFAULT_MAX_AFFECTED_OBJECTS = 100_000
DEFAULT_MAX_AFFECTED_BYTES = 1 << 40


def retention_predicate(schema: Schema, column: str, cutoff: datetime) -> str:
    """Return the Iceberg filter for rows of ``column`` before ``cutoff``.

    The literal is formatted for the column's own type (date, timestamp or
    timestamp with zone). Raises: PhloConfigError when the column is missing or
    is not a date or timestamp.
    """
    try:
        field_type = schema.find_field(column).field_type
    except ValueError as exc:
        raise PhloConfigError(
            message=f"retention column {column!r} is not in the table",
            suggestions=["Name an existing date or timestamp column"],
        ) from exc
    moment = cutoff.astimezone(UTC)
    if isinstance(field_type, TimestamptzType):
        literal = moment.isoformat(timespec="seconds")
    elif isinstance(field_type, TimestampType):
        literal = moment.replace(tzinfo=None).isoformat(timespec="seconds")
    elif isinstance(field_type, DateType):
        literal = moment.date().isoformat()
    else:
        raise PhloConfigError(
            message=f"retention column {column!r} is {field_type}, not a date or timestamp",
            suggestions=["Age rows by a date, timestamp or timestamptz column"],
        )
    return f"{column} < '{literal}'"


def _load(table_name: str, ref: str) -> Any:
    try:
        return get_catalog(ref=ref).load_table(table_name)
    except NoSuchTableError as exc:
        raise LookupError(f"table {table_name} does not exist yet") from exc


def count_rows_older_than(*, table_name: str, column: str, cutoff: datetime, ref: str) -> int:
    """Count rows with ``column`` before ``cutoff``; LookupError when the table is absent."""
    table = _load(table_name, ref)
    predicate = retention_predicate(table.schema(), column, cutoff)
    return int(table.scan(row_filter=predicate).count())


def delete_rows_older_than(
    *, table_name: str, column: str, cutoff: datetime, ref: str, delete: Any
) -> dict[str, int]:
    """Delete rows with ``column`` before ``cutoff`` and return ``rows_deleted``.

    ``delete`` is the resource's ``delete_rows`` so the mutation is recorded as
    evidence. PyIceberg does not report a count, so it is measured by the scan
    just before the delete.
    """
    table = _load(table_name, ref)
    predicate = retention_predicate(table.schema(), column, cutoff)
    matched = int(table.scan(row_filter=predicate).count())
    if matched:
        delete(table_name=table_name, predicate=predicate, override_ref=ref)
    return {"rows_deleted": matched}


def expire_history(
    resource: Any, *, table_name: str, older_than_hours: int, dry_run: bool, ref: str
) -> dict[str, Any]:
    """Plan, and unless ``dry_run`` execute, expiry of snapshots older than the window.

    Execution is bound to the plan that was just read (token and observed
    snapshot), so a table that changed in between is refused, not expired.
    """
    catalog = str(getattr(get_catalog(ref=ref), "name", "") or "iceberg")
    limits = {
        "max_affected_objects": DEFAULT_MAX_AFFECTED_OBJECTS,
        "max_affected_bytes": DEFAULT_MAX_AFFECTED_BYTES,
    }
    common: dict[str, Any] = {
        "table_name": table_name,
        "override_ref": ref,
        "catalog": catalog,
        "retention_hours": older_than_hours,
        "retain_last": 1,
        # The window is the user's explicit retention choice; below the safe
        # floor it is warned about, not refused.
        "allow_below_safe_floor": True,
        **limits,
    }
    plan = resource.expire_snapshots(dry_run=True, **common)
    planned = plan.get("planned") or {}
    candidates = len(planned.get("candidate_snapshots") or [])
    if plan.get("status") in ("blocked", "failed"):
        failure = plan.get("failure") or {}
        return {
            "status": str(plan.get("status")),
            "snapshots_expired": 0,
            "detail": failure.get("message"),
        }
    if dry_run or not candidates:
        return {
            "status": "noop" if not candidates else "planned",
            "snapshots_expired": candidates,
        }
    executor = resolve_capability("maintenance_executor")
    if executor is None:
        return {
            "status": "blocked",
            "snapshots_expired": 0,
            "detail": "no maintenance_executor capability is installed to run snapshot expiry",
        }
    result = resource.expire_snapshots(
        dry_run=False,
        expected_snapshot_id=planned.get("before_snapshot_id"),
        confirmation_token=plan.get("plan_token"),
        executor=executor.provider.for_ref(ref),
        **common,
    )
    status = str(result.get("status"))
    failure = result.get("failure") or {}
    return {
        "status": status,
        "snapshots_expired": candidates if status == "succeeded" else 0,
        "detail": failure.get("message"),
    }
