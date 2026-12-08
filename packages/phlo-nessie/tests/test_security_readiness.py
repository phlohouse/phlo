"""Nessie readiness reports missing credentials, live evidence, or its absence."""

from __future__ import annotations

import pytest

from phlo.security.backend_readiness import BackendReadinessResult, BackendReadinessState
from phlo_nessie import security_readiness
from phlo_nessie.security_readiness import NessieReadinessProvider


def test_missing_credentials_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify a blank or unset datasource credential fails and names what is missing."""
    monkeypatch.setenv("QUARKUS_DATASOURCE_USERNAME", "  ")
    monkeypatch.delenv("QUARKUS_DATASOURCE_PASSWORD", raising=False)
    result = NessieReadinessProvider().inspect()
    assert result.state is BackendReadinessState.FAILED
    assert result.reason_code == "config_missing"
    assert result.message.endswith("QUARKUS_DATASOURCE_PASSWORD, QUARKUS_DATASOURCE_USERNAME")


def test_without_a_managed_policy_path_readiness_is_not_applicable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify a backend with no managed-policy path has no grants to compare."""
    monkeypatch.setenv("QUARKUS_DATASOURCE_USERNAME", "catalog")
    monkeypatch.setenv("QUARKUS_DATASOURCE_PASSWORD", "catalog-secret")
    monkeypatch.setattr(security_readiness, "observe_policy_convergence", lambda name: None)
    result = NessieReadinessProvider().inspect()
    assert result.state is BackendReadinessState.NOT_APPLICABLE
    assert result.reason_code == "no_managed_policy_path"
    assert NessieReadinessProvider().plan() is None


def test_live_policy_evidence_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify an observed policy result is what the provider reports."""
    monkeypatch.setenv("QUARKUS_DATASOURCE_USERNAME", "catalog")
    monkeypatch.setenv("QUARKUS_DATASOURCE_PASSWORD", "catalog-secret")
    observed = BackendReadinessResult(
        backend="nessie",
        state=BackendReadinessState.FAILED,
        reason_code="policy_drift",
        message="nessie grants differ from the canonical model",
        evidence_source="live backend",
    )
    monkeypatch.setattr(security_readiness, "observe_policy_convergence", lambda name: observed)
    result = NessieReadinessProvider().inspect()
    assert result.state is BackendReadinessState.FAILED
    assert result.reason_code == "policy_drift"
