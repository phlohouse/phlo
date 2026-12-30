"""Nessie readiness reports live policy evidence, or that there is none to compare."""

from __future__ import annotations

from typing import TYPE_CHECKING

from phlo.security.backend_readiness import BackendReadinessResult, BackendReadinessState

from phlo_nessie import security_readiness
from phlo_nessie.security_readiness import NessieReadinessProvider

if TYPE_CHECKING:
    import pytest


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


def test_live_check_uses_the_configured_nessie_host(monkeypatch: pytest.MonkeyPatch) -> None:
    """A host that reaches Nessie by its own address can observe it, not only localhost."""
    from phlo_nessie import governance

    urls: list[str] = []

    class _Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    def _urlopen(url, **_kwargs):
        urls.append(url)
        return _Response()

    monkeypatch.setattr(governance.urllib.request, "urlopen", _urlopen)
    monkeypatch.setenv("NESSIE_HOST", "10.0.0.5")
    monkeypatch.setenv("NESSIE_PORT", "19120")
    assert governance._default_live_check() is True
    monkeypatch.delenv("NESSIE_HOST")
    assert governance._default_live_check() is True
    assert [url.split("/api")[0].split("://")[1] for url in urls] == [
        "10.0.0.5:19120",
        "localhost:19120",
    ]
