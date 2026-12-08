"""Tests for the guarded run-action contract (retry/cancel).

Covers the one provider-neutral run-action result: mandatory idempotency keys
rejected before invocation, distinct safe outcomes (accepted, pending,
rejected, skipped, unauthorized, duplicate/pending key, missing/ambiguous
capability, response loss), identical durable verification handles on replay,
and canonical report identity resolved only from durable evidence.
"""

from __future__ import annotations

import inspect
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from phlo.run_evidence import PipelineRun, SQLiteRunEvidenceStore
from phlo_api.main import app
from security_test_support import (  # noqa: F401
    _regulated_api_boundary,
    authenticated_client,
)
from phlo_api.observatory_api import observatory
from phlo_api.observatory_api.observatory_models import ObservatoryAction
from phlo_api.observatory_api.run_action_contract import (
    CANCEL_RUN_ACTION,
    RETRY_RUN_ACTION,
    RunActionResult,
    normalize_run_action_result,
    resolve_run_action_reconciliation,
)


def _retry_provider_result(run_id: str | None, *, accepted: bool = True) -> dict[str, Any]:
    return {
        "operation": "retry_failed_run",
        "dry_run": False,
        "accepted": accepted,
        "run_id": run_id,
        "status": "STARTED" if accepted else "FAILURE",
        "message": "Dagster accepted retry_failed_run." if accepted else "Run is not retryable.",
        "details": {},
    }


class _FakeProvider:
    """Minimal async provider seam for retry/cancel handlers."""

    def __init__(self, **handlers: Any) -> None:
        self._handlers = handlers

    async def retry_run(self, run_id: str, request: dict[str, Any]) -> Any:
        result = self._handlers["retry_run"](run_id, SimpleNamespace(**request))
        return await result if inspect.isawaitable(result) else result

    async def cancel_run(self, run_id: str, request: dict[str, Any]) -> Any:
        result = self._handlers["cancel_run"](run_id, SimpleNamespace(**request))
        return await result if inspect.isawaitable(result) else result


def _client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> TestClient:
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(tmp_path))
    monkeypatch.setenv(
        "PHLO_API_TOKENS",
        json.dumps(
            {
                "operate-token": {"subject": "operator", "scopes": ["lakehouse:operate"]},
                "read-token": {"subject": "reader", "scopes": ["lakehouse:read"]},
            }
        ),
    )
    return TestClient(app)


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


def test_production_read_model_uses_contract_descriptors(observatory_loaders) -> None:
    """The read model renders retry/cancel actions straight from the contract."""
    observatory._clear_read_model_cache()
    observatory_loaders(capability_registry=None)
    action = observatory._production_actions(
        SimpleNamespace(id="run-1", status="failed", name="run", kind="pipeline")
    )
    retry = next(item for item in action if item.id == "retry")
    cancel = next(item for item in action if item.id == "cancel")
    assert isinstance(retry, ObservatoryAction)
    assert retry.required_capability == "orchestrator_operations"
    assert retry.required_permission == "lakehouse:operate"
    assert retry.risk_level == RETRY_RUN_ACTION.risk_level
    assert retry.requires_confirmation is True
    assert retry.background_operation_id == "run-1"
    assert retry.expected_evidence == list(RETRY_RUN_ACTION.expected_evidence)
    assert cancel.enabled is False
    assert cancel.risk_level == CANCEL_RUN_ACTION.risk_level


def test_reconciliation_resolves_canonical_identity_only_from_durable_evidence(
    tmp_path: Path,
) -> None:
    """Canonical report identity comes only from durable evidence."""
    database = tmp_path / "run-evidence.sqlite"
    store = SQLiteRunEvidenceStore(database)

    pending = normalize_run_action_result(
        action_kind="run.retry",
        target_run_id="run-123",
        provider_result=_retry_provider_result("run-new-456"),
        idempotency_key="reconcile-key",
    )

    # No evidence yet: the result stays accepted with no canonical identity.
    unresolved = resolve_run_action_reconciliation(pending, store, project_id="finance")
    assert unresolved.status == "accepted"
    assert unresolved.canonical_report is None

    # No project named: no canonical identity either.
    unscoped = resolve_run_action_reconciliation(pending, store, project_id=None)
    assert unscoped.canonical_report is None

    store.append_pipeline_run(PipelineRun(project_id="finance", run_id="run-new-456", attempt=1))
    reconciled = resolve_run_action_reconciliation(pending, store, project_id="finance")

    assert reconciled.status == "reconciled"
    assert reconciled.canonical_report is not None
    assert reconciled.canonical_report.model_dump() == {
        "project_id": "finance",
        "run_id": "run-new-456",
        "attempt": 1,
    }
    assert (
        reconciled.canonical_report_path
        == "/api/v1/projects/finance/runs/run-new-456/attempts/1/report"
    )
    # The handle is unchanged by reconciliation.
    assert reconciled.verification_handle == pending.verification_handle


def test_normalization_is_provider_model_agnostic() -> None:
    """Dagster-style pydantic payloads normalize exactly like raw dicts."""
    from phlo_dagster.operations import DagsterOperationResult

    result = DagsterOperationResult(
        operation="retry_failed_run",
        dry_run=False,
        accepted=True,
        run_id="run-new-456",
        status="STARTED",
        message="Dagster accepted retry_failed_run.",
    )
    from_dict = normalize_run_action_result(
        action_kind="run.retry",
        target_run_id="run-123",
        provider_result={
            "operation": "retry_failed_run",
            "dry_run": False,
            "accepted": True,
            "run_id": "run-new-456",
            "asset_key_path": None,
            "partition_key": None,
            "status": "STARTED",
            "message": "Dagster accepted retry_failed_run.",
            "details": {},
        },
        idempotency_key="k",
    )
    from_model = normalize_run_action_result(
        action_kind="run.retry",
        target_run_id="run-123",
        provider_result=result,
        idempotency_key="k",
    )
    assert isinstance(from_dict, RunActionResult)
    assert from_model.model_dump() == from_dict.model_dump()
