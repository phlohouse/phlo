"""Plan-bound maintenance through table stores and optional engine executors.

The table store owns metadata, revision guards and retention revalidation; an
engine executor is only its submission boundary. HTTP and CLI share this
binding and dispatch, while keeping authorization and presentation outside.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from phlo.application.discovery import discover_capabilities
from phlo.capabilities.maintenance import SAFE_MIN_RETENTION_HOURS
from phlo.capabilities.resolver import ResolutionResult, resolve_capability
from phlo.operations.journal import (
    OperationJournalEntry,
    OperationJournalStore,
    execute_maintenance,
    maintenance_operation_id,
    maintenance_plan_token,
)


class MaintenanceError(ValueError):
    """A maintenance request cannot be bound or dispatched safely."""

    def __init__(self, code: str, *identifiers: str) -> None:
        self.code = code
        self.identifiers = identifiers
        super().__init__(f"{code}: {', '.join(identifiers)}")


#: How long a maintenance plan may be applied after it was made (ADR 0049:
#: plans expire and stale plans are rejected). Re-plan after it lapses.
MAINTENANCE_PLAN_TTL = timedelta(hours=1)


def _now() -> datetime:
    return datetime.now(UTC)


def maintenance_plan_digest(plan: Mapping[str, Any]) -> str:
    """Digest of every plan field but the token itself.

    The confirmation token is this digest, so editing any part of a saved plan,
    its expiry included, makes the token stop matching.
    """
    body = {key: value for key, value in plan.items() if key != "plan_token"}
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def maintenance_store() -> ResolutionResult:
    """Resolve the project's table store, if it plans maintenance; also used for inventory."""
    discover_capabilities()
    resolution = resolve_capability("table_store")
    if resolution is None:
        raise MaintenanceError(
            "maintenance_store_unavailable",
            "no table store is selected; install one, or name one of several under "
            "capabilities.defaults in phlo.yaml",
        )
    support = getattr(resolution.provider, "support", None)
    if not getattr(support, "supports_planned_maintenance", False):
        raise MaintenanceError(
            "maintenance_store_unsupported",
            f"the {resolution.name} table store does not plan maintenance",
        )
    return resolution


# Plan-bound deletions that share the retention window, limits and token fence.
_RETENTION_OPERATIONS = frozenset({"snapshot_expiry", "orphan_cleanup"})
_STORE_OPERATION_NAMES = {
    "expire_snapshots": "snapshot_expiry",
    "cleanup_orphan_files": "orphan_cleanup",
}


def _store_method(operation: str) -> tuple[str, Any]:
    """The name of the maintenance store, and its method for ``operation``."""
    methods = {
        "compact": "compact",
        "snapshot_expiry": "expire_snapshots",
        "orphan_cleanup": "cleanup_orphan_files",
    }
    if operation not in methods:
        raise MaintenanceError("unknown_maintenance_operation", operation)
    store = maintenance_store()
    method = getattr(store.provider, methods[operation], None)
    if not callable(method):
        raise MaintenanceError("maintenance_store_unsupported", operation)
    return store.name, method


def plan_maintenance(
    *,
    operation: str,
    table: str,
    ref: str = "main",
    catalog: str | None = None,
    retention_hours: int = SAFE_MIN_RETENTION_HOURS,
    retain_last: int = 5,
    max_affected_objects: int = 1_000,
    max_affected_bytes: int = 1 << 30,
) -> dict[str, Any]:
    """Read a provider plan with shared defaults; never resolve an executor.

    ``catalog`` is recorded in the plan; it defaults to the table store's name.
    """
    store_name, method = _store_method(operation)
    kwargs: dict[str, Any] = {"table_name": table, "override_ref": ref, "dry_run": True}
    if operation in _RETENTION_OPERATIONS:
        kwargs.update(
            catalog=catalog or store_name,
            retention_hours=retention_hours,
            max_affected_objects=max_affected_objects,
            max_affected_bytes=max_affected_bytes,
        )
    if operation == "snapshot_expiry":
        kwargs["retain_last"] = retain_last
    try:
        result = method(**kwargs)
    except ValueError as exc:
        # Providers reject planning inputs with ValueError, including the
        # MaintenancePreconditionError subtype. Result conversion is separate.
        raise MaintenanceError("invalid_maintenance_input", operation, str(exc)) from exc
    plan = result.to_dict() if hasattr(result, "to_dict") else dict(result)
    # The store's own guard (a retention plan token or the compaction revision)
    # stays in the plan for apply; the confirmation token becomes a digest of
    # the whole plan, which also binds its expiry.
    provider_token = maintenance_plan_token(plan)
    if not provider_token:
        return plan
    planned_at = _now()
    plan["provider_token"] = provider_token
    plan["planned_at"] = planned_at.isoformat()
    plan["expires_at"] = (planned_at + MAINTENANCE_PLAN_TTL).isoformat()
    plan["plan_token"] = maintenance_plan_digest(plan)
    return plan


@dataclass(frozen=True)
class MaintenancePlan:
    """An exact confirmed target and the provider parameters used to plan it."""

    operation: str
    table: str
    ref: str
    plan_token: str
    provider_token: str
    before_revision: str | int | None
    planned: Mapping[str, Any]

    @classmethod
    def from_dict(
        cls,
        data: Mapping[str, Any],
        *,
        confirmation_token: str | None,
        table: str | None = None,
        ref: str | None = None,
    ) -> MaintenancePlan:
        """Bind without discovery or I/O; request targets may confirm, not redirect."""
        operation = str(data.get("operation", ""))
        operation = _STORE_OPERATION_NAMES.get(operation, operation)
        if operation not in {"compact", *_RETENTION_OPERATIONS}:
            raise MaintenanceError("unknown_maintenance_operation", operation)
        bound_table = str(data.get("table_name") or "")
        bound_ref = str(data.get("ref") or "main")
        if not bound_table:
            raise MaintenanceError("missing_field", "table")
        if table is not None and table != bound_table:
            raise MaintenanceError("table_mismatch", table, bound_table)
        if ref is not None and ref != bound_ref:
            raise MaintenanceError("ref_mismatch", ref, bound_ref)
        token = maintenance_plan_digest(data)
        if not confirmation_token or confirmation_token != token or data.get("plan_token") != token:
            raise MaintenanceError("token_mismatch", token)
        expires_at = data.get("expires_at")
        try:
            expiry = datetime.fromisoformat(str(expires_at))
        except ValueError:
            expiry = None
        if expiry is None or expiry.tzinfo is None:
            raise MaintenanceError("plan_expired", "plan has no expiry; plan again")
        if _now() >= expiry:
            raise MaintenanceError(
                "plan_expired", f"plan expired at {expiry.isoformat()}; plan again"
            )
        provider_token = str(data.get("provider_token") or "")
        if not provider_token:
            raise MaintenanceError("invalid_plan", "missing provider_token")
        planned = data.get("planned") or {}
        if not isinstance(planned, Mapping):
            raise MaintenanceError("invalid_plan", "planned must be an object")
        revision = data.get("before_revision")
        if revision is None:
            revision = planned.get("before_snapshot_id")
        if operation == "compact" and revision is None:
            raise MaintenanceError("invalid_plan", "missing before_revision")
        return cls(
            operation, bound_table, bound_ref, token, provider_token, revision, dict(planned)
        )

    @property
    def operation_id(self) -> str:
        """Use the same journal identity regardless of the calling adapter."""
        return maintenance_operation_id(self.operation, self.table, self.ref, self.plan_token)

    def apply(self, journal: OperationJournalStore, *, subject: str) -> OperationJournalEntry:
        """Replay plan parameters through the table-store guards and durable lifecycle."""
        _, method = _store_method(self.operation)
        resolution = resolve_capability("maintenance_executor")
        kwargs: dict[str, Any] = {
            "table_name": self.table,
            "override_ref": self.ref,
            "dry_run": False,
        }
        # The table store deletes confirmed orphan files itself; only engine
        # submissions (compaction, snapshot expiry) go through an executor.
        if resolution is not None and self.operation != "orphan_cleanup":
            kwargs["executor"] = resolution.provider.for_ref(self.ref)
        if self.operation == "compact":
            kwargs["expected_revision"] = self.before_revision
        else:
            kwargs.update(
                expected_snapshot_id=self.before_revision,
                confirmation_token=self.provider_token,
                retention_hours=self.planned.get("retention_hours", SAFE_MIN_RETENTION_HOURS),
                catalog=self.planned.get("catalog"),
                max_affected_objects=self.planned.get("max_affected_objects"),
                max_affected_bytes=self.planned.get("max_affected_bytes"),
            )
            if self.operation == "snapshot_expiry":
                kwargs["retain_last"] = self.planned.get("retain_last", 5)
        return execute_maintenance(
            journal,
            operation=self.operation,
            table=self.table,
            ref=self.ref,
            plan_token=self.plan_token,
            subject=subject,
            execute=lambda operation_id: method(**kwargs, operation_id=operation_id),
        )
