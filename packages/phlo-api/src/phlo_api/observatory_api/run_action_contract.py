"""Provider-neutral run-action contract for guarded retry/cancel endpoints.

It names the capability, permission, risk, confirmation and evidence that an
action on a pipeline run needs.

Canonical report identity (``project_id/run_id/attempt``) is attached only
when the durable run-evidence store already holds a record for the resulting
run; it is never inferred from provider payloads or display names.
"""

from __future__ import annotations

from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel

RunActionKind = Literal["run.retry", "run.cancel"]


class RunActionContract(BaseModel):
    """Typed guard metadata shared by the read model and the guarded endpoints."""

    action_id: str
    kind: RunActionKind
    label: str
    required_capability: str
    required_permission: str
    risk_level: Literal["low", "medium", "high", "critical"]
    requires_confirmation: bool
    expected_evidence: tuple[str, ...]

    def reason_for(self, *, enabled: bool) -> str | None:
        """Return the read-model reason string shown when the action is disabled."""
        if enabled:
            return None
        if self.kind == "run.retry":
            return "Retry is available only for failed runs."
        return "Cancel is available only for running runs."


RETRY_RUN_ACTION = RunActionContract(
    action_id="retry",
    kind="run.retry",
    label="Retry",
    required_capability="orchestrator_operations",
    required_permission="lakehouse:operate",
    risk_level="high",
    requires_confirmation=True,
    expected_evidence=(
        "run.retry.verification_handle",
        "run.retry.resulting_run_identity",
        "canonical report identity project_id/run_id/attempt",
    ),
)

CANCEL_RUN_ACTION = RunActionContract(
    action_id="cancel",
    kind="run.cancel",
    label="Cancel",
    required_capability="orchestrator_operations",
    required_permission="lakehouse:operate",
    risk_level="medium",
    requires_confirmation=True,
    expected_evidence=(
        "run.cancel.verification_handle",
        "run.cancel.terminal_run_status",
        "canonical report identity project_id/run_id/attempt",
    ),
)


def require_idempotency_key(idempotency_key: str | None) -> str:
    """Reject missing or blank idempotency keys before any provider invocation."""
    if idempotency_key is None or not idempotency_key.strip():
        raise HTTPException(
            status_code=422,
            detail={
                "error": "idempotency_key_required",
                "message": "Run actions require a non-blank idempotency key.",
            },
        )
    return idempotency_key
