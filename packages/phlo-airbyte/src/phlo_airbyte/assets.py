"""Airbyte connection assets.

``phlo_airbyte_connection`` declares a named, pre-existing Airbyte connection
plus its expected output tables. Dagster owns scheduling: the asset starts one
sync, polls it to a verified terminal state, and only then emits a
materialization carrying the job id, connection id, output tables, and
timestamps as lineage evidence. Source credentials stay in Airbyte's secret
store; phlo never stores them.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from phlo.capabilities import AssetSpec, IngestionSupport, MaterializeResult, RunSpec
from phlo.exceptions import PhloConfigError
from phlo.ingest_policies import resolve_ingest_policies
from phlo.logging import log_event
from phlo.retention import normalize_retention, retention_metadata

from phlo_airbyte.client import AirbyteClient
from phlo_airbyte.secrets import SecretLookup, reference_name

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping

    from phlo.capabilities.runtime import RuntimeContext

DEFAULT_CLIENT_ID = "${AIRBYTE_CLIENT_ID}"
DEFAULT_CLIENT_SECRET = "${AIRBYTE_CLIENT_SECRET}"

# Populated at decoration time and kept for the process lifetime. Cleared only
# by clear_airbyte_assets(), which tests and plugin reloads use to reset state.
# phlo triggers and observes an Airbyte sync but never mutates the connection, and
# the destination connector writes straight to its target, so phlo sees no rows
# before they are queryable.
AIRBYTE_INGESTION_SUPPORT = IngestionSupport(policy_application="none")

_AIRBYTE_ASSETS: list[AssetSpec] = []


def get_airbyte_assets() -> list[AssetSpec]:
    """Return registered Airbyte connection asset specifications."""
    return list(_AIRBYTE_ASSETS)


def clear_airbyte_assets() -> None:
    """Clear all registered Airbyte assets (for tests and plugin reloads)."""
    _AIRBYTE_ASSETS.clear()


def client_from_references(
    client_id: str = DEFAULT_CLIENT_ID,
    client_secret: str = DEFAULT_CLIENT_SECRET,
    *,
    lookup: SecretLookup | None = None,
) -> AirbyteClient:
    """Return a client signed in with the secrets the two references name."""
    lookup = lookup or SecretLookup()
    return AirbyteClient(
        lookup.resolve(client_id, what="airbyte: client_id"),
        lookup.resolve(client_secret, what="airbyte: client_secret"),
    )


def _validate_connection_config(connection_id: str, tables: list[str]) -> None:
    if not connection_id or not connection_id.strip():
        raise PhloConfigError(
            message="Airbyte connection assets require a connection_id",
            suggestions=["Copy the connection id from the Airbyte workspace."],
        )
    if not tables:
        raise PhloConfigError(
            message="Airbyte connection assets must declare their expected output tables",
            suggestions=[
                "List the tables the connection writes so downstream assets can depend on them."
            ],
        )


def _build_asset_run(
    *,
    connection_id: str,
    tables: list[str],
    client_factory: Callable[[], AirbyteClient],
    max_runtime_seconds: int,
) -> Callable[[RuntimeContext], Iterator[MaterializeResult]]:
    """Build the run callable that triggers and polls one Airbyte sync."""

    def run(runtime: RuntimeContext) -> Iterator[MaterializeResult]:
        logger = runtime.logger
        log_event(logger, "info", "starting_airbyte_sync", connection_id=connection_id)

        evidence = client_factory().run_sync(connection_id, timeout_seconds=max_runtime_seconds)

        log_event(
            logger,
            "info",
            "airbyte_sync_completed",
            job_id=evidence["job_id"],
            status=evidence["status"],
        )
        yield MaterializeResult(
            metadata={
                "airbyte_job_id": evidence["job_id"],
                "airbyte_connection_id": evidence["connection_id"],
                "airbyte_status": evidence["status"],
                "airbyte_joined_running_sync": evidence.get("joined_running_sync", False),
                "output_tables": tables,
                "airbyte_started_at": evidence.get("started_at"),
                "airbyte_ended_at": evidence.get("ended_at"),
                "airbyte_elapsed_seconds": evidence.get("elapsed_seconds"),
                "airbyte_rows_synced": evidence.get("rows_synced"),
                "rows_out": evidence.get("rows_synced"),
                "airbyte_bytes_synced": evidence.get("bytes_synced"),
                "source_state": {"job_id": evidence["job_id"], "status": evidence["status"]},
            },
            status="ok",
        )

    return run


def phlo_airbyte_connection(
    connection_id: str,
    tables: list[str],
    group: str,
    *,
    name: str | None = None,
    destination: str = "iceberg",
    description: str | None = None,
    max_runtime_seconds: int = 3600,
    max_retries: int = 1,
    retry_delay_seconds: int = 60,
    cron: str | None = None,
    client_id: str = DEFAULT_CLIENT_ID,
    client_secret: str = DEFAULT_CLIENT_SECRET,
    client_factory: Callable[[], AirbyteClient] | None = None,
    on_schema_change: str | None = None,
    pii: Mapping[str, str] | None = None,
    retention: Mapping[str, Any] | None = None,
    approve: bool = False,
    change_tracking: bool | Mapping[str, Any] | None = None,
) -> AssetSpec:
    """Register an Airbyte connection asset and return its specification.

    ``pii``, ``on_schema_change``, ``approve`` and ``change_tracking`` are shared
    ingestion policies.
    Airbyte declares that phlo never sees its rows (see
    ``AIRBYTE_INGESTION_SUPPORT``), so the shared resolver refuses them from that
    declaration. Raises: PhloConfigError when set.

    ``retention`` is the opt-in data retention policy, for example
    ``{"column": "event_ts", "keep": "400d"}``. It applies to every landed table in
    ``tables``, which therefore all need that column; rows older than ``keep`` are
    deleted by the scheduled retention job or ``phlo retention run``, after Airbyte
    has written them. Omitted, nothing is ever deleted.

    ``connection_id`` must reference a connection that already exists in the
    Airbyte workspace; phlo triggers and observes the sync but never mutates
    Airbyte configuration.

    ``client_id`` and ``client_secret`` are references to project secrets, by
    default ``${AIRBYTE_CLIENT_ID}`` and ``${AIRBYTE_CLIENT_SECRET}``; they are
    read when the run starts. The Airbyte phlo calls is the ``AIRBYTE_API_URL``
    setting (Airbyte Cloud unless set). Raises: PhloConfigError when either is
    not a ``${NAME}`` reference.
    """
    resolve_ingest_policies(
        provider="airbyte",
        support=AIRBYTE_INGESTION_SUPPORT,
        pii=pii,
        on_schema_change=on_schema_change,
        approve=approve,
        change_tracking=change_tracking,
    )
    _validate_connection_config(connection_id, tables)
    for label, reference in (("client_id", client_id), ("client_secret", client_secret)):
        if reference_name(reference) is None:
            raise PhloConfigError(
                message=f"Airbyte {label} must be a secret reference such as "
                f"{DEFAULT_CLIENT_ID if label == 'client_id' else DEFAULT_CLIENT_SECRET}",
                suggestions=["Store it with `phlo secrets set` and name it here as ${NAME}"],
            )

    def signed_in_client() -> AirbyteClient:
        return client_from_references(client_id, client_secret)

    retention_policy = normalize_retention(retention)
    asset_name = name or connection_id[:8]
    asset_key = f"{group}.{asset_name}"
    spec = AssetSpec(
        key=asset_key,
        group=group,
        description=description
        or f"Airbyte sync for connection {connection_id} landing {', '.join(tables)}",
        kinds={"airbyte", "ingestion"},
        tags={
            "provider": "airbyte",
            "asset_type": "ingestion",
            "source": "airbyte",
            "destination": destination,
        },
        metadata={
            "provider": "airbyte",
            "airbyte_connection_id": connection_id,
            "output_tables": tables,
            "destination": destination,
            "group": group,
            **retention_metadata(retention_policy, tables),
        },
        partitions=None,  # Airbyte keeps its own position; no sync belongs to a day.
        resources=set(),
        run=RunSpec(
            fn=_build_asset_run(
                connection_id=connection_id,
                tables=tables,
                client_factory=client_factory or signed_in_client,
                max_runtime_seconds=max_runtime_seconds,
            ),
            # Later than the wait for the sync, whose error says more.
            max_runtime_seconds=max_runtime_seconds + 120,
            max_retries=max_retries,
            retry_delay_seconds=retry_delay_seconds,
            cron=cron,
            freshness_hours=None,
        ),
        checks=[],
    )
    _AIRBYTE_ASSETS.append(spec)
    return spec
