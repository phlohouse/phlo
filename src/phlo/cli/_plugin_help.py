"""Import-free root help for the bundled CLI extensions.

Only installed, enabled entry points contribute help. Third-party extensions
without a bundled description remain available by name and through ``commands``.
The command-contract test checks these descriptions against their Click owners.
"""

from importlib.metadata import EntryPoint

from phlo.config.settings import get_settings
from phlo.plugins.discovery._entry_points import entry_points_for_group
from phlo.plugins.discovery._plugin_loading import is_plugin_allowed

# Key by entry-point target, not its alias: an unrelated extension may reuse a name.
_HELP = {
    "phlo_openmetadata.cli_plugin:OpenMetadataCliPlugin": {
        "openmetadata": "Manage OpenMetadata integration (optional): check health and sync catalog tables and dbt documentation."
    },
    "phlo_postgrest.cli_plugin:PostgrestCliPlugin": {
        "postgrest": "PostgREST API management commands."
    },
    "phlo_dbt.cli_plugin:DbtCliPlugin": {
        "dbt": "Dbt commands (adopt, compile, run, test, portability, publishing)."
    },
    "phlo_transform.cli_plugin:TransformCliPlugin": {
        "transform": "Phlo Transform workspace commands (check, plan, run, test, lineage)."
    },
    "phlo_polaris.cli_plugin:PolarisCliPlugin": {
        "polaris": "Manage the Polaris catalog service (status, bootstrap, migration)."
    },
    "phlo_sling.cli_plugin:SlingCliPlugin": {"sling": "Sling replication commands."},
    "phlo_monitor.cli_plugin:MonitorCliPlugin": {
        "monitor": "Watch the lakehouse live: services, assets, pipelines and runs."
    },
    "phlo_airbyte.cli_plugin:AirbyteCliPlugin": {
        "airbyte": "Check your Airbyte, list its connections, or run one sync."
    },
    "phlo_fivetran.cli_plugin:FivetranCliPlugin": {
        "fivetran": "Fivetran connections: list them, show their tables and status, sync one."
    },
    "phlo_pandera.cli_plugin:PanderaCliPlugin": {
        "schema": "Manage Pandera schemas and schema validation.",
        "validate-schema": "Validate a Pandera schema file for valid DataFrameModel syntax, field descriptions, constraints, and type annotations; exits 0 when valid and 1 when issues are found.",
        "validate-workflow": "Validate ingestion workflow files with the ingestion provider that defines them (DLT, Sling, files or any installed provider); exits 0 when valid and 1 when issues are found.",
    },
    "phlo_minio.cli_plugin:MinioCliPlugin": {
        "minio": "Run MinIO client (mc) commands inside the project service container."
    },
    "phlo_hasura.cli_plugin:HasuraCliPlugin": {"hasura": "Hasura GraphQL metadata management CLI."},
    "phlo_nessie.cli_plugin:NessieCliPlugin": {
        "catalog": "Manage the lakehouse catalog (Nessie-backed).",
        "branch": "Manage Nessie branches for data versioning.",
    },
    "phlo_dagster.cli_plugin:DagsterCliPlugin": {
        "dev": "Start the Dagster development server for your workflows.",
        "status": "Show current state of assets, jobs, and services: asset materialization status and freshness, service health (Dagster, Trino, MinIO, Nessie), with color-coded indicators.",
        "backfill": "Run asset materialization across a date range with parallel execution.",
        "materialize": "Materialize Dagster assets via the configured container backend.",
    },
    "phlo_airflow.cli_plugin:AirflowCliPlugin": {
        "materialize": "Materialize assets by running their Airflow DAGs.",
        "status": "Show the latest Airflow run of each phlo asset.",
    },
    "phlo_lineage.cli_plugin:LineageCliPlugin": {
        "lineage": "Asset dependency and lineage visualization commands."
    },
    "phlo_kafka.cli_plugin:KafkaCliPlugin": {
        "kafka": "Interact with the Kafka broker (status, topics)."
    },
    "phlo_mcp.cli_plugin:McpCliPlugin": {"mcp": "Run and inspect the Phlo MCP server."},
    "phlo_trino.cli_plugin:TrinoCliPlugin": {
        "trino": "Run the Trino shell or a Trino-specific helper command."
    },
    "phlo_alerting.cli_plugin:AlertingCliPlugin": {"alerts": "Alert management and configuration."},
    "phlo_clickhouse.cli_plugin:ClickHouseCliPlugin": {
        "clickhouse": "Query and inspect the ClickHouse data plane service."
    },
    "phlo_duckdb.cli_plugin:DuckDBCliPlugin": {
        "duckdb": "Query the lake with DuckDB and check SQL portability."
    },
    "phlo_postgres.cli_plugin:PostgresCliPlugin": {
        "postgres": "Run psql or PostgreSQL helper commands against the project database."
    },
    "phlo_clickstack.cli_plugin:ClickStackCliPlugin": {
        "clickstack": "Query and inspect the ClickStack service."
    },
    "phlo_catalog_plugin.cli_plugin:CatalogCliPlugin": {
        "catalogue": "Manage and synchronize the Phlo data catalogue."
    },
}


# Extensions whose commands drive one orchestrator: only the active
# orchestrator's are offered (see ``phlo.cli.main._add_plugin_commands``).
_ORCHESTRATOR = {
    "phlo_dagster.cli_plugin:DagsterCliPlugin": "dagster",
    "phlo_airflow.cli_plugin:AirflowCliPlugin": "airflow",
}


def _offered(entry_point: EntryPoint) -> bool:
    if not is_plugin_allowed(entry_point.name):
        return False
    bound = _ORCHESTRATOR.get(entry_point.value)
    if bound is None:
        return True
    from phlo.orchestrators.selection import active_orchestrator_name

    return bound == active_orchestrator_name()


def get_plugin_help() -> dict[str, str]:
    """Read installation metadata without loading a provider."""
    settings = get_settings()
    result: dict[str, str] = {}
    if not settings.plugins_enabled:
        return result
    for entry_point in entry_points_for_group("phlo.plugins.cli"):
        if not _offered(entry_point):
            continue
        for name, description in _HELP.get(entry_point.value, {}).items():
            result.setdefault(name, description)
    return result


def plugins_providing(command: str) -> set[str]:
    """Names of the installed, enabled entry points whose bundled help lists ``command``."""
    settings = get_settings()
    if not settings.plugins_enabled:
        return set()
    return {
        entry_point.name
        for entry_point in entry_points_for_group("phlo.plugins.cli")
        if _offered(entry_point) and command in _HELP.get(entry_point.value, {})
    }
