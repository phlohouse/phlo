"""MinIO readiness reports live policy evidence, or that there is none to compare."""

from __future__ import annotations

from typing import TYPE_CHECKING

from phlo.security.backend_readiness import BackendReadinessResult, BackendReadinessState

from phlo_minio import security_readiness
from phlo_minio.security_readiness import MinioReadinessProvider

if TYPE_CHECKING:
    import pytest


def test_without_a_managed_policy_path_readiness_is_not_applicable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify a backend with no managed-policy path has no grants to compare."""
    monkeypatch.setenv("MINIO_ROOT_USER", "object-admin")
    monkeypatch.setenv("MINIO_ROOT_PASSWORD", "object-secret")
    monkeypatch.setattr(security_readiness, "observe_policy_convergence", lambda name: None)
    result = MinioReadinessProvider().inspect()
    assert result.state is BackendReadinessState.NOT_APPLICABLE
    assert result.reason_code == "no_managed_policy_path"
    assert MinioReadinessProvider().plan() is None


def test_live_policy_evidence_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify an observed policy result is what the provider reports."""
    monkeypatch.setenv("MINIO_ROOT_USER", "object-admin")
    monkeypatch.setenv("MINIO_ROOT_PASSWORD", "object-secret")
    observed = BackendReadinessResult(
        backend="minio",
        state=BackendReadinessState.FAILED,
        reason_code="policy_drift",
        message="minio policies differ from the canonical model",
        evidence_source="live backend",
    )
    monkeypatch.setattr(security_readiness, "observe_policy_convergence", lambda name: observed)
    result = MinioReadinessProvider().inspect()
    assert result.state is BackendReadinessState.FAILED
    assert result.reason_code == "policy_drift"
