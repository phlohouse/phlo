"""Capability primitives and registry for Phlo.

This module provides the capability system that enables runtime feature discovery
and dependency injection. Capabilities abstract concrete implementations of
features like query engines, table stores, and authentication providers.

The capability system allows Phlo to:
    - Register and discover implementations at runtime
    - Resolve capabilities based on configuration and availability
    - Provide a unified interface for diverse backends
    - Support plugin-based extensibility

Key Concepts:
    - **Capability**: An abstract feature (e.g., "query_engine")
    - **Provider**: A concrete implementation (e.g., TrinoQueryEngine)
    - **Specification**: Configuration for a capability instance
    - **Registry**: Thread-safe storage for capability specifications
    - **Resolution**: Selecting the best available provider

Capability Types:
    - ``query_engine``: SQL query execution (Trino, DuckDB, etc.)
    - ``table_store``: Table storage (Iceberg, Delta, etc.)
    - ``catalog``: Metadata catalog (Nessie, OpenMetadata, etc.)
    - ``object_store``: Object storage (MinIO, S3, etc.)
    - ``authentication``: User authentication providers
    - ``authorization``: Policy-based access control
    - ``observability``: Metrics and monitoring backends
    - ``alert_sink``: Alert notification destinations
    - ``alert_destination`` / ``alert_source``: Where opt-in alerts go and what raises them
    - ``export_destination``: Where ``@phlo.export`` sets are delivered (buckets, SFTP, tables)
    - ``quality_backend``: Data quality validation
    - ``schema_migrator``: Schema evolution management
    - ``maintenance_read_model``: Maintenance status tracking

Main Components:
    - :class:`CapabilityRegistry`: Thread-safe capability storage
    - :func:`get_capability_registry`: Access the global registry
    - :func:`resolve_capability`: Resolve a capability to a provider
    - :func:`register_capability`: Register capability implementations
    - :class:`CapabilitySupport`: Declare operational guarantees
    - :class:`RuntimeContext`: Context for capability resolution

Example:
    ```python
    from phlo.capabilities import (
        get_capability_registry,
        resolve_capability,
        register_capability,
        QueryEngineSpec,
    )
    from phlo.capabilities.interfaces import QueryEngine

    # Register a query engine
    registry = get_capability_registry()
    register_capability(
        "query_engine",
        QueryEngineSpec(
            name="trino",
            provider=MyTrinoEngine(),
            metadata={"default_catalog": "iceberg"}
        )
    )

    # Resolve the best available query engine
    result = resolve_capability("query_engine")
    if result:
        engine: QueryEngine = result.provider
        rows = engine.execute("SELECT * FROM iceberg.my_table")
    ```

See Also:
    - :mod:`phlo.plugins.base`: Plugin base classes using capabilities
    - :mod:`phlo.capabilities.registry`: Capability registration
    - :mod:`phlo.capabilities.resolver`: Capability resolution
    - :mod:`phlo.capabilities.specs`: Capability specifications
    - :mod:`phlo.capabilities.interfaces`: Capability interfaces

Aggregating package root of the capability subsystem: re-exports the interfaces,
inventory, registry, resolver, runtime, specs, and workflow-wizard modules.
"""

from typing import TYPE_CHECKING, Any

from phlo.capabilities.continuity import canonical_json_bytes, sha256_bytes, sha256_file
from phlo.capabilities.events import (
    EventSourceInvalid,
    EventSourceUnavailable,
    RefHealthSource,
    RefProbe,
    RunEventSource,
)
from phlo.capabilities.interfaces import (
    AlertSink,
    ArrowSchemaTableStore,
    AuthenticatedSession,
    AuthenticationProvider,
    AuthorizationDecision,
    AuthorizationPolicyBackend,
    AuthPrincipal,
    AuthResult,
    BranchRowWriter,
    BrowserLoginStart,
    BucketAddress,
    BuildSnapshotStore,
    CatalogDroppedTables,
    CatalogLiveMetadata,
    CatalogScanner,
    CatalogTableVersions,
    ChangeMergeTableStore,
    CodeDeployOrchestrator,
    ColumnBoundTableStore,
    CommitMetadata,
    CoordinationLockProvider,
    CopiedFiles,
    DecisionContext,
    DefinitionsReloader,
    DroppedTable,
    DroppedTableStore,
    EngineAttachableTableStore,
    EngineAttachment,
    EngineFilesystem,
    EngineSecret,
    EngineSession,
    ExecutableQualityCheck,
    FilesHome,
    FilesMove,
    FilesMoveError,
    FileTableRegistrar,
    HeldProject,
    InterruptedRuns,
    LakeCopyStore,
    LakeSize,
    LogoutResult,
    LogQuery,
    LogReader,
    LogRecord,
    LogStoreResponseError,
    LogStoreStatus,
    LogStoreUnavailableError,
    MaintenanceDiscovery,
    MaintenanceExecutor,
    MaintenanceReadModel,
    MaintenanceRetentionStore,
    MaintenanceTableStore,
    MonitoringLinks,
    MovableFilesStore,
    NamespaceResolver,
    ObjectInventoryStore,
    OperationControlStoreProvider,
    OrchestratorLauncherProvider,
    OrchestratorOperationsProvider,
    OutsideTableStore,
    Principal,
    PrivateRunAsset,
    PrivateRunOrchestrator,
    PrivateRunResult,
    PublishedViewRebinder,
    QualityBackend,
    QualityCheckDescription,
    QueryEngine,
    QueryPreviewResult,
    QueryRows,
    RefQueryCatalogManager,
    RelationColumnsEngine,
    RequestContext,
    ResourceRef,
    RetentionTableStore,
    SchemaDiscoveryProvider,
    SchemaExtractor,
    SchemaMigrator,
    SchemaPolicyTableStore,
    SessionQueryEngine,
    StaleTableRevision,
    TableColumn,
    TableDetails,
    TableExport,
    TableFolderStore,
    TableHistoryStore,
    TableInventory,
    TableNameTaken,
    TableRemovalStore,
    TableRevisionStore,
    TableSchemaObserver,
    TableSize,
    TableSizeStore,
    TableStateObservation,
    TableStateObserver,
    TableStore,
    TableTransferStore,
    TableVersion,
    TabularQueryEngine,
    TraceSpan,
    TraceSpanFilter,
    WorkflowAuthoringProvider,
    WorkflowValidator,
)
from phlo.capabilities.inventory import InventoryObject, ObjectInventory
from phlo.capabilities.maintenance import (
    SAFE_MIN_RETENTION_HOURS,
    DefaultMaintenanceReadModel,
    MaintenanceExecutionError,
    MaintenanceExecutionPhase,
    MaintenanceOperationResult,
    MaintenanceOperationState,
    MaintenanceOperationStatus,
    MaintenancePreconditionError,
    MaintenanceStatusSnapshot,
    load_maintenance_status,
    render_maintenance_prometheus,
)
from phlo.capabilities.orchestrator_reads import (
    OrchestratorActionRefused,
    OrchestratorInvalid,
    OrchestratorReadModel,
    OrchestratorReadModelSpec,
    OrchestratorUnavailable,
)
from phlo.capabilities.read_only_query import (
    ReadOnlyCatalog,
    ReadOnlyCatalogRelations,
    ReadOnlyExplain,
    ReadOnlyQueryBudget,
    ReadOnlyQueryEngine,
    ReadOnlyQueryInvalid,
    ReadOnlyQueryLimitExceeded,
    ReadOnlyQueryPreflight,
    ReadOnlyQueryRejected,
    ReadOnlyQueryUnavailable,
    TableDescription,
)
from phlo.capabilities.registry import (
    CapabilityRegistry,
    clear_all_capabilities,
    clear_capabilities,
    get_capability_registry,
    register_capability,
)
from phlo.capabilities.resolver import (
    ResolutionResult,
    configured_capability_name,
    list_capabilities,
    missing_required_capabilities,
    resolve_capability,
    resolve_read_only_query,
    resolve_sql_write,
)
from phlo.capabilities.runtime import (
    DataInterval,
    RuntimeContext,
    RuntimeRouting,
    resolve_runtime_ref,
    routing_from_context,
)
from phlo.capabilities.specs import (
    AccessPolicyEnforcerSpec,
    AlertDestinationSpec,
    AlertSinkSpec,
    AlertSourceSpec,
    ApiBackendSpec,
    AssetCheckSpec,
    AssetSpec,
    AuthenticationProviderSpec,
    AuthorizationPolicyBackendSpec,
    BackendReadinessSpec,
    CatalogScannerSpec,
    CatalogSpec,
    CheckResult,
    CheckSeverity,
    ConnectClientSpec,
    ConnectEndpointSpec,
    ConnectionTypeSpec,
    CoordinationLockSpec,
    DataMigrationSourceSpec,
    DatasetEvidenceSourceSpec,
    DatasetStateStoreSpec,
    EventSourceSpec,
    EvidenceProfileContributionSpec,
    ExportDestinationSpec,
    FieldSpec,
    FreshnessLimitSpec,
    GovernanceBackendSpec,
    LineageSinkSpec,
    MaintenanceExecutorSpec,
    MaintenanceReadModelSpec,
    MaterializeResult,
    MetadataCatalogSpec,
    ModelProviderSpec,
    MonitoringSourceSpec,
    NamespaceResolverSpec,
    NormalizedSchema,
    ObjectStoreSpec,
    ObservabilityBackendSpec,
    OperationControlStoreSpec,
    OrchestratorLauncherSpec,
    OrchestratorOperationsSpec,
    PartitionSpec,
    PublishApprovalSpec,
    PublishTargetSpec,
    QualityBackendSpec,
    QueryEngineSpec,
    ReadOnlyQuerySpec,
    RegulatedSurfaceSpec,
    ResourceSpec,
    RunGroupResult,
    RunGroupSpec,
    RunResult,
    RunSpec,
    SchemaChange,
    SchemaDiscoverySpec,
    SchemaMigrationPlan,
    SchemaMigrationSpec,
    SecurityAdvisorSpec,
    SemanticSinkSpec,
    SettingsStoreSpec,
    SlingConnectionSpec,
    SqlWriteSpec,
    TableStoreSpec,
    WatchSpec,
    WorkflowAuthoringSpec,
    WorkflowValidationSpec,
    is_blocking_severity,
)
from phlo.capabilities.sql_write import SqlChange, SqlChangeResult, SqlWriteEngine
from phlo.capabilities.support import (
    CapabilitySupport,
    IngestionSupport,
    coerce_capability_support,
)
from phlo.capabilities.telemetry import TelemetryRecorder, get_telemetry_path, iter_telemetry_events
from phlo.capabilities.workflow_wizard import (
    WorkflowApplyAction,
    WorkflowContributionMode,
    WorkflowFilePreview,
    WorkflowProposal,
    WorkflowProposalRequest,
    WorkflowScaffold,
    WorkflowScaffoldContext,
    WorkflowStageSelection,
    WorkflowWizardContribution,
    WorkflowWizardField,
    detect_file_conflicts,
    validate_proposal_request,
)

if TYPE_CHECKING:
    from phlo.application.observability import (
        DefaultObservabilityBackend,
        ServiceWebAddress,
        monitoring_sources,
        register_default_capability_providers,
        resolve_log_reader,
    )

_APPLICATION_EXPORTS = frozenset(
    {
        "DefaultObservabilityBackend",
        "ServiceWebAddress",
        "monitoring_sources",
        "resolve_log_reader",
        "register_default_capability_providers",
    }
)


def __getattr__(name: str) -> Any:
    """Resolve outward application exports after foundational capabilities load."""
    if name in _APPLICATION_EXPORTS:
        from phlo.application import observability

        globals().update(
            {export: getattr(observability, export) for export in _APPLICATION_EXPORTS}
        )
        return globals()[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "AlertSink",
    "AlertDestinationSpec",
    "ConnectionTypeSpec",
    "ExportDestinationSpec",
    "FreshnessLimitSpec",
    "PublishApprovalSpec",
    "AlertSinkSpec",
    "AlertSourceSpec",
    "ApiBackendSpec",
    "AssetCheckSpec",
    "AssetSpec",
    "AuthenticatedSession",
    "CommitMetadata",
    "AuthPrincipal",
    "AuthResult",
    "AuthenticationProvider",
    "AuthenticationProviderSpec",
    "BackendReadinessSpec",
    "SecurityAdvisorSpec",
    "ConnectClientSpec",
    "ConnectEndpointSpec",
    "SemanticSinkSpec",
    "AccessPolicyEnforcerSpec",
    "EvidenceProfileContributionSpec",
    "CheckSeverity",
    "is_blocking_severity",
    "AuthorizationDecision",
    "AuthorizationPolicyBackend",
    "AuthorizationPolicyBackendSpec",
    "BranchRowWriter",
    "BrowserLoginStart",
    "CatalogSpec",
    "CatalogScanner",
    "ChangeMergeTableStore",
    "CoordinationLockProvider",
    "CoordinationLockSpec",
    "ExecutableQualityCheck",
    "OperationControlStoreProvider",
    "OperationControlStoreSpec",
    "OrchestratorLauncherProvider",
    "OrchestratorLauncherSpec",
    "OrchestratorActionRefused",
    "OrchestratorInvalid",
    "OrchestratorReadModel",
    "OrchestratorReadModelSpec",
    "OrchestratorUnavailable",
    "QualityBackend",
    "QualityCheckDescription",
    "CatalogScannerSpec",
    "CapabilitySupport",
    "IngestionSupport",
    "CapabilityRegistry",
    "CheckResult",
    "DataMigrationSourceSpec",
    "DecisionContext",
    "DefaultMaintenanceReadModel",
    "MaintenanceOperationResult",
    "MaintenanceOperationState",
    "MaintenancePreconditionError",
    "MaintenanceExecutionError",
    "MaintenanceExecutionPhase",
    "CatalogLiveMetadata",
    "CatalogDroppedTables",
    "CatalogTableVersions",
    "MaintenanceExecutor",
    "MaintenanceDiscovery",
    "MaintenanceRetentionStore",
    "ObjectInventoryStore",
    "InventoryObject",
    "ObjectInventory",
    "MaintenanceTableStore",
    "MaintenanceExecutorSpec",
    "DefaultObservabilityBackend",
    "ServiceWebAddress",
    "monitoring_sources",
    "resolve_log_reader",
    "FieldSpec",
    "get_telemetry_path",
    "GovernanceBackendSpec",
    "LineageSinkSpec",
    "LogoutResult",
    "LakeCopyStore",
    "LakeSize",
    "MaintenanceReadModel",
    "MaintenanceOperationStatus",
    "MaintenanceReadModelSpec",
    "MaintenanceStatusSnapshot",
    "SAFE_MIN_RETENTION_HOURS",
    "MaterializeResult",
    "MetadataCatalogSpec",
    "ModelProviderSpec",
    "NamespaceResolver",
    "NamespaceResolverSpec",
    "NormalizedSchema",
    "ObjectStoreSpec",
    "MonitoringSourceSpec",
    "ObservabilityBackendSpec",
    "OrchestratorOperationsProvider",
    "OrchestratorOperationsSpec",
    "PartitionSpec",
    "Principal",
    "PrivateRunAsset",
    "CodeDeployOrchestrator",
    "HeldProject",
    "InterruptedRuns",
    "PrivateRunOrchestrator",
    "PrivateRunResult",
    "TraceSpan",
    "LogQuery",
    "LogReader",
    "LogRecord",
    "LogStoreResponseError",
    "LogStoreStatus",
    "LogStoreUnavailableError",
    "MonitoringLinks",
    "TraceSpanFilter",
    "PublishTargetSpec",
    "QueryEngine",
    "QueryPreviewResult",
    "QueryRows",
    "RefQueryCatalogManager",
    "RelationColumnsEngine",
    "PublishedViewRebinder",
    "SessionQueryEngine",
    "QualityBackendSpec",
    "QueryEngineSpec",
    "ReadOnlyCatalog",
    "ReadOnlyCatalogRelations",
    "ReadOnlyExplain",
    "ReadOnlyQueryBudget",
    "ReadOnlyQueryEngine",
    "ReadOnlyQueryInvalid",
    "ReadOnlyQueryLimitExceeded",
    "ReadOnlyQueryPreflight",
    "ReadOnlyQueryRejected",
    "ReadOnlyQuerySpec",
    "ReadOnlyQueryUnavailable",
    "SlingConnectionSpec",
    "SqlChange",
    "SqlChangeResult",
    "SqlWriteEngine",
    "SqlWriteSpec",
    "RegulatedSurfaceSpec",
    "RequestContext",
    "ResourceRef",
    "ResourceSpec",
    "RunGroupResult",
    "RunGroupSpec",
    "RunResult",
    "RunSpec",
    "WatchSpec",
    "DataInterval",
    "RuntimeContext",
    "RuntimeRouting",
    "WorkflowApplyAction",
    "WorkflowAuthoringProvider",
    "WorkflowAuthoringSpec",
    "WorkflowValidationSpec",
    "WorkflowValidator",
    "WorkflowContributionMode",
    "WorkflowFilePreview",
    "WorkflowProposal",
    "WorkflowProposalRequest",
    "WorkflowScaffold",
    "WorkflowScaffoldContext",
    "WorkflowStageSelection",
    "WorkflowWizardContribution",
    "WorkflowWizardField",
    "SchemaChange",
    "SchemaDiscoveryProvider",
    "SchemaDiscoverySpec",
    "SchemaExtractor",
    "SchemaMigrationPlan",
    "SchemaMigrationSpec",
    "SchemaMigrator",
    "EventSourceInvalid",
    "EventSourceSpec",
    "EventSourceUnavailable",
    "RefHealthSource",
    "RefProbe",
    "RunEventSource",
    "SettingsStoreSpec",
    "DatasetEvidenceSourceSpec",
    "DatasetStateStoreSpec",
    "TableStoreSpec",
    "StaleTableRevision",
    "TableHistoryStore",
    "DefinitionsReloader",
    "DroppedTable",
    "DroppedTableStore",
    "TableNameTaken",
    "TableRemovalStore",
    "TableSize",
    "BucketAddress",
    "CopiedFiles",
    "FilesHome",
    "FilesMove",
    "FilesMoveError",
    "MovableFilesStore",
    "TableColumn",
    "TableDetails",
    "TableInventory",
    "TableFolderStore",
    "TableSizeStore",
    "TableRevisionStore",
    "TableVersion",
    "TableStore",
    "RetentionTableStore",
    "TabularQueryEngine",
    "SchemaPolicyTableStore",
    "TableStateObservation",
    "TableSchemaObserver",
    "ArrowSchemaTableStore",
    "ColumnBoundTableStore",
    "BuildSnapshotStore",
    "EngineAttachableTableStore",
    "FileTableRegistrar",
    "TableDescription",
    "TableExport",
    "OutsideTableStore",
    "TableTransferStore",
    "EngineAttachment",
    "EngineSession",
    "EngineFilesystem",
    "EngineSecret",
    "TableStateObserver",
    "coerce_capability_support",
    "clear_all_capabilities",
    "clear_capabilities",
    "configured_capability_name",
    "detect_file_conflicts",
    "get_capability_registry",
    "list_capabilities",
    "missing_required_capabilities",
    "register_capability",
    "register_default_capability_providers",
    "ResolutionResult",
    "render_maintenance_prometheus",
    "resolve_runtime_ref",
    "resolve_capability",
    "resolve_read_only_query",
    "resolve_sql_write",
    "routing_from_context",
    "TelemetryRecorder",
    "validate_proposal_request",
    "iter_telemetry_events",
    "load_maintenance_status",
    "canonical_json_bytes",
    "sha256_bytes",
    "sha256_file",
]
