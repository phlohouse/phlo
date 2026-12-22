"""Nessie declares its run evidence, readiness and governance capabilities."""

from __future__ import annotations

import pytest

from phlo_nessie import catalog_backend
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


def test_pyiceberg_catalog_is_loaded_per_reference(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify the catalog is named for its ref and loaded with the REST config."""
    import pyiceberg.catalog

    calls: list[dict] = []
    # Catalog credentials fail closed, so a project must have generated one.
    monkeypatch.setenv("ICEBERG_S3_ACCESS_KEY", "phlo")
    monkeypatch.setenv("ICEBERG_S3_SECRET_KEY", "configured")
    monkeypatch.setattr(
        pyiceberg.catalog, "load_catalog", lambda **kwargs: calls.append(kwargs) or "catalog"
    )
    catalog_backend.load_pyiceberg_catalog.cache_clear()
    try:
        assert catalog_backend.load_pyiceberg_catalog("dev") == "catalog"
    finally:
        catalog_backend.load_pyiceberg_catalog.cache_clear()

    assert calls[0]["name"] == "iceberg_dev"
    assert calls[0]["type"] == "rest"
    assert calls[0]["uri"].endswith("/dev")
