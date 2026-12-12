# Plugin API reference

Phlo plugins are Python classes discovered through entry points. Base classes are exported from `phlo.plugins.base`.

## Plugin

`Plugin` is the base class. Subclasses implement the `metadata` property.

| Member | Type | Meaning |
| --- | --- | --- |
| `metadata` | `PluginMetadata` property | Plugin identity and metadata. |
| `initialize` | `(config: dict[str, Any]) -> None` | Initialise plugin state. |
| `cleanup` | `() -> None` | Release plugin state. |

`PluginMetadata` contains `name`, `version`, `plugin_api`, `description`, `author`, `license`, `homepage`, `tags`, `dependencies`, and capability support metadata.

## Plugin API version

`phlo.plugins.base.PLUGIN_API_VERSION` is the version of the plugin contracts on this page, as `MAJOR.MINOR` (currently `1.0`). The major number changes only when a contract changes incompatibly, and the minor number when one grows.

Each plugin declares the versions it works with as a version range in `PluginMetadata.plugin_api`, normally from the version it was written against up to the next major:

```python
PluginMetadata(name="mydb", version="0.1.0", plugin_api=">=1.0,<2")
```

`service_plugin_class` and `cli_command_plugin_class` take the same `plugin_api` argument. Discovery refuses an installed plugin whose range is empty, unreadable, or excludes the running version. The plugin is not loaded, and discovery reports `plugin_api_undeclared`, `plugin_api_invalid` or `plugin_api_incompatible` with the plugin name and both versions; strict discovery raises `PluginDiscoveryError` with that reason. Upgrade or pin the plugin package to fix it. The [stability policy](stability-policy.md) says when the version changes.

## Provider plugin classes

### ServicePlugin

`ServicePlugin` provides container-backed infrastructure.

| Member | Type | Meaning |
| --- | --- | --- |
| `service_definition` | `dict[str, Any]` property | Service declaration. |
| `category` | `str` property | Service category. |
| `is_default` | `bool` property | Whether the service is default. |
| `profile` | `str \| None` property | Optional profile. |
| `requires_capabilities` | `list[str]` property | Required capabilities. |
| `optional_capabilities` | `list[str]` property | Optional capabilities. |
| `get_compose_fragment` | `() -> dict[str, Any]` | Compose fragment. |
| `get_files` | `() -> list[dict[str, str]]` | Initialisation files. |
| `get_dependencies` | `() -> list[str]` | Service dependencies. |

`PackageYamlServicePlugin` is the service subclass that reads a package service declaration.

### SourceConnectorPlugin

| Member | Type | Meaning |
| --- | --- | --- |
| `fetch_data` | `(config: dict[str, Any]) -> Iterator[dict[str, Any]]` | Fetch source records. |
| `get_schema` | `(config: dict[str, Any]) -> dict[str, str] \| None` | Return source schema. |
| `test_connection` | `(config: dict[str, Any]) -> bool` | Test source connectivity. |

### QualityCheckPlugin

`QualityCheckPlugin[TQualityCheck]` creates provider-specific checks.

| Member | Type | Meaning |
| --- | --- | --- |
| `create_check` | `(*args: Any, **kwargs: Any) -> TQualityCheck` | Build a quality check. |

### QualityProviderPlugin

| Member | Type | Meaning |
| --- | --- | --- |
| `get_decorator` | `() -> Callable` | Return the provider decorator. |
| `get_check_classes` | `() -> dict[str, type]` | Return named check classes. |
| `get_schema_extractor` | `() -> Any \| None` | Return schema extractor. |
| `get_schema_base_import` | `() -> tuple[str, str] \| None` | Return schema import. |
| `render_schema_field` | `(...) -> str` | Render a schema field. |
| `render_schema_module` | `(...) -> str` | Render a schema module. |
| `get_reconciliation_checks` | `() -> dict[str, type] \| None` | Return reconciliation checks. |
| `build_checks_from_rules` | `(rules: list[Any]) -> list[Any] \| None` | Convert neutral rules. |

### IngestionProviderPlugin

| Member | Type | Meaning |
| --- | --- | --- |
| `get_decorator` | `() -> Callable` | Return the ingestion decorator. |
| `get_asset_retriever` | `() -> Callable[[], list[Any]]` | Return the asset registry accessor. |
| `check_workflow` | `(workflow: IngestionWorkflow) -> Iterable[WorkflowFinding]` | Optional. Check the assets one workflow file defined with this provider; `error` findings make it invalid, `warning` findings are shown. Shared validation has already imported the file and checked cron expressions. |

### TransformationProviderPlugin

| Member | Type | Meaning |
| --- | --- | --- |
| `get_asset_retriever` | `() -> Callable[[], list[Any]]` | Return transformation assets. |
| `get_cli_plugin` | `() -> Any \| None` | Return an optional CLI plugin. |
| `get_compiler` | `() -> Any \| None` | Return an optional compiler. |
| `get_manifest_loader` | `() -> Any \| None` | Return an optional manifest loader. |

### CatalogPlugin

| Member | Type | Meaning |
| --- | --- | --- |
| `targets` | `list[str]` property | Engine targets. |
| `catalog_name` | `str` property | Catalog identifier. |
| `get_properties` | `() -> dict[str, Any]` | Catalog properties. |
| `supports_target` | `(target: str) -> bool` | Check engine support. |

### GovernancePlugin

| Member | Type | Meaning |
| --- | --- | --- |
| `list_policies` | `(*, table_name: str \| None) -> list[dict[str, Any]]` | List policies. |
| `apply_policy` | `(*, policy: AccessPolicy) -> None` | Apply a policy. |
| `revoke_policy` | `(*, policy_id: str) -> None` | Revoke a policy. |
| `check_access` | `(*, principal: str, table_name: str, action: str) -> bool` | Check access. |
| `get_masking_rules` | `(*, table_name: str) -> list[dict[str, Any]]` | Return masking rules. |
| `get_row_filters` | `(*, table_name: str) -> list[dict[str, Any]]` | Return row filters. |
| `get_data_classifications` | `() -> Iterable[dict[str, Any]]` | Return classifications. |

### AssetProviderPlugin

| Member | Type | Meaning |
| --- | --- | --- |
| `requires_capabilities` | `list[str]` property | Required capabilities. |
| `optional_capabilities` | `list[str]` property | Optional capabilities. |
| `get_assets` | `() -> Iterable[AssetSpec]` | Return asset specs. |
| `get_checks` | `() -> Iterable[AssetCheckSpec]` | Return check specs. |

### ResourceProviderPlugin

| Member | Type | Meaning |
| --- | --- | --- |
| `requires_capabilities` | `list[str]` property | Required capabilities. |
| `optional_capabilities` | `list[str]` property | Optional capabilities. |
| `get_resources` | `() -> Iterable[ResourceSpec]` | Return resource specs. |
| `get_table_stores` | `() -> Iterable[TableStoreSpec]` | Return table stores. |
| `get_catalogs` | `() -> Iterable[CatalogSpec]` | Return catalogs. |
| `get_event_sources` | `() -> Iterable[EventSourceSpec]` | Return what `/v1/events` can observe: a run source (`locations()`, `list_runs(limit)`) or a ref health source (`probe_ref(ref)`). `metadata["service_id"]` names the service it reports on. |
| `get_query_engines` | `() -> Iterable[QueryEngineSpec]` | Return query engines. |
| `get_read_only_queries` | `() -> Iterable[ReadOnlyQuerySpec]` | Return read-only query paths, named like the query engine they serve. |

The class also defines provider accessors for maintenance executors, object stores, quality backends, metadata catalogs, lineage sinks, governance backends, authentication providers, publish targets, alert sinks, alert destinations, export destinations, alert sources, API backends, secret backends, schema migrators, data migration sources, observability backends, monitoring sources, semantic sinks, security advisor checks, and `phlo connect` endpoints and clients. Their names are `get_maintenance_executors`, `get_object_stores`, `get_quality_backends`, `get_maintenance_read_models`, `get_metadata_catalogs`, `get_lineage_sinks`, `get_governance_backends`, `get_authorization_policy_backends`, `get_authentication_providers`, `get_publish_targets`, `get_alert_sinks`, `get_alert_destinations`, `get_export_destinations`, `get_alert_sources`, `get_api_backends`, `get_secret_backends`, `get_schema_migrators`, `get_data_migration_sources`, `get_observability_backends`, `get_monitoring_sources`, `get_semantic_sinks`, `get_security_advisor_checks`, `get_connect_endpoints`, and `get_connect_clients`.

`get_semantic_sinks` returns `SemanticSinkSpec` entries for BI tools that take the project's semantic models (`semantic/*.yml`) as their own datasets. The provider implements `phlo.semantic.sinks.SemanticSink`: `publish(layer, dry_run=False)` makes the tool match the layer and returns a `SemanticPublishReport`, and raises `SemanticSinkUnavailable` when the tool cannot be used. `phlo.semantic.compiler.build_dataset(layer, model, dialect)` flattens one semantic model into a SELECT and metric expressions in the tool's SQL dialect, so a sink only maps them into the tool. `phlo semantic publish` calls every installed sink; core names none.

`get_monitoring_sources` returns `MonitoringSourceSpec` entries, one per monitoring tool the package brings. The provider implements whichever optional protocols its tool supports: `MonitoringLinks` (`dashboard_links`, `logs_query_link`, `metrics_query_link`) for links into the tool's own UI, and `LogReader` (`log_store_status`, `read_logs`, `log_labels`) for reading the logs it has collected. Core names no monitoring tool: the default observability backend gathers links from every installed source, and `/api/v1/logs` reads through the one source that reads logs (the `store` query parameter chooses when a project has several). A reader raises `LogStoreUnavailableError` when its store cannot be reached and `LogStoreResponseError` when it answers with something unusable. `ServiceWebAddress` builds browser links from a service's public URL or published port.

`get_access_policy_enforcers` returns `AccessPolicyEnforcerSpec` entries declaring that the engine enforces the project's `access_policies` (column masks and row filters). The provider has a `validate(policies)` method that raises `ValueError` naming the `access_policies` key for what only the engine can check, such as its SQL dialect; the engine's service plugin renders the policies into its own files through `generate_service_files`. Core never names the engine and fails with an error derived from this capability when the key is set and the selected `query_engine` is not among the declared enforcers (matched by spec name); only that engine's `validate` runs. An engine without a per-user model may instead apply the policies to everyone on its shared read paths, as `phlo-duckdb` does. Each spec may declare `surfaces`, `AccessPolicySurface(name, description, applies_to)` entries saying where the engine applies the policies and to whom: `listed_users` (the entry's users), `everyone` (a service identity, such as a preview server) or `nobody` (raw reads, such as pipelines); Observatory's Access tab shows them, and a spec without surfaces is shown as one `listed_users` surface named after it. A `query_engine` provider whose `preview` applies the policies itself sets `previews_apply_access_policies = True`; otherwise Observatory refuses a raw table preview of a protected table.

`get_security_advisor_checks` returns `SecurityAdvisorSpec` entries whose provider has an `advise(context)` method. It returns `AdvisorCheck` results for the provider's own service, built from `phlo.security.advisor` (`ok`, `finding` and `not_applicable`). `phlo doctor --security` runs it read-only, so it must only read `context` and must not contact a running service.

### OrchestratorAdapterPlugin

| Member | Type | Meaning |
| --- | --- | --- |
| `exec_service_name` | `() -> str \| None` | Optional execution service. |
| `build_definitions` | `(...) -> Any` | Build orchestrator definitions. |

### CliCommandPlugin

| Member | Type | Meaning |
| --- | --- | --- |
| `get_cli_commands` | `() -> list[click.Command]` | Return CLI commands. |

## Runtime capability interfaces

Runtime capability interfaces live in `phlo.capabilities.interfaces`, not in the plugin base package. Plugins provide implementations through provider specifications and entry points.

## Hook interfaces

`HookProvider` defines `get_hooks() -> Iterable[HookRegistration]`. `HookHandler` defines `handle_event(event: HookEvent) -> None`. `AsyncHookHandler` defines `handle_event_async(event: HookEvent) -> None`. `HookPlugin` combines `Plugin` and `HookProvider`.

`HookFilter` and `HookRegistration` are dataclasses. `FailurePolicy` is the string enum used by hook registrations.

## Entry point registration

Declare plugin classes in `pyproject.toml` entry-point groups:

| Plugin type | Group |
| --- | --- |
| Source | `phlo.plugins.sources` |
| Quality | `phlo.plugins.quality` |
| Service | `phlo.plugins.services` |
| CLI | `phlo.plugins.cli` |
| Hook | `phlo.plugins.hooks` |
| Catalog | `phlo.plugins.catalogs` |
| Asset | `phlo.plugins.assets` |
| Resource | `phlo.plugins.resources` |
| Orchestrator | `phlo.plugins.orchestrators` |

Discovery validates each entry point against the expected plugin base class.
