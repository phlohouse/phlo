"""Provider plugin classes.

This module defines plugin types that provide asset and resource specifications.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

from phlo.plugins.base.plugin import Plugin

if TYPE_CHECKING:
    from collections.abc import Iterable

    from phlo.capabilities.specs import (
        AlertDestinationSpec,
        AlertSinkSpec,
        AlertSourceSpec,
        ApiBackendSpec,
        AssetCheckSpec,
        AssetSpec,
        AuthenticationProviderSpec,
        AuthorizationPolicyBackendSpec,
        CatalogScannerSpec,
        CatalogSpec,
        ConnectClientSpec,
        ConnectEndpointSpec,
        ConnectionTypeSpec,
        DataMigrationSourceSpec,
        EventSourceSpec,
        ExportDestinationSpec,
        GovernanceBackendSpec,
        LineageSinkSpec,
        MaintenanceExecutorSpec,
        MaintenanceReadModelSpec,
        MetadataCatalogSpec,
        ModelProviderSpec,
        ModelServerSpec,
        MonitoringSourceSpec,
        ObjectStoreSpec,
        ObservabilityBackendSpec,
        PrivateNetworkSpec,
        ProjectHostSpec,
        PublishTargetSpec,
        QualityBackendSpec,
        QueryEngineSpec,
        ReadOnlyQuerySpec,
        ReportRendererSpec,
        ResourceSpec,
        SchemaMigrationSpec,
        SecretBackendSpec,
        SemanticSinkSpec,
        SqlWriteSpec,
        TableStoreSpec,
        WorkbookReaderSpec,
    )


class AssetProviderPlugin(Plugin, ABC):
    """Base class for capability plugins that provide asset specs."""

    @property
    def requires_capabilities(self) -> list[str]:
        """Return required capabilities for this provider."""
        return list(self.metadata.requires_capabilities)

    @property
    def optional_capabilities(self) -> list[str]:
        """Return optional capabilities for this provider."""
        return list(self.metadata.optional_capabilities)

    @abstractmethod
    def get_assets(self) -> Iterable[AssetSpec]:
        """Return asset specifications exposed by this plugin."""
        raise NotImplementedError

    def get_checks(self) -> Iterable[AssetCheckSpec]:
        """Return asset check specifications exposed by this plugin."""
        return []


class ResourceProviderPlugin(Plugin, ABC):
    """Base class for plugins that provide resource specs."""

    @property
    def requires_capabilities(self) -> list[str]:
        """Return required capabilities for this provider."""
        return list(self.metadata.requires_capabilities)

    @property
    def optional_capabilities(self) -> list[str]:
        """Return optional capabilities for this provider."""
        return list(self.metadata.optional_capabilities)

    @abstractmethod
    def get_resources(self) -> Iterable[ResourceSpec]:
        """Return resource specifications exposed by this plugin."""
        raise NotImplementedError

    def get_table_stores(self) -> Iterable[TableStoreSpec]:
        """Return table store capability specs exposed by this plugin."""
        return []

    def get_event_sources(self) -> Iterable[EventSourceSpec]:
        """Return event source specs (what ``/v1/events`` observes) exposed by this plugin."""
        return []

    def get_catalogs(self) -> Iterable[CatalogSpec]:
        """Return catalogue capability specs exposed by this plugin."""
        return []

    def get_catalog_scanners(self) -> Iterable[CatalogScannerSpec]:
        """Return catalogue scanner capability specs exposed by this plugin."""
        return []

    def get_query_engines(self) -> Iterable[QueryEngineSpec]:
        """Return query engine capability specs exposed by this plugin."""
        return []

    def get_read_only_queries(self) -> Iterable[ReadOnlyQuerySpec]:
        """Return read-only query paths, named like the query engine they serve."""
        return []

    def get_sql_writers(self) -> Iterable[SqlWriteSpec]:
        """Return paths for the changes people write in SQL, named like their query engine."""
        return []

    def get_maintenance_executors(self) -> Iterable[MaintenanceExecutorSpec]:
        """Return ref-aware maintenance executor specs exposed by this plugin."""
        return []

    def get_object_stores(self) -> Iterable[ObjectStoreSpec]:
        """Return object-store capability specs exposed by this plugin."""
        return []

    def get_quality_backends(self) -> Iterable[QualityBackendSpec]:
        """Return quality backend capability specs exposed by this plugin."""
        return []

    def get_maintenance_read_models(self) -> Iterable[MaintenanceReadModelSpec]:
        """Return maintenance read-model capability specs exposed by this plugin."""
        return []

    def get_metadata_catalogs(self) -> Iterable[MetadataCatalogSpec]:
        """Return metadata catalogue capability specs exposed by this plugin."""
        return []

    def get_lineage_sinks(self) -> Iterable[LineageSinkSpec]:
        """Return lineage sink capability specs exposed by this plugin."""
        return []

    def get_governance_backends(self) -> Iterable[GovernanceBackendSpec]:
        """Return governance backend capability specs exposed by this plugin."""
        return []

    def get_authorization_policy_backends(self) -> Iterable[AuthorizationPolicyBackendSpec]:
        """Return authorization policy backend capability specs exposed by this plugin."""
        return []

    def get_authentication_providers(self) -> Iterable[AuthenticationProviderSpec]:
        """Return authentication provider capability specs exposed by this plugin."""
        return []

    def get_publish_targets(self) -> Iterable[PublishTargetSpec]:
        """Return publish target capability specs exposed by this plugin."""
        return []

    def get_alert_sinks(self) -> Iterable[AlertSinkSpec]:
        """Return alert sink capability specs exposed by this plugin."""
        return []

    def get_alert_destinations(self) -> Iterable[AlertDestinationSpec]:
        """Return alert destination capability specs exposed by this plugin."""
        return []

    def get_export_destinations(self) -> Iterable[ExportDestinationSpec]:
        """Return export destination capability specs exposed by this plugin."""
        return []

    def get_report_renderers(self) -> Iterable[ReportRendererSpec]:
        """Return report renderer capability specs (the format of ``reports/``) of this plugin."""
        return []

    def get_workbook_readers(self) -> Iterable[WorkbookReaderSpec]:
        """Return workbook reader capability specs (layouts of spreadsheets) of this plugin."""
        return []

    def get_connection_types(self) -> Iterable[ConnectionTypeSpec]:
        """Return connection type capability specs (``phlo.yaml`` ``connections:``) of this plugin."""
        return []

    def get_model_providers(self) -> Iterable[ModelProviderSpec]:
        """Return model provider capability specs (``assistant.provider``) of this plugin."""
        return []

    def get_model_servers(self) -> Iterable[ModelServerSpec]:
        """Return model server capability specs (``phlo assistant use here``) of this plugin."""
        return []

    def get_project_hosts(self) -> Iterable[ProjectHostSpec]:
        """Return project host capability specs (``phlo host add``) of this plugin."""
        return []

    def get_private_networks(self) -> Iterable[PrivateNetworkSpec]:
        """Return private network capability specs (``phlo share on``) of this plugin."""
        return []

    def get_alert_sources(self) -> Iterable[AlertSourceSpec]:
        """Return alert source capability specs exposed by this plugin."""
        return []

    def get_api_backends(self) -> Iterable[ApiBackendSpec]:
        """Return API backend capability specs exposed by this plugin."""
        return []

    def get_secret_backends(self) -> Iterable[SecretBackendSpec]:
        """Return secret backend capability specs exposed by this plugin."""
        return []

    def get_schema_migrators(self) -> Iterable[SchemaMigrationSpec]:
        """Return schema migrator capability specs exposed by this plugin."""
        return []

    def get_data_migration_sources(self) -> Iterable[DataMigrationSourceSpec]:
        """Return data migration source adapter specs exposed by this plugin."""
        return []

    def get_observability_backends(self) -> Iterable[ObservabilityBackendSpec]:
        """Return observability backend capability specs exposed by this plugin."""
        return []

    def get_monitoring_sources(self) -> Iterable[MonitoringSourceSpec]:
        """Return the monitoring tools (links, log readers) exposed by this plugin."""
        return []

    def get_semantic_sinks(self) -> Iterable[SemanticSinkSpec]:
        """Return the BI tools this plugin publishes semantic models to."""
        return []

    def get_connect_endpoints(self) -> Iterable[ConnectEndpointSpec]:
        """Return the ways into the stack this plugin offers tools outside it."""
        return []

    def get_connect_clients(self) -> Iterable[ConnectClientSpec]:
        """Return the tools this plugin can explain how to connect (``phlo connect``)."""
        return []
