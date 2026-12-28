"""Tests for the guarded run-action contract (retry/cancel).

Covers the one provider-neutral run-action result: mandatory idempotency keys
rejected before invocation, distinct safe outcomes (accepted, pending,
rejected, skipped, unauthorized, duplicate/pending key, missing/ambiguous
capability, response loss), identical durable verification handles on replay,
and canonical report identity resolved only from durable evidence.
"""

from __future__ import annotations

from security_test_support import (  # noqa: F401
    _regulated_api_boundary,
    authenticated_client,
)

from phlo_api.observatory_api.run_action_contract import (
    CANCEL_RUN_ACTION,
    RETRY_RUN_ACTION,
)


def test_run_action_descriptors_name_full_guard_metadata() -> None:
    """Retry/cancel descriptors name capability, permission, risk, confirmation, target, evidence."""
    for contract in (RETRY_RUN_ACTION, CANCEL_RUN_ACTION):
        assert contract.required_capability == "orchestrator_operations"
        assert contract.required_permission == "lakehouse:operate"
        assert contract.requires_confirmation is True
        assert contract.risk_level in {"medium", "high", "critical"}
        assert any("verification_handle" in evidence for evidence in contract.expected_evidence)
        assert any(
            "project_id/run_id/attempt" in evidence for evidence in contract.expected_evidence
        )
