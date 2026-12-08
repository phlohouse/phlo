"""Tests for live managed-grant observation shared by backend readiness adapters."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from phlo.rbac.models import BackendArtifact, VerifyResult
from phlo.security.backend_readiness import BackendReadinessState, observe_policy_convergence

_GRANT = BackendArtifact(backend="postgres", artifact_type="grant", name="g1", statement="GRANT")


def _wire(monkeypatch: pytest.MonkeyPatch, *, current: list, in_sync: bool) -> None:
    class _Compiler:
        def compile(self, rbac, context):
            return [_GRANT]

        def read_current_state(self, context):
            return current

        def verify(self, rbac, context):
            return VerifyResult(
                backend="postgres", in_sync=in_sync, missing=() if in_sync else (_GRANT,)
            )

    monkeypatch.setattr(
        "phlo.capabilities.resolver.resolve_capability",
        lambda family, name=None: SimpleNamespace(provider=SimpleNamespace(probe=lambda: True)),
    )
    monkeypatch.setattr(
        "phlo.security.validation._project_rbac_loader",
        lambda: SimpleNamespace(load=lambda: {"roles": ["analyst"]}),
    )
    monkeypatch.setattr("phlo.rbac.registry.get_compiler", lambda name, backend=None: _Compiler())


def test_a_backend_phlo_never_synced_to_is_not_applicable(monkeypatch: pytest.MonkeyPatch) -> None:
    """Managed grants are opt-in: no phlo-managed state is not drift."""
    _wire(monkeypatch, current=[], in_sync=False)
    result = observe_policy_convergence("postgres")
    assert result is not None
    assert result.state is BackendReadinessState.NOT_APPLICABLE
    assert result.reason_code == "no_managed_policy"
    assert "phlo authz sync --backend postgres" in result.message


@pytest.mark.parametrize(
    ("in_sync", "expected"),
    [(True, BackendReadinessState.PASSED), (False, BackendReadinessState.FAILED)],
)
def test_managed_grants_are_compared_once_synced(
    monkeypatch: pytest.MonkeyPatch, in_sync: bool, expected: BackendReadinessState
) -> None:
    _wire(monkeypatch, current=[_GRANT], in_sync=in_sync)
    result = observe_policy_convergence("postgres")
    assert result is not None
    assert result.state is expected
