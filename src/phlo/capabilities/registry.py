"""Capability registry for named capability families.

Defines the canonical capability families and a thread-safe process-global
registry keyed by family name. Resource providers register specs per family;
clearing is per-family or global, which keeps tests isolated when discovery
runs repeatedly in one process.

Central capability registry: imported by phlo-dagster adapters, phlo.rbac, and
phlo-api consumers.
"""

from __future__ import annotations

import builtins
import itertools
import threading
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from typing import Any

from phlo.capabilities.asset_roles import (
    EXTERNAL_DEPS_METADATA_KEY,
    READS_METADATA,
    written_tables,
)
from phlo.capabilities.catalog import CapabilityFamily, CapabilityFamilyDefinition
from phlo.capabilities.orchestrator_reads import OrchestratorReadModelSpec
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
    ConnectClientSpec,
    ConnectEndpointSpec,
    ConnectionTypeSpec,
    CoordinationLockSpec,
    DataMigrationSourceSpec,
    DataProductEvidenceSourceSpec,
    DataProductStateStoreSpec,
    EventSourceSpec,
    EvidenceProfileContributionSpec,
    ExportDestinationSpec,
    FreshnessLimitSpec,
    GovernanceBackendSpec,
    IssueTrackerSpec,
    LineageSinkSpec,
    MaintenanceExecutorSpec,
    MaintenanceReadModelSpec,
    MetadataCatalogSpec,
    ModelProviderSpec,
    ModelServerSpec,
    MonitoringSourceSpec,
    NamespaceResolverSpec,
    ObjectStoreSpec,
    ObservabilityBackendSpec,
    OperationControlStoreSpec,
    OrchestratorLauncherSpec,
    OrchestratorOperationsSpec,
    PipelineAuthoringSpec,
    PipelineValidationSpec,
    PrivateNetworkSpec,
    ProjectHostSpec,
    PublishApprovalSpec,
    PublishTargetSpec,
    QualityBackendSpec,
    QueryEngineSpec,
    ReadOnlyQuerySpec,
    RegulatedSurfaceSpec,
    ReportRendererSpec,
    ResourceSpec,
    SchemaDiscoverySpec,
    SchemaMigrationSpec,
    SecretBackendSpec,
    SecurityAdvisorSpec,
    SemanticSinkSpec,
    SettingsStoreSpec,
    SlingConnectionSpec,
    SqlWriteSpec,
    TableStoreSpec,
    UiContributionSpec,
    WorkbookReaderSpec,
)

CAPABILITY_FAMILIES: dict[str, CapabilityFamilyDefinition[Any, Any]] = {
    "asset": CapabilityFamilyDefinition(
        name="asset",
        spec_type=AssetSpec,
        key=lambda spec: spec.key,
        provider_method="get_assets",
    ),
    "check": CapabilityFamilyDefinition(
        name="check",
        spec_type=AssetCheckSpec,
        key=lambda spec: (spec.asset_key, spec.name),
        provider_method="get_checks",
    ),
    "freshness_limit": CapabilityFamilyDefinition(
        name="freshness_limit",
        spec_type=FreshnessLimitSpec,
        key=lambda spec: spec.table.lower(),
    ),
    "publish_approval": CapabilityFamilyDefinition(
        name="publish_approval",
        spec_type=PublishApprovalSpec,
        key=lambda spec: spec.table.lower(),
    ),
    "resource": CapabilityFamilyDefinition(
        name="resource",
        spec_type=ResourceSpec,
        key=lambda spec: spec.name,
        provider_method="get_resources",
    ),
    "table_store": CapabilityFamilyDefinition(
        name="table_store",
        spec_type=TableStoreSpec,
        key=lambda spec: spec.name,
        provider_method="get_table_stores",
    ),
    "catalog": CapabilityFamilyDefinition(
        name="catalog",
        spec_type=CatalogSpec,
        key=lambda spec: spec.name,
        provider_method="get_catalogs",
    ),
    "catalog_scanner": CapabilityFamilyDefinition(
        name="catalog_scanner",
        spec_type=CatalogScannerSpec,
        key=lambda spec: spec.name,
        provider_method="get_catalog_scanners",
    ),
    "query_engine": CapabilityFamilyDefinition(
        name="query_engine",
        spec_type=QueryEngineSpec,
        key=lambda spec: spec.name,
        provider_method="get_query_engines",
    ),
    "read_only_query": CapabilityFamilyDefinition(
        name="read_only_query",
        spec_type=ReadOnlyQuerySpec,
        key=lambda spec: spec.name,
        provider_method="get_read_only_queries",
    ),
    "sql_write": CapabilityFamilyDefinition(
        name="sql_write",
        spec_type=SqlWriteSpec,
        key=lambda spec: spec.name,
        provider_method="get_sql_writers",
    ),
    "maintenance_executor": CapabilityFamilyDefinition(
        name="maintenance_executor",
        spec_type=MaintenanceExecutorSpec,
        key=lambda spec: spec.name,
        provider_method="get_maintenance_executors",
    ),
    "object_store": CapabilityFamilyDefinition(
        name="object_store",
        spec_type=ObjectStoreSpec,
        key=lambda spec: spec.name,
        provider_method="get_object_stores",
    ),
    "sling_connection": CapabilityFamilyDefinition(
        name="sling_connection",
        spec_type=SlingConnectionSpec,
        key=lambda spec: spec.name,
        provider_method="get_sling_connections",
    ),
    "backend_readiness": CapabilityFamilyDefinition(
        name="backend_readiness",
        spec_type=BackendReadinessSpec,
        key=lambda spec: spec.name,
        provider_method="get_backend_readiness",
    ),
    "access_policy_enforcer": CapabilityFamilyDefinition(
        name="access_policy_enforcer",
        spec_type=AccessPolicyEnforcerSpec,
        key=lambda spec: spec.name,
        provider_method="get_access_policy_enforcers",
    ),
    "security_advisor": CapabilityFamilyDefinition(
        name="security_advisor",
        spec_type=SecurityAdvisorSpec,
        key=lambda spec: spec.name,
        provider_method="get_security_advisor_checks",
    ),
    "evidence_profile_contribution": CapabilityFamilyDefinition(
        name="evidence_profile_contribution",
        spec_type=EvidenceProfileContributionSpec,
        key=lambda spec: spec.name,
        provider_method="get_evidence_profile_contributions",
    ),
    "quality_backend": CapabilityFamilyDefinition(
        name="quality_backend",
        spec_type=QualityBackendSpec,
        key=lambda spec: spec.name,
        provider_method="get_quality_backends",
    ),
    "maintenance_read_model": CapabilityFamilyDefinition(
        name="maintenance_read_model",
        spec_type=MaintenanceReadModelSpec,
        key=lambda spec: spec.name,
        provider_method="get_maintenance_read_models",
    ),
    "metadata_catalog": CapabilityFamilyDefinition(
        name="metadata_catalog",
        spec_type=MetadataCatalogSpec,
        key=lambda spec: spec.name,
        provider_method="get_metadata_catalogs",
    ),
    "lineage_sink": CapabilityFamilyDefinition(
        name="lineage_sink",
        spec_type=LineageSinkSpec,
        key=lambda spec: spec.name,
        provider_method="get_lineage_sinks",
    ),
    "governance_backend": CapabilityFamilyDefinition(
        name="governance_backend",
        spec_type=GovernanceBackendSpec,
        key=lambda spec: spec.name,
        provider_method="get_governance_backends",
    ),
    "authorization_policy_backend": CapabilityFamilyDefinition(
        name="authorization_policy_backend",
        spec_type=AuthorizationPolicyBackendSpec,
        key=lambda spec: spec.name,
        provider_method="get_authorization_policy_backends",
    ),
    "authentication_provider": CapabilityFamilyDefinition(
        name="authentication_provider",
        spec_type=AuthenticationProviderSpec,
        key=lambda spec: spec.name,
        provider_method="get_authentication_providers",
    ),
    "publish_target": CapabilityFamilyDefinition(
        name="publish_target",
        spec_type=PublishTargetSpec,
        key=lambda spec: spec.name,
        provider_method="get_publish_targets",
    ),
    "alert_sink": CapabilityFamilyDefinition(
        name="alert_sink",
        spec_type=AlertSinkSpec,
        key=lambda spec: spec.name,
        provider_method="get_alert_sinks",
    ),
    "alert_destination": CapabilityFamilyDefinition(
        name="alert_destination",
        spec_type=AlertDestinationSpec,
        key=lambda spec: spec.name,
        provider_method="get_alert_destinations",
    ),
    "export_destination": CapabilityFamilyDefinition(
        name="export_destination",
        spec_type=ExportDestinationSpec,
        key=lambda spec: spec.name,
        provider_method="get_export_destinations",
    ),
    "report_renderer": CapabilityFamilyDefinition(
        name="report_renderer",
        spec_type=ReportRendererSpec,
        key=lambda spec: spec.name,
        provider_method="get_report_renderers",
    ),
    "workbook_reader": CapabilityFamilyDefinition(
        name="workbook_reader",
        spec_type=WorkbookReaderSpec,
        key=lambda spec: spec.name,
        provider_method="get_workbook_readers",
    ),
    "issue_tracker": CapabilityFamilyDefinition(
        name="issue_tracker",
        spec_type=IssueTrackerSpec,
        key=lambda spec: spec.name,
        provider_method="get_issue_trackers",
    ),
    "connection_type": CapabilityFamilyDefinition(
        name="connection_type",
        spec_type=ConnectionTypeSpec,
        key=lambda spec: spec.name,
        provider_method="get_connection_types",
    ),
    "model_provider": CapabilityFamilyDefinition(
        name="model_provider",
        spec_type=ModelProviderSpec,
        key=lambda spec: spec.name,
        provider_method="get_model_providers",
    ),
    "model_server": CapabilityFamilyDefinition(
        name="model_server",
        spec_type=ModelServerSpec,
        key=lambda spec: spec.name,
        provider_method="get_model_servers",
    ),
    "project_host": CapabilityFamilyDefinition(
        name="project_host",
        spec_type=ProjectHostSpec,
        key=lambda spec: spec.name,
        provider_method="get_project_hosts",
    ),
    "private_network": CapabilityFamilyDefinition(
        name="private_network",
        spec_type=PrivateNetworkSpec,
        key=lambda spec: spec.name,
        provider_method="get_private_networks",
    ),
    "alert_source": CapabilityFamilyDefinition(
        name="alert_source",
        spec_type=AlertSourceSpec,
        key=lambda spec: spec.name,
        provider_method="get_alert_sources",
    ),
    "api_backend": CapabilityFamilyDefinition(
        name="api_backend",
        spec_type=ApiBackendSpec,
        key=lambda spec: spec.name,
        provider_method="get_api_backends",
    ),
    "secret_backend": CapabilityFamilyDefinition(
        name="secret_backend",
        spec_type=SecretBackendSpec,
        key=lambda spec: spec.name,
        provider_method="get_secret_backends",
    ),
    "schema_migrator": CapabilityFamilyDefinition(
        name="schema_migrator",
        spec_type=SchemaMigrationSpec,
        key=lambda spec: spec.name,
        provider_method="get_schema_migrators",
    ),
    "pipeline_validation": CapabilityFamilyDefinition(
        name="pipeline_validation",
        spec_type=PipelineValidationSpec,
        key=lambda spec: spec.name,
        provider_method="get_pipeline_validators",
    ),
    "schema_discovery": CapabilityFamilyDefinition(
        name="schema_discovery",
        spec_type=SchemaDiscoverySpec,
        key=lambda spec: spec.name,
        provider_method="get_schema_discovery_providers",
    ),
    "namespace_resolver": CapabilityFamilyDefinition(
        name="namespace_resolver",
        spec_type=NamespaceResolverSpec,
        key=lambda spec: spec.name,
        provider_method="get_namespace_resolvers",
    ),
    "pipeline_authoring": CapabilityFamilyDefinition(
        name="pipeline_authoring",
        spec_type=PipelineAuthoringSpec,
        key=lambda spec: spec.name,
        provider_method="get_pipeline_authoring_providers",
    ),
    "orchestrator_operations": CapabilityFamilyDefinition(
        name="orchestrator_operations",
        spec_type=OrchestratorOperationsSpec,
        key=lambda spec: spec.name,
        provider_method="get_orchestrator_operations_providers",
    ),
    "orchestrator_launcher": CapabilityFamilyDefinition(
        name="orchestrator_launcher",
        spec_type=OrchestratorLauncherSpec,
        key=lambda spec: spec.name,
        provider_method="get_orchestrator_launchers",
    ),
    "orchestrator_read_model": CapabilityFamilyDefinition(
        name="orchestrator_read_model",
        spec_type=OrchestratorReadModelSpec,
        key=lambda spec: spec.name,
        provider_method="get_orchestrator_read_models",
    ),
    "coordination_lock": CapabilityFamilyDefinition(
        name="coordination_lock",
        spec_type=CoordinationLockSpec,
        key=lambda spec: spec.name,
        provider_method="get_coordination_locks",
    ),
    "operation_control_store": CapabilityFamilyDefinition(
        name="operation_control_store",
        spec_type=OperationControlStoreSpec,
        key=lambda spec: spec.name,
        provider_method="get_operation_control_stores",
    ),
    "data_migration_source": CapabilityFamilyDefinition(
        name="data_migration_source",
        spec_type=DataMigrationSourceSpec,
        key=lambda spec: spec.name,
        provider_method="get_data_migration_sources",
    ),
    "observability_backend": CapabilityFamilyDefinition(
        name="observability_backend",
        spec_type=ObservabilityBackendSpec,
        key=lambda spec: spec.name,
        provider_method="get_observability_backends",
    ),
    "monitoring_source": CapabilityFamilyDefinition(
        name="monitoring_source",
        spec_type=MonitoringSourceSpec,
        key=lambda spec: spec.name,
        provider_method="get_monitoring_sources",
    ),
    "semantic_sink": CapabilityFamilyDefinition(
        name="semantic_sink",
        spec_type=SemanticSinkSpec,
        key=lambda spec: spec.name,
        provider_method="get_semantic_sinks",
    ),
    "connect_endpoint": CapabilityFamilyDefinition(
        name="connect_endpoint",
        spec_type=ConnectEndpointSpec,
        key=lambda spec: spec.name,
        provider_method="get_connect_endpoints",
    ),
    "connect_client": CapabilityFamilyDefinition(
        name="connect_client",
        spec_type=ConnectClientSpec,
        key=lambda spec: spec.name,
        provider_method="get_connect_clients",
    ),
    "regulated_surface": CapabilityFamilyDefinition(
        name="regulated_surface",
        spec_type=RegulatedSurfaceSpec,
        key=lambda spec: spec.name,
    ),
    "ui_contribution": CapabilityFamilyDefinition(
        name="ui_contribution",
        spec_type=UiContributionSpec,
        key=lambda spec: spec.name,
    ),
    "event_source": CapabilityFamilyDefinition(
        name="event_source",
        spec_type=EventSourceSpec,
        key=lambda spec: spec.name,
        provider_method="get_event_sources",
    ),
    "settings_store": CapabilityFamilyDefinition(
        name="settings_store",
        spec_type=SettingsStoreSpec,
        key=lambda spec: spec.name,
        provider_method="get_settings_stores",
    ),
    "data_product_evidence": CapabilityFamilyDefinition(
        name="data_product_evidence",
        spec_type=DataProductEvidenceSourceSpec,
        key=lambda spec: spec.name,
        provider_method="get_data_product_evidence_sources",
    ),
    "data_product_state_store": CapabilityFamilyDefinition(
        name="data_product_state_store",
        spec_type=DataProductStateStoreSpec,
        key=lambda spec: spec.name,
        provider_method="get_data_product_state_stores",
    ),
}


def capability_family(name: str) -> CapabilityFamilyDefinition[Any, Any]:
    """Return metadata for a canonical capability family."""
    try:
        return CAPABILITY_FAMILIES[name]
    except KeyError as exc:
        raise ValueError(f"Unknown capability family: {name}") from exc


def iter_provider_capabilities(provider: Any) -> list[tuple[str, list[Any]]]:
    """Return all capability specs exposed by a resource provider."""
    discovered: list[tuple[str, list[Any]]] = []
    for family_name, definition in CAPABILITY_FAMILIES.items():
        if definition.provider_method is None or not hasattr(provider, definition.provider_method):
            continue
        specs = definition.provider_specs(provider)
        if specs:
            discovered.append((family_name, specs))
    return discovered


def _relation_parts(relation: str) -> list[str]:
    return [part.strip('"`').lower() for part in relation.split(".")]


class _TableWriters:
    """The assets of one registry, found by key or by the table they write."""

    def __init__(self, assets: builtins.list[AssetSpec]) -> None:
        self.keys = {asset.key for asset in assets}
        self._written = {asset.key: written_tables(asset) for asset in assets}
        self._by_table: dict[str, builtins.list[tuple[builtins.list[str], str]]] = {}
        # Where an asset puts the rows it refused, which its checks do not vouch for.
        self._refused: set[tuple[str, str]] = set()
        for asset in assets:
            if refused := asset.metadata.get("rejected_rows_table"):
                self._refused.add((asset.key, str(refused).lower()))
            for table in self._written[asset.key]:
                parts = _relation_parts(table)
                self._by_table.setdefault(parts[-1], []).append((parts, asset.key))

    def of(self, table: str) -> builtins.list[str]:
        """Return the keys of the assets that write ``table``, in registration order.

        Schema and table are compared, so a catalogue prefix on either side is ignored.
        """
        wanted = _relation_parts(table)
        keys = []
        for parts, key in self._by_table.get(wanted[-1], ()):
            depth = min(len(wanted), len(parts), 2)
            if parts[-depth:] == wanted[-depth:]:
                keys.append(key)
        return list(dict.fromkeys(keys))

    def named(self, table_or_key: str) -> builtins.list[str]:
        """Return the asset with this key, else the assets that write this table."""
        return [table_or_key] if table_or_key in self.keys else self.of(table_or_key)

    def table(self, table_or_key: str) -> str:
        """Return the table a name stands for: what the asset with this key writes, else the name.

        An asset that writes several tables stands for none of them, so its key stays.
        """
        written = [
            table
            for table in self._written.get(table_or_key, ())
            if (table_or_key, table.lower()) not in self._refused
        ]
        return written[0] if len(written) == 1 else table_or_key

    def same(self, one: str, other: str) -> bool:
        """Return whether two names, each an asset's key or a table, mean one table."""
        first, second = (_relation_parts(self.table(name)) for name in (one, other))
        depth = min(len(first), len(second), 2)
        return first[-depth:] == second[-depth:]

    def filed_under(self, table_or_key: str) -> builtins.list[tuple[str, ...]]:
        """Return the names that runs may have filed work on a table under, for each writer.

        A run names the asset, and most people name the table. A table that no
        asset writes has one entry with the name itself. Where several assets write
        it, its own name does not tell whose work it was, so each has only its key.
        """
        table = self.table(table_or_key)
        names = (table_or_key, table, ".".join(_relation_parts(table)[-2:]))
        keys = [
            key for key in self.named(table_or_key) if (key, table.lower()) not in self._refused
        ]
        if len(keys) > 1:
            return [(key,) for key in keys]
        return [tuple(dict.fromkeys((key, *names))) for key in keys] or [
            tuple(dict.fromkeys(names))
        ]

    def check_key(self, asset_key: str, table: str, reader: str | None = None) -> str:
        """Return the key of the asset that writes ``table``, else ``asset_key``.

        A key that already names an asset wins. A table that no asset, or more
        than one, writes goes to ``reader``, which runs after all of them, and
        without one leaves the key as it was.
        """
        if asset_key in self.keys:
            return asset_key
        keys = self.of(table)
        if len(keys) == 1:
            return keys[0]
        return reader if reader in self.keys else asset_key

    def read_keys(self, table: str, otherwise: str | None) -> builtins.list[str]:
        """Return what an asset that reads ``table`` depends on.

        That is every asset that writes it: the table is complete only once all
        of them have run. ``otherwise`` wins when it already names an asset, and
        is used when nothing writes the table.
        """
        if otherwise in self.keys:
            return [str(otherwise)]
        return self.of(table) or ([otherwise] if otherwise else [])


def _bind_reads(asset: AssetSpec, writers: _TableWriters) -> AssetSpec:
    """Resolve the tables an asset reads into dependencies on the assets that write them."""
    if not asset.reads:
        return asset
    found = {
        table: [key for key in writers.read_keys(table, otherwise) if key != asset.key]
        for table, otherwise in asset.reads.items()
    }
    keys = list(dict.fromkeys(key for keys in found.values() for key in keys))
    metadata = {**asset.metadata, READS_METADATA: found}
    if unknown := sorted(set(keys) - writers.keys):
        declared = asset.metadata.get(EXTERNAL_DEPS_METADATA_KEY) or []
        metadata[EXTERNAL_DEPS_METADATA_KEY] = sorted({*declared, *unknown})
    return replace(asset, deps=list(dict.fromkeys([*asset.deps, *keys])), metadata=metadata)


def _bind_schedules(assets: list[AssetSpec]) -> list[AssetSpec]:
    """Put the assets without a schedule of their own on the project's, when it has one."""
    if not any(asset.run is not None for asset in assets):
        return assets
    from phlo.config.project import load_schedules_config
    from phlo.orchestrators.asset_schedules import bind_schedules

    return bind_schedules(assets, load_schedules_config().cron)


def _bind_freshness_limits(
    assets: list[AssetSpec], limits: list[FreshnessLimitSpec], writers: _TableWriters
) -> list[AssetSpec]:
    """Give each limit to every asset that writes its table, which is late once one of them is."""
    if not any(asset.run is not None for asset in assets):
        return assets
    from phlo.orchestrators.asset_schedules import bind_freshness_limits

    return bind_freshness_limits(
        assets, [(key, limit.hours) for limit in limits for key in writers.named(limit.table)]
    )


def _bind_approvals(
    assets: list[AssetSpec], approvals: list[PublishApprovalSpec], writers: _TableWriters
) -> list[AssetSpec]:
    """Tag every asset that writes a table which needs approval, for the adapters to hold."""
    if not approvals:
        return assets
    from phlo.wap_approval import approval_tags

    held = {key for approval in approvals for key in writers.named(approval.table)}
    return [
        replace(asset, tags={**asset.tags, **approval_tags(True)}) if asset.key in held else asset
        for asset in assets
    ]


def _bind_turned_off(assets: list[AssetSpec]) -> list[AssetSpec]:
    """Leave what someone turned off without a schedule, a watch or a limit."""
    if not any(asset.run is not None for asset in assets):
        return assets
    from phlo.orchestrators.turned_off import bind_turned_off

    return bind_turned_off(assets)


def _bind_check(check: AssetCheckSpec, writers: _TableWriters) -> AssetCheckSpec:
    if check.table is None:
        return check
    asset_key = writers.check_key(check.asset_key, check.table, check.reader)
    return check if asset_key == check.asset_key else replace(check, asset_key=asset_key)


def check_asset_key(asset_key: str, table: str | None) -> str:
    """Return the asset a check registered for ``asset_key`` and ``table`` belongs to."""
    if table is None:
        return asset_key
    return _GLOBAL_REGISTRY.table_writers().check_key(asset_key, table)


def assets_read_through(table: str, otherwise: str | None = None) -> list[str]:
    """Return the assets that a reader of ``table`` depends on.

    The same answer the registry gives for ``AssetSpec.reads``, for code that
    reports lineage while a run is going on.
    """
    return _GLOBAL_REGISTRY.table_writers().read_keys(table, otherwise)


@dataclass(slots=True)
class _Specs:
    """The specs of every family, and a number that no other state of any registry has."""

    families: dict[str, CapabilityFamily[Any, Any]] = field(
        default_factory=lambda: {
            name: definition.family() for name, definition in CAPABILITY_FAMILIES.items()
        }
    )
    revision: int = 0


_revisions = itertools.count(1)


@dataclass
class CapabilityRegistry:
    """Thread-safe in-memory registry for capability specifications."""

    _live: _Specs = field(default_factory=_Specs, init=False, repr=False)
    # What the code inside ``rebuilding`` reads and writes in place of the live specs.
    _draft: ContextVar[_Specs | None] = field(
        default_factory=lambda: ContextVar("capability_registry_draft", default=None),
        init=False,
        repr=False,
    )
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)

    @property
    def _specs(self) -> _Specs:
        return self._draft.get() or self._live

    @property
    def revision(self) -> int:
        """Return a counter that changes whenever any family's specs change."""
        return self._specs.revision

    @contextmanager
    def rebuilding(self) -> Generator[None]:
        """Start from an empty registry in this context, and put it in place at the end.

        Everyone else keeps reading the old specs until then, and for good when
        this fails: a server must not lose its sign-in rules while it reads a
        project's pipelines again.
        """
        draft = _Specs(revision=next(_revisions))
        token = self._draft.set(draft)
        try:
            yield
        finally:
            self._draft.reset(token)
        with self._lock:
            self._live = draft

    def register(self, family: str, spec: Any) -> None:
        """Register or replace a capability spec in a canonical family."""
        definition = capability_family(family)
        if not isinstance(spec, definition.spec_type):
            raise TypeError(
                f"Capability family '{family}' expects {definition.spec_type.__name__}, "
                f"got {type(spec).__name__}."
            )
        with self._lock:
            specs = self._specs
            specs.families[family].register(spec)
            specs.revision = next(_revisions)

    def list(self, family: str) -> builtins.list[Any]:
        """Return a snapshot list of registered specs for one family."""
        capability_family(family)
        with self._lock:
            specs = self._specs.families[family].list()
            limits = self._specs.families["freshness_limit"].list()
            approvals = self._specs.families["publish_approval"].list()
        if family == "asset":
            writers = _TableWriters(specs)
            assets = _bind_schedules([_bind_reads(spec, writers) for spec in specs])
            assets = _bind_freshness_limits(assets, limits, writers)
            return _bind_turned_off(_bind_approvals(assets, approvals, writers))
        if family == "check":
            writers = self.table_writers()
            return [_bind_check(spec, writers) for spec in specs]
        return specs

    def table_writers(self) -> _TableWriters:
        """Return which registered asset writes which table."""
        with self._lock:
            return _TableWriters(self._specs.families["asset"].list())

    def clear(self, family: str) -> None:
        """Remove all registered specs for one capability family."""
        capability_family(family)
        with self._lock:
            specs = self._specs
            specs.families[family].clear()
            specs.revision = next(_revisions)

    def clear_all(self) -> None:
        """Remove all specs from every capability family."""
        with self._lock:
            specs = self._specs
            for family in specs.families.values():
                family.clear()
            specs.revision = next(_revisions)


_GLOBAL_REGISTRY = CapabilityRegistry()


def get_capability_registry() -> CapabilityRegistry:
    """Return the process-global capability registry instance."""
    return _GLOBAL_REGISTRY


def register_capability(family: str, spec: Any) -> None:
    """Register a capability spec in the process-global registry."""
    _GLOBAL_REGISTRY.register(family, spec)


def clear_capabilities(family: str) -> None:
    """Clear one capability family from the process-global registry."""
    _GLOBAL_REGISTRY.clear(family)


def clear_all_capabilities() -> None:
    """Clear every capability family from the process-global registry."""
    _GLOBAL_REGISTRY.clear_all()
