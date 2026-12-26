"""Nessie declares its run evidence, readiness and governance capabilities."""

from __future__ import annotations

from phlo_nessie.resource_provider import NessieResourceProvider
from phlo_nessie.security_readiness import NessieReadinessProvider


def test_provider_declares_evidence_readiness_and_governance() -> None:
    """Verify each capability spec is named for Nessie and carries its provider."""
    provider = NessieResourceProvider()

    [evidence] = provider.get_evidence_profile_contributions()
    assert evidence.name == "nessie.catalog"
    assert evidence.provider.profile_id == "wap"
    assert [stage.stage_type for stage in evidence.provider.stages] == ["publish"]

    [readiness] = provider.get_backend_readiness()
    assert readiness.name == "nessie"
    assert isinstance(readiness.provider, NessieReadinessProvider)

    [governance] = provider.get_governance_backends()
    assert governance.name == "nessie"
