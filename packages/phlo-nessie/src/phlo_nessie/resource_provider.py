"""Capability provider for Nessie catalog/versioning resources.

This module exposes Nessie as a capability-native provider within the phlo
plugin system. It registers Nessie resources, catalogues, and catalogue scanners
for discovery by other components.

Example:
    >>> from phlo_nessie.resource_provider import NessieResourceProvider
    >>> provider = NessieResourceProvider()
    >>> resources = provider.get_resources()
    >>> catalogs = provider.get_catalogs()

Classes:
    NessieResourceProvider: Expose Nessie as capability provider.


Loaded through the phlo plugin entry-point mechanism at startup rather than imported
directly; exposes Nessie as a capability resource provider.
"""

from __future__ import annotations

from phlo.capabilities import (
    BackendReadinessSpec,
    CapabilitySupport,
    CatalogScannerSpec,
    CatalogSpec,
    ConnectEndpointSpec,
    EventSourceSpec,
    EvidenceProfileContributionSpec,
    GovernanceBackendSpec,
    ResourceSpec,
    SecurityAdvisorSpec,
)
from phlo.plugins.base import PluginMetadata, ResourceProviderPlugin

from phlo_nessie.catalog_scanner import NessieTableScanner
from phlo_nessie.resource import NessieResource

NESSIE_COMPATIBILITY_METADATA = {
    "target": "apache-iceberg-1.11",
    "rest_catalog": {"nessie_uri_suffix": "/iceberg"},
    "checks": ["nessie-iceberg-rest-uri"],
}


class NessieResourceProvider(ResourceProviderPlugin):
    def get_connect_endpoints(self) -> list[ConnectEndpointSpec]:
        """Offer Nessie's Iceberg REST catalogues to tools outside the stack (phlo connect)."""
        from phlo_nessie.connect import NessieConnectEndpoint, NessieReaderConnectEndpoint

        return [
            ConnectEndpointSpec(name="nessie", provider=NessieConnectEndpoint()),
            ConnectEndpointSpec(name="nessie-reader", provider=NessieReaderConnectEndpoint()),
        ]

    def get_evidence_profile_contributions(self) -> list[EvidenceProfileContributionSpec]:
        """Declare this provider's blessed run-evidence contribution."""
        from phlo.run_evidence.profiles import EvidenceProfileContribution
        from phlo.run_evidence.reconciliation import RequiredEvidenceRecord, RequiredEvidenceStage

        from phlo_nessie.resource import EVIDENCE_PROVIDER

        contribution = EvidenceProfileContribution(
            contribution_id="nessie.catalog",
            provider=EVIDENCE_PROVIDER,
            profile_id="wap",
            profile_version="1",
            stages=(RequiredEvidenceStage(stage_type="publish", provider=EVIDENCE_PROVIDER),),
            required_records=(RequiredEvidenceRecord(family="catalog_change", minimum=1),),
        )
        return [EvidenceProfileContributionSpec(name="nessie.catalog", provider=contribution)]

    def get_event_sources(self) -> list[EventSourceSpec]:
        """Declare Nessie as the ``nessie`` event source, unless another catalogue holds the tables."""
        from phlo.capabilities.resolver import configured_capability_name

        # ast-grep-ignore: no-tool-name-check, reason: the package asks about itself
        if configured_capability_name("catalog") not in {None, "nessie"}:
            return []
        from phlo_nessie.event_source import NessieRefHealthSource

        return [
            EventSourceSpec(
                name="nessie",
                provider=NessieRefHealthSource(),
                metadata={"service_id": "nessie"},
            )
        ]

    def get_security_advisor_checks(self) -> list[SecurityAdvisorSpec]:
        """Expose the nessie security advisor checks (read-only)."""
        from phlo_nessie.security_advisor import NessieSecurityAdvisor

        return [SecurityAdvisorSpec(name="nessie", provider=NessieSecurityAdvisor())]

    def get_backend_readiness(self) -> list[BackendReadinessSpec]:
        """Expose the nessie security readiness inspector (read-only)."""
        from phlo_nessie.security_readiness import NessieReadinessProvider

        return [BackendReadinessSpec(name="nessie", provider=NessieReadinessProvider())]

    def get_governance_backends(self) -> list[GovernanceBackendSpec]:
        """Expose the nessie governance backend for rendered authz rules."""
        from phlo_nessie.governance import NessieGovernanceBackend

        return [
            GovernanceBackendSpec(
                name="nessie",
                provider=NessieGovernanceBackend(),
                support=CapabilitySupport(),
            )
        ]

    """Expose Nessie as a capability-native catalog/versioning provider.
    This plugin registers Nessie with the phlo capability system, exposing
    it as a catalogue, catalogue scanner, and versioning resource for other
    components to discover and use.

    Example:
        >>> provider = NessieResourceProvider()
        >>> catalogs = provider.get_catalogs()
        >>> scanners = provider.get_catalog_scanners()
    """

    @property
    def metadata(self) -> PluginMetadata:
        """Return plugin metadata for the Nessie resource provider."""
        return PluginMetadata(
            name="nessie",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Versioned catalogue provider with branch and merge support",
        )

    def get_resources(self) -> list[ResourceSpec]:
        """Expose the raw Nessie client as a runtime resource."""
        return [ResourceSpec(name="catalog_versioning", resource=NessieResource())]

    def get_catalogs(self) -> list[CatalogSpec]:
        """Expose Nessie as a catalogue capability."""
        support = CapabilitySupport(
            supports_refs=True,
            supports_snapshots=False,
            supports_promote=True,
        )
        return [
            CatalogSpec(
                name="nessie",
                provider=NessieResource(),
                metadata={"compatibility": NESSIE_COMPATIBILITY_METADATA},
                support=support,
            )
        ]

    def get_catalog_scanners(self) -> list[CatalogScannerSpec]:
        """Expose Nessie table scanning as a capability."""
        return [
            CatalogScannerSpec(
                name="nessie",
                provider=NessieTableScanner.from_config(),
                support=CapabilitySupport(),
            )
        ]
