"""Retention enforcement for Iceberg tables: age-based row delete and history expiry.

Backs the ``RetentionTableStore`` capability that the Iceberg table store
declares. Row counts come from a filtered scan (PyIceberg does not report
delete counts); history expiry goes through the guarded plan/execute contracts
of ``IcebergResource.expire_snapshots`` (with the ``maintenance_executor``
capability) and ``IcebergResource.cleanup_orphan_files`` (live files proved
through the catalogue capability), never a hard-wired engine or catalogue.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from phlo.capabilities import resolve_capability
from phlo.exceptions import PhloConfigError
from pyiceberg.exceptions import NoSuchTableError
from pyiceberg.types import DateType, TimestampType, TimestamptzType

from phlo_iceberg.catalog import get_catalog

if TYPE_CHECKING:
    from collections.abc import Callable

    from pyiceberg.schema import Schema

# A writer that commits between the plan and its execution makes the plan stale;
# it is then made again, this many times in all.
_ATTEMPTS = 5
_STALE = frozenset(
    {"plan_token_invalid", "concurrent_change_detected", "provider_precondition_failed"}
)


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
    """Plan, and unless ``dry_run`` execute, expiry of history older than the window.

    Two steps, each bound to the plan it just read (token and observed
    snapshot), so a table that changed in between is refused, not touched:
    snapshots older than the window leave the table metadata, then files no
    live metadata reaches any more are deleted. A catalogue that keeps history
    outside the metadata (one snapshot per commit, as Nessie does) only needs
    the second step, which asks the catalogue which states are still live.
    """
    catalog = str(getattr(get_catalog(ref=ref), "name", "") or "iceberg")
    common: dict[str, Any] = {
        "table_name": table_name,
        "override_ref": ref,
        "catalog": catalog,
        "retention_hours": older_than_hours,
    }
    snapshots = _until_not_stale(
        lambda: _expire_snapshots(resource, common=common, dry_run=dry_run, ref=ref)
    )
    # File cleanup re-plans from the table's fresh state, so it is safe (and
    # still frees storage) even when snapshot expiry was blocked or failed.
    files = _until_not_stale(
        lambda: _remove_unreferenced_files(resource, common=common, dry_run=dry_run)
    )
    statuses = {snapshots["status"], files["status"]}
    status = next(
        (s for s in ("failed", "blocked", "succeeded", "planned") if s in statuses), "noop"
    )
    # The files of snapshots that are still there count as in use, so before the
    # snapshots go, nobody can tell from this plan what goes with them.
    unknown = dry_run and snapshots["snapshots_expired"]
    return {
        "status": status,
        "snapshots_expired": snapshots["snapshots_expired"],
        "files_removed": files["files_removed"],
        "bytes_removed": None if unknown else files.get("bytes_removed"),
        "detail": "; ".join(d for d in (snapshots.get("detail"), files.get("detail")) if d) or None,
    }


def _until_not_stale(step: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    """Run a step again, from a new plan, while other writers make its plan stale."""
    result = step()
    for _ in range(_ATTEMPTS - 1):
        if result.get("code") not in _STALE:
            break
        result = step()
    return result


def _limits_of(planned: dict[str, Any]) -> dict[str, int]:
    """The plan's own size as its limits: the window decides how much goes, not a number."""
    return {
        "max_affected_objects": int(planned.get("affected_objects") or 0),
        "max_affected_bytes": int(planned.get("affected_bytes") or 0),
    }


def _blocked_or_failed(result: dict[str, Any], **counts: int) -> dict[str, Any] | None:
    if result.get("status") not in ("blocked", "failed"):
        return None
    failure = result.get("failure") or {}
    return {"status": str(result.get("status")), **counts, "detail": failure.get("message")}


def _expire_snapshots(
    resource: Any, *, common: dict[str, Any], dry_run: bool, ref: str
) -> dict[str, Any]:
    """Remove snapshots older than the window from the table metadata."""
    plan = resource.expire_snapshots(dry_run=True, retain_last=1, **common)
    planned = plan.get("planned") or {}
    candidates = len(planned.get("candidate_snapshots") or [])
    if refused := _blocked_or_failed(plan, snapshots_expired=0):
        return refused
    if dry_run or not candidates:
        return {"status": "noop" if not candidates else "planned", "snapshots_expired": candidates}
    executor = resolve_capability("maintenance_executor")
    if executor is None:
        return {
            "status": "blocked",
            "snapshots_expired": 0,
            "detail": "no maintenance_executor capability is installed to run snapshot expiry",
        }
    result = resource.expire_snapshots(
        dry_run=False,
        retain_last=1,
        expected_snapshot_id=planned.get("before_snapshot_id"),
        confirmation_token=plan.get("plan_token"),
        **_limits_of(planned),
        executor=executor.provider.for_ref(ref),
        **common,
    )
    status = str(result.get("status"))
    failure = result.get("failure") or {}
    return {
        "status": status,
        "snapshots_expired": candidates if status == "succeeded" else 0,
        "detail": failure.get("message"),
        "code": failure.get("code"),
    }


def _remove_unreferenced_files(
    resource: Any, *, common: dict[str, Any], dry_run: bool
) -> dict[str, Any]:
    """Delete files older than the window that no live table state reaches."""
    plan = resource.cleanup_orphan_files(dry_run=True, **common)
    if refused := _blocked_or_failed(plan, files_removed=0):
        return refused
    planned = plan.get("planned") or {}
    candidates = len(planned.get("candidate_files") or [])
    if dry_run or not candidates:
        return {
            "status": "noop" if not candidates else "planned",
            "files_removed": candidates,
            "bytes_removed": planned.get("affected_bytes"),
        }
    result = resource.cleanup_orphan_files(
        dry_run=False,
        expected_snapshot_id=planned.get("before_snapshot_id"),
        confirmation_token=plan.get("plan_token"),
        **_limits_of(planned),
        **common,
    )
    affected = result.get("affected") or {}
    failure = result.get("failure") or {}
    return {
        "status": str(result.get("status")),
        "files_removed": int(affected.get("deleted_files") or 0),
        "bytes_removed": planned.get("affected_bytes")
        if result.get("status") == "succeeded"
        else None,
        "detail": failure.get("message"),
        "code": failure.get("code"),
    }
