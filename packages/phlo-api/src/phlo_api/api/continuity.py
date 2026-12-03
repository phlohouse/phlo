"""Guarded continuity action API.

HTTP projection of the plan-first maintenance contract. Whole-lakehouse
backup and restore drive the container engine and live in the CLI
(`phlo backup`, `phlo restore`); they are not exposed over HTTP. Every endpoint maps 1:1 to exactly one landed core service; this adapter adds
no provider behavior, invokes no CLI process, and never widens the provider
deletion/restore boundary.

The vocabulary is explain > confirm > act > verify:

- ``GET  /operations`` — read-only inventory of the supported operations, one
  per landed family. Destructive orphan deletion is listed as explicitly
  unsupported: no bounded deletion set exists.
- ``POST /plan`` — read-only, mutation-free dry-run planning that returns an
  immutable, target-bound plan (deterministic token for identical inputs).
- ``POST /apply`` — one guarded apply endpoint: authenticated, authorized,
  confirmed, bounded to the landed operation allow-list, audited, and
  durable-idempotent through the operation journal before any provider
  invocation.
- ``GET  /verifications/{operation_id}`` — canonical verification lookup of
  the durable journal entry; restart-safe. An unknown post-submission outcome
  is reported as such and blocks new-key replay.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from phlo.config.process import get_process_settings
from phlo.operations.journal import (
    OperationJournal,
    OperationJournalError,
    OperationJournalStore,
    maintenance_operation_id,
    maintenance_plan_token,
)
from phlo.operations.journal_store import FileOperationJournalStore
from phlo.operations.maintenance import MaintenanceError, MaintenancePlan, plan_maintenance
from pydantic import BaseModel

from phlo_api.api.operation_controls import (
    IdempotencyConflict,
    MutationDeferred,
    audit_operation,
    enforce_rate_limit,
    idempotency_key_target,
    replay_or_execute,
    require_scope,
    shared_operation_controls,
)

router = APIRouter(tags=["continuity"])

JOURNAL_DIR_ENV = "PHLO_OPERATIONS_JOURNAL_DIR"

# The bounded, one-to-one operation surface. Each entry wraps exactly one
# landed core service; nothing here may invoke providers directly.
_PLAN_OPERATIONS = ("maintenance.plan",)
_APPLY_OPERATIONS = ("maintenance.apply",)
_MAINTENANCE_OPERATIONS = ("compact", "snapshot_expiry")

# Destructive orphan deletion stays unsupported: no bounded deletion set
# exists, so it is never claimed, planned, or applied through any surface.
_UNSUPPORTED_OPERATIONS = (
    {
        "operation": "orphan_delete",
        "family": "maintenance",
        "reason": "no bounded deletion set exists; destructive orphan deletion is unsupported",
    },
)

_INVENTORY_OPERATIONS = (
    {
        "operation": "maintenance.plan",
        "family": "maintenance",
        "surface": "plan",
        "requires_confirmation": False,
        "description": "Deterministic, mutation-free maintenance plan for one table.",
    },
    {
        "operation": "maintenance.apply",
        "family": "maintenance",
        "surface": "apply",
        "requires_confirmation": True,
        "description": "Apply an exact, still-current maintenance plan (authorized, journaled).",
    },
)


class ContinuityPlanRequest(BaseModel):
    """Dry-run planning request for one plan-bearing continuity operation."""

    operation: str
    maintenance_operation: str | None = None
    table: str | None = None
    ref: str = "main"
    catalog: str | None = None
    retention_hours: int | None = None
    retain_last: int | None = None
    max_affected_objects: int | None = None
    max_affected_bytes: int | None = None


class ContinuityApplyRequest(BaseModel):
    """Guarded apply request for one continuity operation."""

    operation: str
    confirmation_token: str | None = None
    idempotency_key: str | None = None
    plan: dict[str, Any] | None = None
    table: str | None = None
    # The plan names its ref; a request ref only confirms it and never retargets.
    ref: str | None = None


# --- shared guards ----------------------------------------------------------


def durable_operation_journal() -> OperationJournalStore:
    """Resolve the configured durable journal; fail closed when none is present.

    An authorized mutation must never silently fall back to an ephemeral
    in-memory journal, or the exactly-once contract disappears with the
    process. Shared API controls own the journal in PostgreSQL when configured.
    Local mode uses the CLI's file journal; do not run file-backed CLI operations
    concurrently with shared-store API operations on the same target.
    """
    shared = shared_operation_controls()
    if shared is not None:
        return shared
    directory = get_process_settings().phlo_operations_journal_dir
    if not directory:
        raise HTTPException(
            status_code=503,
            detail={
                "error": "journal_unconfigured",
                "reason": "durable operation journal not configured",
            },
        )
    return FileOperationJournalStore(directory)


def _error(status_code: int, code: str, identifiers: tuple[str, ...] = ()) -> HTTPException:
    return HTTPException(
        status_code=status_code, detail={"error": code, "identifiers": list(identifiers)}
    )


_CONFLICT_CODES = frozenset(
    {
        "conflicting_claim",
        "unknown_outcome_blocks_replay",
        "unknown_operation",
        "operation_in_progress",
        "binding_mismatch",
        "claim_expired",
        "invalid_transition",
    }
)


def _continuity_error(exc: OperationJournalError) -> HTTPException:
    """Map a stable core contract violation onto an HTTP status, pre-invocation."""
    if exc.code in _CONFLICT_CODES:
        return _error(409, exc.code, exc.identifiers)
    return _error(400, exc.code, exc.identifiers)


def _reject_unsupported(operation: str) -> HTTPException:
    if operation == "orphan_delete":
        return _error(400, "orphan_delete_unsupported", (operation,))
    return _error(400, "unsupported_operation", (operation,))


# --- inventory --------------------------------------------------------------


@router.get("/operations")
def list_continuity_operations(http_request: Request) -> dict[str, Any]:
    """List the supported continuity operations, one per landed family (read-only)."""
    require_scope(http_request, "lakehouse:read")
    return {
        "operations": list(_INVENTORY_OPERATIONS),
        "unsupported": list(_UNSUPPORTED_OPERATIONS),
    }


# --- planning ---------------------------------------------------------------


@router.post("/plan")
def post_continuity_plan(request: ContinuityPlanRequest, http_request: Request) -> dict[str, Any]:
    """Return an immutable, target-bound dry-run plan (read-only, no mutation)."""
    require_scope(http_request, "lakehouse:read")
    try:
        return _plan_operation(request)
    except OperationJournalError as exc:
        raise _continuity_error(exc) from exc


def _plan_operation(request: ContinuityPlanRequest) -> dict[str, Any]:
    operation = request.operation

    if operation == "maintenance.plan":
        maintenance_operation = request.maintenance_operation or ""
        if maintenance_operation not in _MAINTENANCE_OPERATIONS:
            raise _error(400, "unknown_maintenance_operation", (maintenance_operation,))
        if not request.table:
            raise _error(400, "missing_field", ("table",))
        try:
            plan = plan_maintenance(
                operation=maintenance_operation,
                table=request.table,
                ref=request.ref,
                **request.model_dump(
                    include={
                        "catalog",
                        "retention_hours",
                        "retain_last",
                        "max_affected_objects",
                        "max_affected_bytes",
                    },
                    exclude_none=True,
                ),
            )
        except MaintenanceError as exc:
            raise _error(400, exc.code, exc.identifiers) from exc
        plan_token = maintenance_plan_token(plan)
        # Id the plan by the table and ref it names, exactly as apply will.
        return {
            "operation": operation,
            "plan": plan,
            "plan_token": plan_token,
            "operation_id": maintenance_operation_id(
                maintenance_operation,
                str(plan.get("table_name") or request.table),
                str(plan.get("ref") or "main"),
                plan_token,
            ),
        }

    raise _reject_unsupported(operation)


# --- guarded apply ----------------------------------------------------------


def _maintenance_execution(
    request: ContinuityApplyRequest, journal: OperationJournalStore, subject: str
) -> tuple[str, str, Any]:
    try:
        plan = MaintenancePlan.from_dict(
            request.plan or {},
            confirmation_token=request.confirmation_token,
            table=request.table,
            ref=request.ref,
        )
    except MaintenanceError as exc:
        raise _error(400, exc.code, exc.identifiers) from exc

    def execute() -> dict[str, Any]:
        try:
            outcome = plan.apply(journal, subject=subject)
        except MaintenanceError as exc:
            raise _error(400, exc.code, exc.identifiers) from exc
        except OperationJournalError as exc:
            if exc.code == "conflicting_claim":
                # execute_maintenance refuses the claim before marking submitted
                # or invoking the provider. Keep the key bound, but retryable.
                raise MutationDeferred(
                    status_code=409,
                    detail={"error": exc.code, "identifiers": list(exc.identifiers)},
                ) from exc
            if exc.code == "apply_outcome_unknown":
                raise _error(502, exc.code, exc.identifiers) from exc
            raise
        return {
            **(outcome.result or {}),
            "operation": "maintenance.apply",
            "operation_id": plan.operation_id,
        }

    # Revisions can coincide across tables and refs. Binding the complete id
    # also makes historical token-only keys conflict rather than replay or retry.
    return plan.operation_id, plan.operation_id, execute


@router.post("/apply")
def post_continuity_apply(request: ContinuityApplyRequest, http_request: Request) -> dict[str, Any]:
    """Apply one confirmed, authorized, idempotent continuity operation.

    Every guard runs before any provider invocation: operation allow-list,
    confirmation-token match, idempotency-key binding, and the durable journal
    claim inside the core service itself.
    """
    auth = require_scope(http_request, "lakehouse:operate")
    enforce_rate_limit(auth["subject"], "continuity_apply")
    operation = request.operation

    if operation not in _APPLY_OPERATIONS:
        raise _reject_unsupported(operation)
    if not request.idempotency_key:
        raise _error(400, "missing_idempotency_key")

    journal = durable_operation_journal()
    target, _plan_id, execute = _maintenance_execution(request, journal, auth["subject"])

    existing = idempotency_key_target(request.idempotency_key, operation)
    if existing is not None and existing != target:
        raise _error(409, "idempotency_key_conflict", (existing, target))

    try:
        return replay_or_execute(
            idempotency_key=request.idempotency_key,
            operation=operation,
            target=target,
            exclusion_target=target,
            execute=execute,
            audit=lambda result: audit_operation(
                operation=operation,
                target=target,
                dry_run=False,
                auth=auth,
                payload=request.model_dump(mode="json"),
                result=result,
            ),
        )
    except IdempotencyConflict as exc:
        if isinstance(exc.detail, dict) and exc.detail.get("error") in {
            "operation_pending",
            "operation_unknown",
        }:
            raise _error(409, "conflicting_claim", (target,)) from exc
        if isinstance(exc.detail, dict) and exc.detail.get("error") == "idempotency_key_conflict":
            raise _error(409, "idempotency_key_conflict", (target,)) from exc
        raise
    except OperationJournalError as exc:
        raise _continuity_error(exc) from exc


# --- canonical verification -------------------------------------------------


@router.get("/verifications/{operation_id:path}")
def get_continuity_verification(operation_id: str, http_request: Request) -> dict[str, Any]:
    """Resolve one durable evidence handle to its canonical journal state.

    Restart-safe: the handle reads the durable operation journal, so the result
    survives process restarts. An ``unknown`` post-submission outcome is
    reported as such and can never be automatically replayed.
    """
    require_scope(http_request, "lakehouse:read")
    journal: OperationJournalStore = durable_operation_journal()
    entry = journal.read(operation_id)
    if entry is None:
        raise _error(404, "unknown_operation", (operation_id,))
    payload = entry.to_dict()
    payload["replay_blocked"] = OperationJournal.replay_block_reason(entry) is not None
    return payload
