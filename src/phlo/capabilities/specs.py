"""Capability specs for orchestrator-agnostic assets and checks.

Frozen dataclass contracts describing assets, checks, runs, and every
provider capability (auth, observability, table stores, catalogues, query
engines, quality backends, and more). Orchestrator adapters translate
these specs into their own primitives, so nothing here imports a
specific orchestrator.

Imported across the plugin ecosystem: orchestrator adapters (phlo-dagster) and
plugins such as phlo-clickhouse, phlo-dbt, phlo-dlt, plus delta/iceberg migrators.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from phlo.capabilities.alerts import AlertDestination, AlertSource
from phlo.capabilities.connection_types import ConnectionType
from phlo.capabilities.export_destinations import ExportDestination
from phlo.capabilities.hosts import ProjectHost
from phlo.capabilities.interfaces import (
    AlertSink,
    ApiBackend,
    AuthenticationProvider,
    AuthorizationPolicyBackend,
    CatalogScanner,
    CoordinationLockProvider,
    GovernanceBackend,
    LineageSink,
    MaintenanceExecutor,
    MaintenanceReadModel,
    MetadataCatalog,
    NamespaceResolver,
    ObjectStore,
    ObservabilityBackend,
    OperationControlStoreProvider,
    OrchestratorLauncherProvider,
    OrchestratorOperationsProvider,
    PipelineAuthoringProvider,
    PipelineValidator,
    PublishTarget,
    QualityBackend,
    QueryEngine,
    SchemaDiscoveryProvider,
    SchemaMigrator,
    SlingConnection,
    SnapshotPromotionCatalog,
    TableStore,
    VersionedCatalog,
)
from phlo.capabilities.issue_trackers import IssueTracker
from phlo.capabilities.model_providers import ModelProvider
from phlo.capabilities.model_servers import ModelServer
from phlo.capabilities.private_networks import PrivateNetwork
from phlo.capabilities.read_only_query import ReadOnlyQueryEngine
from phlo.capabilities.refs import is_owned_ref
from phlo.capabilities.report_renderers import ReportRenderer
from phlo.capabilities.runtime import RuntimeContext
from phlo.capabilities.secrets import SecretBackend
from phlo.capabilities.sql_write import SqlWriteEngine
from phlo.capabilities.support import CapabilitySupport
from phlo.capabilities.workbook_readers import WorkbookReader
from phlo.project_layout import folder_being_imported

if TYPE_CHECKING:
    from phlo.capabilities.settings import SettingsStore
    from phlo.data_product.evidence import DataProductEvidenceSource
    from phlo.data_product.store import DataProductStateStore, DataProductStateStoreProvider
    from phlo.migrations.specs import SourceAdapter
    from phlo.run_evidence.contracts import (
        EvidenceProfileContribution,
        EvidenceProfileContributionProvider,
    )
    from phlo.security.access_policy import AccessPolicyEnforcer, AccessPolicySurface
    from phlo.security.adapters import RegulatedSurfaceAdapter
    from phlo.security.advisor import SecurityAdvisorProvider
    from phlo.security.readiness import BackendReadinessProvider


#: Which folder in ``domains/`` an asset's code is in (:mod:`phlo.project_layout`).
DOMAIN_FOLDER_METADATA = "phlo/domain_folder"


@dataclass(frozen=True, slots=True)
class AuthenticationProviderSpec:
    """Authentication provider capability."""

    name: str
    provider: AuthenticationProvider
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class ObservabilityBackendSpec:
    """Observability backend capability (metrics, logs, dashboards, alerts)."""

    name: str
    provider: ObservabilityBackend
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class SemanticSinkSpec:
    """A BI tool that takes the project's semantic models as datasets of its own.

    The provider implements ``phlo.semantic.sinks.SemanticSink``.
    """

    name: str
    provider: object
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ConnectEndpointSpec:
    """A way into the stack for tools outside it (``phlo connect``).

    The provider implements ``phlo.connect.ConnectEndpointProvider``.
    """

    name: str
    provider: object
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ConnectClientSpec:
    """A tool ``phlo connect`` can explain how to connect.

    The provider is a ``phlo.connect.ConnectClient``; one named like a tool
    that phlo knows adds its routes to that tool, ahead of the ones it has.
    """

    name: str
    provider: object
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class MonitoringSourceSpec:
    """A monitoring tool that is part of the project.

    The provider implements whichever optional monitoring protocols its tool
    supports (``MonitoringLinks``, ``LogReader``). Several sources can be
    installed at once; each answers for its own tool.
    """

    name: str
    provider: object
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class PartitionSpec:
    """Partitioning metadata for an asset."""

    kind: str
    start_date: date | None = None
    # None is the project's time zone, which every orchestrator adapter fills in.
    timezone: str | None = None

    def __post_init__(self) -> None:
        if self.kind != "daily":
            # Every orchestrator would run it as an asset without partitions.
            raise ValueError(f"PartitionSpec.kind must be 'daily', not {self.kind!r}")


@dataclass(frozen=True, slots=True)
class IsolatedWriteSpec:
    """Source-owned candidate write contract; execution never promotes its ref.

    Providers declaring this contract must enforce the same ref and actor before
    reading source data or writing. Run tags cannot declare this exemption.
    """

    ref: str
    actor: str

    def __post_init__(self) -> None:
        if (
            not self.ref.strip()
            or self.ref != self.ref.strip()
            or self.ref == "main"
            or is_owned_ref(self.ref)
            or not self.actor.strip()
            or self.actor != self.actor.strip()
        ):
            raise ValueError("An isolated write requires a private copy and an exact actor.")


@dataclass(frozen=True, slots=True)
class RunGroupResult:
    """Keep asset outcomes separate from an invocation-level failure."""

    outcomes: Mapping[str, Iterable[RunResult]]
    error: str | None = None


@dataclass(frozen=True, slots=True)
class RunGroupSpec:
    """Provider-owned execution of a selected subset of compatible assets.

    Results are keyed by asset identity. Missing keys represent skipped assets;
    failed assets return their checks and a failed MaterializeResult. Adapters
    retain individual runners for incompatible policies and execution graphs.
    """

    name: str
    fn: Callable[[RuntimeContext, frozenset[str]], RunGroupResult]


@dataclass(frozen=True, slots=True)
class WatchSpec:
    """Start a run when an asset's source changes, not only on a schedule.

    ``fn`` looks at the source and returns a key naming the changes still to
    load, or None when there is nothing new. The orchestrator calls it every
    ``interval_seconds`` and starts one run per distinct key, so the same
    pending changes never start a second run. ``with_assets`` are run in the
    same run (for example a table derived from the watched one).
    """

    fn: Callable[[], str | None]
    interval_seconds: int = 60
    with_assets: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.interval_seconds < 1:
            raise ValueError("WatchSpec.interval_seconds must be at least 1")


# The ``cron`` of an asset that the project's own schedule must not start either.
NO_SCHEDULE = "never"


@dataclass(frozen=True, slots=True)
class RunSpec:
    """Execution details for an asset."""

    fn: Callable[[RuntimeContext], Iterable[RunResult]]
    max_runtime_seconds: int | None = None
    max_retries: int | None = None
    retry_delay_seconds: int | None = None
    cron: str | None = None
    freshness_hours: tuple[int, int] | None = None
    isolated_write: IsolatedWriteSpec | None = None
    group: RunGroupSpec | None = None
    watch: WatchSpec | None = None
    fetches_first: bool = False
    """Whether ``fn`` stages its source, then calls ``await_write_turn`` and only then writes.

    An orchestrator may start such an asset for several days at once.
    """


@dataclass(frozen=True, slots=True)
class FreshnessLimitSpec:
    """How old a table may get, declared apart from the asset that writes it.

    The capability registry gives the limit to that asset's ``RunSpec.freshness_hours``.
    """

    table: str
    hours: int


@dataclass(frozen=True, slots=True)
class PublishApprovalSpec:
    """A table that a person approves before it is published, declared apart from its asset.

    ``table`` is a table, or the key of the asset that writes it. The capability
    registry gives every such asset the approval tag.
    """

    table: str


@dataclass(frozen=True, slots=True)
class AssetCheckSpec:
    """Check spec for assets, with optional execution function."""

    name: str
    asset_key: str
    fn: Callable[[RuntimeContext], CheckResult] | None = None
    blocking: bool = True
    description: str | None = None
    severity: str | None = None
    tags: dict[str, str] = field(default_factory=dict)
    table: str | None = None
    """The table the check reads, set when ``asset_key`` was only guessed from it.

    The capability registry then moves the check to the asset that writes that table.
    """
    reader: str | None = None
    """An asset that reads ``table`` and has the check when no single asset writes it."""


@dataclass(frozen=True, slots=True)
class AssetSpec:
    """Orchestrator-agnostic asset specification."""

    key: str
    group: str | None
    description: str | None
    kinds: set[str] = field(default_factory=set)
    tags: dict[str, str] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)
    capability_overrides: dict[str, str] = field(default_factory=dict)
    partitions: PartitionSpec | None = None
    deps: list[str] = field(default_factory=list)
    resources: set[str] = field(default_factory=set)
    run: RunSpec | None = None
    checks: list[AssetCheckSpec] = field(default_factory=list)
    reads: dict[str, str | None] = field(default_factory=dict)
    """The ``schema.table`` names the asset reads without knowing which assets write them.

    The capability registry adds every asset that writes one of them to ``deps``.
    The value is the key to depend on when no asset writes the table, or None to
    depend on nothing.
    """

    def __post_init__(self) -> None:
        """Keep which domain's folder it is declared in."""
        if folder := folder_being_imported():
            self.metadata.setdefault(DOMAIN_FOLDER_METADATA, folder)


@dataclass(frozen=True, slots=True)
class ResourceSpec:
    """Resource definitions to register with the orchestrator adapter."""

    name: str
    resource: Any


@dataclass(frozen=True, slots=True)
class TableStoreSpec:
    """Table store capability (for example Iceberg, Delta, Hudi)."""

    name: str
    provider: TableStore
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class CatalogSpec:
    """Catalogue capability (for example Nessie, Hive Metastore, Glue)."""

    name: str
    provider: VersionedCatalog | SnapshotPromotionCatalog
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class CatalogScannerSpec:
    """Catalogue scanner capability for metadata sync and table discovery."""

    name: str
    provider: CatalogScanner
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class QueryEngineSpec:
    """Query engine capability (for example Trino, Spark SQL, DuckDB)."""

    name: str
    provider: QueryEngine
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class ReadOnlyQuerySpec:
    """A query engine's read-only, environment-scoped SQL path (named like its engine)."""

    name: str
    provider: ReadOnlyQueryEngine
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class SqlWriteSpec:
    """A query engine's path for the changes a person writes in SQL (named like its engine)."""

    name: str
    provider: SqlWriteEngine
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class MaintenanceExecutorSpec:
    """Provider for ref-aware table maintenance execution."""

    name: str
    provider: MaintenanceExecutor
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class ObjectStoreSpec:
    """Object storage capability (for example MinIO, RustFS, S3)."""

    name: str
    provider: ObjectStore
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class SlingConnectionSpec:
    """A provider-owned Sling connection capability.

    The provider exposes ``to_sling_connection()`` returning a
    Sling-compatible connection dict, so Sling never imports another
    provider package (ADR 0047: a provider never imports another).
    """

    name: str
    provider: SlingConnection
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class EvidenceProfileContributionSpec:
    """Declarative run-evidence contribution capability.

    The provider payload is declarative contribution data (or a read-only
    provider returning it); it must not execute a pipeline or inspect another
    provider.
    """

    name: str
    provider: EvidenceProfileContribution | EvidenceProfileContributionProvider
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class BackendReadinessSpec:
    """A provider-owned backend security readiness capability.

    The provider exposes a read-only ``inspect()`` returning a sanitized
    readiness result; core never imports the provider package.
    """

    name: str
    provider: BackendReadinessProvider
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class AccessPolicyEnforcerSpec:
    """An engine's declaration that it enforces ``access_policies`` (column masks, row filters).

    The provider validates the policies in its own dialect; the engine's service
    plugin renders them into its configuration. Core never names the engine.
    ``surfaces`` say where the engine applies them and to whom, so Observatory
    can show who sees masked data without knowing the engine; an enforcer that
    declares none is shown as one surface, named after it, that applies them to
    the listed users (the policy's own meaning).
    """

    name: str
    provider: AccessPolicyEnforcer
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)
    surfaces: tuple[AccessPolicySurface, ...] = ()


@dataclass(frozen=True, slots=True)
class SecurityAdvisorSpec:
    """A provider-owned security advisor check set (read-only).

    The provider reports which hardening options of its own service are left
    off; it must not change anything or contact a running service.
    """

    name: str
    provider: SecurityAdvisorProvider
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class QualityBackendSpec:
    """Quality backend capability used by quality checks."""

    name: str
    provider: QualityBackend
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class MaintenanceReadModelSpec:
    """Maintenance and observability read-model capability."""

    name: str
    provider: MaintenanceReadModel
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class MetadataCatalogSpec:
    """Metadata catalogue capability (for example OpenMetadata)."""

    name: str
    provider: MetadataCatalog
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class LineageSinkSpec:
    """Lineage sink capability (for example OpenLineage, graph store)."""

    name: str
    provider: LineageSink
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class GovernanceBackendSpec:
    """Governance backend capability (for example Trino RBAC, Ranger, OPA)."""

    name: str
    provider: GovernanceBackend
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class AuthorizationPolicyBackendSpec:
    """Authorization policy backend capability (PDP for access control)."""

    name: str
    provider: AuthorizationPolicyBackend
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class PublishTargetSpec:
    """Publish target capability (for example Postgres marts, warehouse export sink)."""

    name: str
    provider: PublishTarget
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class ApiBackendSpec:
    """API/backend capability (for example Hasura, PostgREST, custom graph API)."""

    name: str
    provider: ApiBackend
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class AlertSinkSpec:
    """Alert sink capability (for example PagerDuty/Slack manager)."""

    name: str
    provider: AlertSink
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class ExportDestinationSpec:
    """Export destination capability: delivers export sets to the URLs it recognises."""

    name: str
    provider: ExportDestination
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class ReportRendererSpec:
    """Report renderer capability: draws the project's ``reports/`` as pages."""

    name: str
    provider: ReportRenderer
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class WorkbookReaderSpec:
    """Workbook reader capability: loads workbooks by the layouts that the project keeps."""

    name: str
    provider: WorkbookReader
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class IssueTrackerSpec:
    """Issue tracker capability: makes issues where the team keeps its work."""

    name: str
    provider: IssueTracker
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class ConnectionTypeSpec:
    """Connection type capability: one ``type`` of ``phlo.yaml`` connection (``snowflake``, ...).

    ``name`` is the type users write under ``connections.<name>.type``.
    """

    name: str
    provider: ConnectionType
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class ModelProviderSpec:
    """Model provider capability: one ``assistant.provider`` of ``phlo.yaml`` (``own``, ...)."""

    name: str
    provider: ModelProvider
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)
    # The page where someone makes a key, for a provider that needs one.
    key_page: str = ""
    # The model to choose for someone who has no preference. It costs little and is good enough.
    suggests: str = ""


@dataclass(frozen=True, slots=True)
class ModelServerSpec:
    """Model server capability: runs language models on this computer (``phlo assistant use here``)."""

    name: str
    provider: ModelServer
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class ProjectHostSpec:
    """Project host capability: runs a project on a machine that sleeps (``phlo host add``)."""

    name: str
    provider: ProjectHost
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class PrivateNetworkSpec:
    """Private network capability: gives Observatory an address and says who opens it (``phlo share``)."""

    name: str
    provider: PrivateNetwork
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class AlertDestinationSpec:
    """Alert destination capability: delivers alerts to the URLs it recognises."""

    name: str
    provider: AlertDestination
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class AlertSourceSpec:
    """Alert source capability: reports conditions only its plugin can observe."""

    name: str
    provider: AlertSource
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class SecretBackendSpec:
    """Secret backend capability: keeps a project's secrets in a secret manager.

    ``name`` is the value of ``secrets.provider`` in phlo.yaml that selects it.
    ``metadata["compatible"]`` lists the vaults it works with, as people call them.
    """

    name: str
    provider: SecretBackend
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class FieldSpec:
    """Single field in a normalized, provider-agnostic schema."""

    name: str
    dtype: str
    nullable: bool = True
    default: Any = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class NormalizedSchema:
    """Provider-agnostic schema representation.

    Quality providers (Pandera, Great Expectations, etc.) convert their native
    schemas into this form; storage providers consume it for diff/migration.
    """

    fields: list[FieldSpec]
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class SchemaChange:
    """Single field-level change, retaining added-field constraints for execution."""

    field_name: str
    change_type: str
    old_value: str | None = None
    new_value: str | None = None
    classification: str = "breaking"
    new_nullable: bool = True
    new_default: Any = None


@dataclass(frozen=True, slots=True)
class SchemaMigrationPlan:
    """Plan describing changes to apply to a table schema."""

    table_name: str
    changes: list[SchemaChange]
    classification: str
    recommendations: list[str] = field(default_factory=list)
    requires_approval: bool = False


@dataclass(frozen=True, slots=True)
class SchemaMigrationSpec:
    """Schema migration capability (registered provider)."""

    name: str
    provider: SchemaMigrator
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class PipelineValidationSpec:
    """Schema file validation capability (registered provider).

    Pipeline files are validated by their ingestion provider; see
    ``phlo.pipeline_validation``.
    """

    name: str
    provider: PipelineValidator
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class SchemaDiscoverySpec:
    """Schema discovery and normalization capability (registered provider)."""

    name: str
    provider: SchemaDiscoveryProvider
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class NamespaceResolverSpec:
    """Default namespace resolution capability (registered provider)."""

    name: str
    provider: NamespaceResolver
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class PipelineAuthoringSpec:
    """Pipeline authoring capability (registered provider)."""

    name: str
    provider: PipelineAuthoringProvider
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class OrchestratorOperationsSpec:
    """Orchestrator operation capability (registered provider)."""

    name: str
    provider: OrchestratorOperationsProvider
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class OrchestratorLauncherSpec:
    """Orchestrator launcher capability (run, retry, cancel, backfill, partitions)."""

    name: str
    provider: OrchestratorLauncherProvider
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class CoordinationLockSpec:
    """Cross-process lock capability for short critical sections."""

    name: str
    provider: CoordinationLockProvider
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class OperationControlStoreSpec:
    """Shared operation-controls store capability (idempotency, rate limits, exclusion)."""

    name: str
    provider: OperationControlStoreProvider
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class DataMigrationSourceSpec:
    """Data migration source adapter capability (registered provider)."""

    name: str
    provider: SourceAdapter
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class MaterializeResult:
    """Result for a successful or skipped materialization."""

    metadata: dict[str, Any] = field(default_factory=dict)
    status: str | None = None


class CheckSeverity(StrEnum):
    """Single owner of quality/check severity and its blocking semantics.

    Only ``error`` and ``critical`` block. Providers stop inventing their own
    severity vocabularies; unknown values are normalized to ``info``.
    """

    ERROR = "error"
    CRITICAL = "critical"
    WARNING = "warning"
    INFO = "info"

    @property
    def blocking(self) -> bool:
        return self in (CheckSeverity.ERROR, CheckSeverity.CRITICAL)

    @classmethod
    def normalize(cls, value: str | None) -> CheckSeverity | None:
        if value is None:
            return None
        try:
            return cls(str(value).strip().lower())
        except ValueError:
            return cls.INFO


def is_blocking_severity(value: str | CheckSeverity | None) -> bool:
    """Return whether a severity value blocks (single owner of the rule)."""
    severity = value if isinstance(value, CheckSeverity) else CheckSeverity.normalize(value)
    return severity is not None and severity.blocking


@dataclass(frozen=True, slots=True)
class CheckResult:
    """Result for a quality or contract check.

    A check that could not run, because the table it looks at was not built,
    still has to fail. It says so with ``not_run: True`` in its ``metadata``.
    """

    check_name: str
    asset_key: str
    passed: bool
    severity: CheckSeverity | str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    # The run-evidence provider whose profile contribution this check is
    # evidence for, when the check comes from one (a Pandera contract, say).
    evidence_provider: str | None = None


RunResult = MaterializeResult | CheckResult


@dataclass(frozen=True, slots=True)
class RegulatedSurfaceSpec:
    """Regulated surface capability — marks a framework surface as regulated."""

    name: str
    provider: RegulatedSurfaceAdapter
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class EventSourceSpec:
    """An observable part of an environment that feeds ``/v1/events``.

    ``provider`` implements :class:`~phlo.capabilities.events.RunEventSource`,
    :class:`~phlo.capabilities.events.RefHealthSource`, or both.
    ``metadata["service_id"]`` names the service the source reports on.
    """

    name: str
    provider: Any
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class SettingsStoreSpec:
    """Settings store capability for durable Observatory settings storage."""

    name: str
    provider: SettingsStore
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class DataProductEvidenceSourceSpec:
    """data product evidence source capability with neutral evidence inputs."""

    name: str
    provider: DataProductEvidenceSource
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class DataProductStateStoreSpec:
    """data product state store capability with durable compare-and-set semantics."""

    name: str
    provider: DataProductStateStore | DataProductStateStoreProvider
    metadata: dict[str, Any] = field(default_factory=dict)
    support: CapabilitySupport = field(default_factory=CapabilitySupport)


@dataclass(frozen=True, slots=True)
class UiContributionSpec:
    """UI contribution declared by a capability provider."""

    name: str
    capability_type: str
    capability_name: str
    surfaces: list[str] = field(default_factory=list)
    read_models: dict[str, str] = field(default_factory=dict)
    actions: list[str] = field(default_factory=list)
    native_links: list[dict[str, str]] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
