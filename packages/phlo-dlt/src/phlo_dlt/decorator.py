"""Core ingestion decorator for DLT-based data pipelines.

This module provides the primary ``@phlo_ingestion`` decorator used to define
DLT-based data ingestion pipelines in phlo. It handles asset registration,
validation configuration, merge strategy setup, and runtime execution.

Public entry points are ``phlo_ingestion`` (the registration decorator) along
with ``get_ingestion_assets`` and ``clear_ingestion_assets``, which manage the
global ``_INGESTION_ASSETS`` registry. Internal helpers validate unique keys
and merge configuration, build merge defaults, and resolve the table-store
capability for each run.

The decorator integrates with phlo's capability system for table store resolution,
supports write-audit-publish (WAP) patterns with strict validation, and provides
comprehensive Pandera schema validation.

See Also:
    - :mod:`phlo_dlt.executor`: DltIngester implementation
    - :mod:`phlo_dlt.pandera_checks`: Validation logic
    - :mod:`phlo_dlt.registry`: TableConfig definition
    - :mod:`phlo.capabilities`: Capability resolution system

Example:
    ```python
    from phlo_dlt import phlo_ingestion
    from domains.raw.schemas import UserSchema

    @phlo_ingestion(
        table_name="users",
        unique_key="user_id",
        group="raw",
        validation_schema=UserSchema,
        merge_strategy="merge",
        cron="0 */6 * * *",
        validate=True,
        strict_validation=True,
    )
    def load_users(partition_date: str):
        # Return DLT source or data
        return rest_api_source(...)

    # Get all registered assets
    from phlo_dlt.decorator import get_ingestion_assets
    assets = get_ingestion_assets()
    ```

"""

from __future__ import annotations

from contextvars import ContextVar
from datetime import timedelta
from typing import TYPE_CHECKING, Any, Literal, cast

from phlo.capabilities import (
    AssetCheckSpec,
    AssetSpec,
    MaterializeResult,
    PartitionSpec,
    RunResult,
    RunSpec,
    configured_capability_name,
    list_capabilities,
    resolve_capability,
)
from phlo.capabilities.runtime import RuntimeContext, routing_from_context
from phlo.capabilities.specs import IsolatedWriteSpec
from phlo.contracts import SLA, Consumer, normalize_consumers, serialize_consumers, serialize_sla
from phlo.exceptions import PhloConfigError
from phlo.ingest_policies import OnSchemaChange, resolve_ingest_policies
from phlo.ingest_policies.pii import declared_column_names
from phlo.ingest_policies.rejected_rows import REJECTED_CHECK_NAME, rejected_table_name
from phlo.logging import log_event
from phlo.retention import normalize_retention, retention_metadata
from phlo.run_evidence.declared import evidence_providers_tag
from phlo.table_checks import schema_checks, table_checks_metadata
from phlo.wap_approval import approval_tags

from phlo_dlt.dlt_helpers import (
    get_branch_from_context,
    get_catalog_system_from_context,
    get_write_branch_from_context,
    with_load_columns,
)
from phlo_dlt.evidence import EVIDENCE_PROVIDER
from phlo_dlt.executor import (
    DomainQualityValidationError,
    domain_check_names,
    validate_runtime_options,
)
from phlo_dlt.pandera_checks import EVIDENCE_PROVIDER as PANDERA_EVIDENCE_PROVIDER
from phlo_dlt.pandera_checks import (
    PANDERA_CONTRACT_CHECK_NAME,
    PanderaContractValidationError,
)
from phlo_dlt.registry import DLT_INGESTION_SUPPORT, TableConfig

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping, Sequence

    import pandas as pd
    from phlo.operations.parquet_validation import ValidationMode

_INGESTION_ASSETS: list[AssetSpec] = []
# Set while another package builds a DLT-backed asset it registers itself.
_CAPTURED_ASSETS: ContextVar[list[AssetSpec] | None] = ContextVar(
    "phlo_dlt_captured_assets", default=None
)


def get_ingestion_assets() -> list[AssetSpec]:
    """Return registered ingestion asset specifications.

    Retrieves a shallow copy of all ingestion assets registered via the
    ``@phlo_ingestion`` decorator; modifying the returned list does not affect
    the internal registry. Used by plugin interfaces and asset discovery systems.

    Example:
        ```python
        from phlo_dlt.decorator import get_ingestion_assets

        assets = get_ingestion_assets()
        for asset in assets:
            print(f"Asset key: {asset.key}, Group: {asset.group}")
        ```

    See Also:
        :func:`clear_ingestion_assets`: Clear the asset registry
        :func:`phlo_ingestion`: Decorator that registers assets

    """
    return list(_INGESTION_ASSETS)


def clear_ingestion_assets() -> None:
    """Clear all registered ingestion asset specifications.

    Removes all ingestion assets from the internal registry. This is
    primarily used during testing, plugin reloads, or when dynamically
    reconfiguring the ingestion system.

    Warning:
        This operation is destructive and cannot be undone. Assets
        must be re-registered by re-importing modules with ``@phlo_ingestion``
        decorators.

    Example:
        ```python
        from phlo_dlt.decorator import clear_ingestion_assets, get_ingestion_assets

        # Clear all assets
        clear_ingestion_assets()
        assert len(get_ingestion_assets()) == 0
        ```

    See Also:
        :func:`get_ingestion_assets`: Retrieve registered assets

    """
    _INGESTION_ASSETS.clear()


def build_ingestion_asset(func: Callable[..., Any], **options: Any) -> AssetSpec:
    """Build a DLT-backed ingestion asset without registering it as a DLT asset.

    Takes the same options as :func:`phlo_ingestion`. Packages that load
    through the DLT engine but own their assets (``phlo-files``) use it, so
    every ingestion policy behaves exactly as it does for ``phlo.ingest.dlt``.
    """
    captured: list[AssetSpec] = []
    token = _CAPTURED_ASSETS.set(captured)
    try:
        phlo_ingestion(**options)(func)
    finally:
        _CAPTURED_ASSETS.reset(token)
    if len(captured) != 1:
        raise RuntimeError("phlo_ingestion did not build exactly one asset")
    return captured[0]


def _validate_unique_key_in_schema(unique_key: str, schema: type[Any] | None) -> None:
    """Validate that the configured unique key is a column the schema declares or inherits.

    Raises: PhloConfigError when a schema is provided and `unique_key` is not
    among its columns.
    """
    if schema is None:
        return
    if unique_key not in declared_column_names(schema):
        raise PhloConfigError(
            message=f"unique_key '{unique_key}' not found in schema {schema.__name__}",
            suggestions=[
                f"Add `{unique_key}` to {schema.__name__} schema annotations",
                "Or update unique_key to match an existing schema field",
            ],
        )


def _default_merge_config(
    merge_strategy: str,
    merge_config: dict[str, Any] | None,
) -> dict[str, Any]:
    """Build merge configuration defaults for the selected strategy.

    Copies the user-supplied `merge_config`, then applies defaults per strategy:
    `append` disables deduplication, while `merge` enables it with the `last`
    deduplication method unless already set.
    """
    config = merge_config.copy() if merge_config else {}

    if merge_strategy == "append":
        config.setdefault("deduplication", False)
    elif merge_strategy == "merge":
        config.setdefault("deduplication", True)
        config.setdefault("deduplication_method", "last")

    return config


def _resolve_table_store_capability(context: RuntimeContext) -> tuple[Any, str]:
    """Resolve the effective table-store capability for an ingestion run.

    Queries the phlo capability system for a table-store provider matching the
    runtime context, honouring capability overrides in the runtime context, the
    ``PHLO_DEFAULT_CAPABILITIES`` environment variable, then the registry
    default, in that order.

    Raises: PhloConfigError when the configured provider is not installed, when
    multiple providers are available but none was selected, or when no providers
    are installed.

    Example:
        ```python
        from phlo_dlt.decorator import _resolve_table_store_capability
        from phlo.capabilities.runtime import RuntimeContext

        context = RuntimeContext(...)
        store, name = _resolve_table_store_capability(context)
        print(f"Using table store: {name}")
        ```

    See Also:
        :mod:`phlo.capabilities`: Capability resolution system
        :func:`phlo.capabilities.resolve_capability`: Core resolution logic

    """
    from phlo.application.discovery import discover_capabilities

    discover_capabilities()
    resolution = resolve_capability("table_store", runtime=context)
    if resolution is not None:
        return resolution.provider, resolution.name

    available = list_capabilities("table_store")
    configured_name = configured_capability_name("table_store", runtime=context)
    if configured_name:
        raise PhloConfigError(
            message=f"Configured table_store '{configured_name}' is not installed",
            suggestions=[
                f"Install the '{configured_name}' table_store provider",
                f"Or update PHLO_DEFAULT_CAPABILITIES / phlo/capability/table_store to one of: {available}",
            ],
        )
    if available:
        raise PhloConfigError(
            message="Multiple table_store packages are installed but none was selected",
            suggestions=[
                f'Set PHLO_DEFAULT_CAPABILITIES={{"table_store": "{available[0]}"}}',
                "Or set pipeline tag phlo/capability/table_store=<provider>",
                'Or set asset capability_overrides={"table_store": "<provider>"}',
            ],
        )
    raise PhloConfigError(
        message="No table_store capability is installed",
        suggestions=["Install a table-store package such as phlo-iceberg or phlo-delta"],
    )


def _ingestion_partition(runtime: RuntimeContext, partitioned: bool) -> str:
    """Never access the runtime partition key for unpartitioned assets."""
    if not partitioned:
        return ""
    partition_date = runtime.partition_key or ""
    if not partition_date:
        raise PhloConfigError(
            message="Missing partition key for ingestion asset",
            suggestions=[
                "Run the asset with a partition key (YYYY-MM-DD).",
                "Or declare the asset with partitioned=False for reference-style sources.",
            ],
        )
    return partition_date


def _validate_registration_options(
    layer: str | None,
    table_schema: Any,
    validation_schema: type[Any] | None,
) -> None:
    """Require registration metadata without restricting schema-less direct runs."""
    if layer is not None and layer not in ("bronze", "silver", "gold"):
        raise PhloConfigError(message="layer must be bronze, silver, or gold")
    if table_schema is None and validation_schema is None:
        raise PhloConfigError(
            message="Missing required schema parameter",
            suggestions=[
                "Add validation_schema for provider-driven schema derivation",
                "Or add explicit table_schema parameter: table_schema=<Schema>(...)",
            ],
        )


def _require_reviewed_actor(runtime: RuntimeContext, required_actor: str | None) -> None:
    """Reject another actor before the retained source function can read bytes."""
    if required_actor is not None and runtime.tags.get("phlo/actor") != required_actor:
        raise PhloConfigError(message="This load may only write to its reviewed actor.")


def phlo_ingestion(
    table_name: str,
    unique_key: str,
    group: str,
    validation_schema: type[Any] | None = None,
    table_schema: Any | None = None,
    partition_spec: Any | None = None,
    cron: str | None = None,
    freshness_hours: tuple[int, int] | None = None,
    max_runtime_seconds: int = 300,
    max_retries: int = 3,
    retry_delay_seconds: int = 30,
    validate: bool = True,
    strict_validation: bool = True,
    merge_strategy: Literal["append", "merge", "replace", "history"] = "merge",
    merge_config: dict[str, Any] | None = None,
    add_metadata_columns: bool = True,
    owner: str | None = None,
    consumers: list[Consumer | str] | None = None,
    sla: SLA | None = None,
    capabilities: dict[str, str] | None = None,
    partitioned: bool = True,
    quality_checks: Sequence[Callable[[pd.DataFrame], str | None]] | None = None,
    layer: Literal["bronze", "silver", "gold"] | None = None,
    schema_policy: Literal["strict", "additive", "drop_extra"] = "strict",
    on_schema_change: OnSchemaChange | None = None,
    retention: Mapping[str, Any] | None = None,
    pii: Mapping[str, Literal["hash", "drop", "redact"]] | None = None,
    change_tracking: bool | Mapping[str, Any] | None = None,
    rejected_rows: bool | Mapping[str, Any] | None = None,
    approve: bool = False,
    validation_mode: ValidationMode = "materialized",
    validation_batch_size: int = 65_536,
    validation_sample_size: int = 1_000,
    required_write_ref: str | None = None,
    required_actor: str | None = None,
    namespace: str | None = None,
    asset_key: str | None = None,
    interval_column: str | None = None,
    interval_lookback: timedelta = timedelta(0),
    allow_empty: bool | None = None,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Register a function as a DLT-backed ingestion asset.

    This is the primary decorator for defining data ingestion pipelines in phlo.
    It wraps a source function that returns DLT-compatible data and creates a
    fully configured ingestion asset with validation, scheduling, and table store
    integration. The default asset key is ``dlt_{table_name}`` (a table named
    "users" becomes asset key "dlt_users"). An explicit ``asset_key`` changes
    asset, check and staging identities without changing the destination table.

    With ``interval_column``, the source instead accepts ``data_interval`` and
    returns one DLT resource. Extraction uses [start, end) with no durable cursor
    updates. Scheduled runs extend start by ``interval_lookback``; replay runs
    use the exact window. Only merge writes are supported, so retries and
    overlapping windows upsert by ``unique_key``. Sources may push bounds into
    their API/SQL requests; otherwise DLT filters records before staging.

    Execution Flow:
        1. Call the decorated function to get DLT source/data
        2. Stage data to Parquet via DLT
        3. Inject metadata columns (_phlo_row_id, _phlo_ingested_at, etc.)
        4. Validate against Pandera schema (if enabled)
        5. Load to table store via merge or append strategy
        6. Emit results and check results

    Validation Modes:
        - ``validate=True, strict_validation=False``: Run checks, log failures,
          but allow the run to succeed (non-blocking)
        - ``validate=True, strict_validation=True``: Run checks, fail the run
          on validation errors (blocking, enables WAP pattern)
        - ``validate=False``: Skip validation entirely

    Parameter notes:
        - `unique_key` drives deduplication and merge operations and must exist
          in `validation_schema` when one is provided.
        - `table_schema` supplies an explicit table-store schema; otherwise the
          provider derives one from `validation_schema`. Declare the source's
          columns only: the load columns every row carries (``_dlt_load_id``,
          ``_dlt_id`` and, with `add_metadata_columns`, the ``_phlo_*`` columns)
          are added unless the schema already declares them or `schema_policy`
          is ``"drop_extra"``.
        - `allow_empty` decides whether a run whose source returns no rows
          succeeds as an empty load (status ``no_data``: 0 rows, the table is
          left unchanged and the asset's checks still run) or fails. With
          ``merge_strategy="replace"`` a source that yields no rows empties the
          table instead, and only one that returns None leaves it. Omitted,
          partitioned and interval ingestion accept an empty run, since quiet
          days are normal, and unpartitioned ingestion fails. Failed DLT loader
          jobs always fail the run.
        - `schema_policy` defaults to ``"strict"`` for providers advertising
          schema-policy support. ``"additive"`` permits new nullable columns;
          ``"drop_extra"`` explicitly discards extra source columns. Providers
          without support retain their defaults and reject non-default policies.
          With ``merge_strategy="replace"`` a column added to the declared schema
          is added to the table under ``"strict"`` too.
        - `on_schema_change` chooses what happens when the source schema drifts
          from the existing table, enforced with DLT schema contracts on the
          resource and the matching `schema_policy` on the table store.
          ``"evolve"`` adds new columns as nullable; ``"freeze"`` fails the run
          naming the offending column before anything is written;
          ``"discard_columns"`` drops values for unknown columns and loads the
          rest; ``"discard_rows"`` drops rows that carry unknown columns. Type
          changes follow the same choice. The first load of a table defines it.
          Omitted, `schema_policy` alone applies. Combining it with a non-default
          `schema_policy` raises PhloConfigError. It needs a table store that
          reports its columns (Iceberg does) unless the value is ``"evolve"``.
        - `pii` pseudonymises columns before anything is staged or written to
          Iceberg. It maps a column name to ``"hash"`` (keyed HMAC-SHA256 hex digest,
          joinable but not reversible), ``"drop"`` or ``"redact"`` (fixed marker).
          Omitted, nothing changes. It needs the project's ``PHLO_PII_HASH_KEY``
          secret and fails the run before reading the source when it is missing.
          Top-level columns only; the asset metadata lists the policy.
        - `change_tracking` makes a merge write only new or changed rows: a row's
          content hash (every source column except load metadata and the
          ``hash_exclude`` list) is compared with the live row, and a run where
          nothing changed commits nothing. ``True`` turns on the hash; a mapping
          also takes ``hash_exclude``, ``soft_delete`` (``True``, or
          ``{"scope": ["parent_id"]}``: keys missing from a full refetch get
          ``_phlo_deleted_at``, only within the scope values seen in the batch)
          and ``current_view`` (a ``<namespace>_current.<table>`` view of live
          rows). It needs ``merge_strategy="merge"``, one ``unique_key`` column
          and a table store that declares these merge policies (DuckLake does).
        - `rejected_rows` loads the good rows of a batch and keeps the bad ones in
          ``<table>_rejected``, each with the row as JSON and the rules it broke.
          ``True`` turns it on; ``{"max_percent": 5}`` also fails the load, writing
          nothing, when more than 5% of its rows are bad. A load where every row
          is bad always fails, and so does a failure that is not about one row,
          such as a missing column. It needs a `validation_schema`. Omitted,
          one bad row fails the load.
        - `approve` holds publication until a person approves the run's audited
          WAP candidate (``phlo wap approve`` or Observatory). It needs WAP;
          a non-WAP run of the asset is refused before anything is written.
        - `retention` is the opt-in data retention policy, for example
          ``{"column": "event_ts", "keep": "400d", "snapshots": "30d"}``: rows whose
          `column` is older than `keep` are deleted by the scheduled retention job
          or ``phlo retention run``, and `snapshots` also expires table history
          older than that window so deleted rows are really gone. Omitted, nothing
          is ever deleted. It needs a table store that declares it can enforce it;
          the policy is validated here and recorded in the asset metadata.
        - `partition_spec` format depends on the provider (e.g., Iceberg transforms).
        - `merge_strategy` selects ``"append"``, ``"merge"`` upserts on
          `unique_key`, ``"replace"`` makes the table exactly the rows of
          this run in one commit, or immutable ``"history"``. History requires
          `merge_config` with entity_key, version_key and exactly one of
          payload_columns or payload_hash_column, excluding arrival metadata.
        - With `add_metadata_columns` enabled, phlo injects `_phlo_row_id`,
          `_phlo_ingested_at`, `_phlo_partition_date`, and `_phlo_run_id`.
        - `freshness_hours` is a (warning_hours, error_hours) tuple used for SLA
          monitoring; `sla` carries additional freshness/quality alerting metadata.
        - `consumers` lists downstream consumers (strings or `Consumer` objects)
          for lineage and impact analysis; `owner` records the owning team.
        - `layer` declares bronze, silver, or gold independently of the asset
          group. An omitted layer makes no lakehouse-layer declaration.
        - `partitioned=False` marks the asset as unpartitioned: the run does not
          require a partition key, and the source function receives an empty
          string. Use it for reference-style sources that ignore partitions.
        - `quality_checks` lists callables invoked with the staged dataframe
          after contract validation; returning a string registers a violation.
          Each check becomes a blocking asset check under ``strict_validation``,
          so domain rules can gate publication like contract checks do.
        - `capabilities` overrides providers per asset, e.g.
          ``{"table_store": "iceberg", "catalog": "nessie"}``.

    Raises: PhloConfigError when the schema is missing, `unique_key` is not found
    in the schema, `merge_strategy` is invalid, `merge_config` is malformed, or
    a partitioned asset runs without a partition key.

    Example:
        Basic usage with REST API source:

        ```python
        from phlo_dlt import phlo_ingestion
        from dlt.sources.rest_api import rest_api
        from domains.raw.schemas import UserSchema

        @phlo_ingestion(
            table_name="users",
            unique_key="id",
            group="raw",
            validation_schema=UserSchema,
            cron="0 */6 * * *",
            freshness_hours=(6, 24),
        )
        def load_users(partition_date: str):
            return rest_api(
                client={"base_url": "https://api.example.com"},
                resources=[{
                    "name": "users",
                    "endpoint": {
                        "path": "/users",
                        "params": {"date": partition_date},
                    },
                }],
            )
        ```

        With custom table schema and merge configuration:

        ```python
        from pyiceberg.schema import Schema
        from pyiceberg.types import LongType, StringType

        custom_schema = Schema(
            NestedField(1, "id", LongType(), required=True),
            NestedField(2, "name", StringType(), required=False),
        )

        @phlo_ingestion(
            table_name="products",
            unique_key="sku",
            group="inventory",
            table_schema=custom_schema,
            merge_strategy="merge",
            merge_config={"deduplication": True, "deduplication_method": "last"},
            validate=False,  # Skip validation, trust the source
        )
        def load_products(partition_date: str):
            return fetch_products_from_warehouse(partition_date)
        ```

        With consumers and SLA for governance:

        ```python
        from phlo import Consumer, SLA

        @phlo_ingestion(
            table_name="orders",
            unique_key="order_id",
            group="commerce",
            validation_schema=OrderSchema,
            owner="data-platform",
            consumers=[
                Consumer(name="analytics", contact="analytics@company.com"),
                "finance-team",
            ],
            sla=SLA(freshness_hours=4),
        )
        def load_orders(partition_date: str):
            return fetch_orders(partition_date)
        ```

    See Also:
        :func:`get_ingestion_assets`: Retrieve all registered ingestion assets
        :mod:`phlo_dlt.executor`: DltIngester implementation
        :mod:`phlo_dlt.registry`: TableConfig definition
        :mod:`phlo.contracts`: Consumer and SLA classes

    """
    validate_runtime_options(
        merge_strategy=merge_strategy,
        unique_key=unique_key,
        merge_config=merge_config,
        validation_mode=validation_mode,
        validation_batch_size=validation_batch_size,
        validation_sample_size=validation_sample_size,
        interval_column=interval_column,
        interval_lookback=interval_lookback,
    )
    approval = approval_tags(approve)
    policies = resolve_ingest_policies(
        provider="dlt",
        support=DLT_INGESTION_SUPPORT,
        pii=pii,
        on_schema_change=on_schema_change,
        schema_policy=schema_policy,
        schemas=(validation_schema, table_schema),
        unique_key=unique_key,
        approve=approve,
        change_tracking=change_tracking,
        rejected_rows=rejected_rows,
    )
    if policies.change_tracking is not None and merge_strategy != "merge":
        raise PhloConfigError(
            message=f"change_tracking needs merge_strategy='merge', not {merge_strategy!r}",
            suggestions=["Set merge_strategy='merge' or remove change_tracking"],
        )
    if policies.rejected_rows is not None and (
        not validate or validation_schema is None or validation_mode == "sample"
    ):
        raise PhloConfigError(
            message="rejected_rows needs a validation_schema that every row is checked against",
            suggestions=["Give the asset a validation_schema, and leave validation_mode as it is"],
        )
    schema_policy = policies.schema_policy
    pii_policy = policies.pii
    retention_policy = normalize_retention(retention)
    _validate_unique_key_in_schema(unique_key, validation_schema)
    _validate_registration_options(
        layer,
        table_schema,
        validation_schema,
    )

    merge_cfg = _default_merge_config(merge_strategy, merge_config)
    accept_empty = (
        allow_empty if allow_empty is not None else partitioned or interval_column is not None
    )

    # Every loaded row carries DLT's and phlo's load columns, so a declared
    # schema that names only the source's columns gets them added. drop_extra
    # keeps the documented way to leave them out of the table.
    if schema_policy != "drop_extra":
        table_schema = with_load_columns(table_schema, phlo_columns=add_metadata_columns)

    table_config = TableConfig(
        table_name=table_name,
        table_schema=table_schema,
        validation_schema=validation_schema,
        unique_key=unique_key,
        group_name=group,
        partition_spec=partition_spec,
        schema_policy=schema_policy,
        on_schema_change=on_schema_change,
        pii=pii_policy,
        change_tracking=policies.change_tracking,
        rejected_rows=policies.rejected_rows,
        namespace=namespace,
        asset_key=asset_key,
        interval_column=interval_column,
        phlo_columns=add_metadata_columns,
    )
    normalized_consumers = normalize_consumers(consumers)

    def decorator(func: Callable[..., Any]) -> Any:
        """Wrap an ingestion source function as a phlo asset definition.

        This inner function is the actual decorator that processes the user's
        source function and registers it as a phlo asset. It creates the
        AssetSpec with all configuration and adds it to the global registry.
        A partitioned source function must accept a ``partition_date: str``
        parameter (an unpartitioned one may leave it out) and
        is returned unmodified in behaviour, with an added
        ``_phlo_table_config`` attribute carrying metadata for the plugin
        system and executor.

        Side Effects:
            - Creates AssetCheckSpec entries for validation and quality checks
        """
        check_specs: list[AssetCheckSpec] = []
        if validate and table_config.validation_schema is not None:
            check_specs.append(
                AssetCheckSpec(
                    name=PANDERA_CONTRACT_CHECK_NAME,
                    asset_key=table_config.ingestion_asset_key,
                    blocking=bool(strict_validation),
                    description="Every row fits the table's description",
                )
            )
        if table_config.rejected_rows is not None:
            check_specs.append(
                AssetCheckSpec(
                    name=REJECTED_CHECK_NAME,
                    asset_key=table_config.ingestion_asset_key,
                    blocking=False,
                    description="Rows kept in "
                    f"{rejected_table_name(table_config.full_table_name)} instead of loaded",
                )
            )
        for check_name in domain_check_names(quality_checks or ()):
            check_specs.append(
                AssetCheckSpec(
                    name=f"quality_{check_name}",
                    asset_key=table_config.ingestion_asset_key,
                    blocking=bool(strict_validation),
                    description=f"Domain quality check {check_name} for {table_config.table_name}",
                )
            )

        def run(runtime: RuntimeContext) -> Iterator[RunResult]:
            """Execute one partitioned ingestion run for the wrapped source function.

            This inner function is the actual asset execution logic called by the
            phlo orchestrator (e.g., Dagster) when the asset is materialized. It
            orchestrates the full ingestion flow:

            Execution Steps:
                1. Validate partition key exists
                2. Resolve target and write branches (handles WAP pattern)
                3. Log run start with context
                4. Call user function to get DLT source
                5. Handle no-data case (yield no_data result)
                6. Stage data to Parquet via DltIngester
                7. Run Pandera validation if enabled
                8. Merge to table store
                9. Yield MaterializeResult or CheckResult objects

            Called with a RuntimeContext carrying partition_key, run_id, and
            logger. Yields CheckResult objects for validation and
            MaterializeResult objects for data loads; multiple results may be
            yielded in a single run. Raises: PhloConfigError when the partition
            key is missing; RuntimeError when strict validation fails;
            PanderaContractValidationError when validation fails in strict mode;
            any other error is logged and re-raised for orchestrator handling.

            WAP Pattern:
                When ``strict_validation=True``, writes go to an isolated branch
                (``write_branch_name``) which may differ from the target branch.
                Validation passes before data is visible on the target branch.

            Example:
                This function is called internally by the orchestrator:

                ```python
                # In Dagster/opencda, this happens:
                for result in asset_spec.run.fn(runtime_context):
                    yield result
                ```

            See Also:
                :class:`phlo_dlt.executor.DltIngester`: Core execution engine
                :mod:`phlo_dlt.pandera_checks`: Validation logic
                :func:`phlo_dlt.dlt_helpers.get_write_branch_from_context`: WAP handling

            """
            _require_reviewed_actor(runtime, required_actor)
            partition_date = _ingestion_partition(runtime, partitioned)

            branch_name = get_branch_from_context(runtime)
            write_branch_name = get_write_branch_from_context(
                runtime,
                strict_validation=strict_validation,
            )
            if required_write_ref is not None and (
                branch_name != required_write_ref or write_branch_name != required_write_ref
            ):
                raise PhloConfigError(
                    message="This load may only write to its reviewed private copy."
                )
            routing = routing_from_context(runtime)
            run_id = routing.run_id or "unknown"
            project_id = routing.project_id
            attempt = routing.attempt
            logger = runtime.logger

            log_event(logger, "debug", "starting_ingestion", partition_date=partition_date)
            log_event(logger, "debug", "ingesting_to_branch", branch_name=branch_name)
            if write_branch_name != branch_name:
                log_event(
                    logger,
                    "info",
                    "ingesting_to_isolated_branch",
                    target_branch_name=branch_name,
                    write_branch_name=write_branch_name,
                )
            log_event(
                logger, "debug", "target_table_selected", table_name=table_config.full_table_name
            )

            logger.debug("Calling user function to get DLT source...")
            try:
                from phlo_dlt.executor import DltIngester

                table_store, table_store_name = _resolve_table_store_capability(runtime)

                ingester = DltIngester(
                    context=runtime,
                    logger=logger,
                    table_config=table_config,
                    table_store_resource=table_store,
                    dlt_source_func=func,
                    validate=validate,
                    strict_validation=strict_validation,
                    add_metadata_columns=add_metadata_columns,
                    merge_strategy=merge_strategy,
                    merge_config=merge_cfg,
                    quality_checks=quality_checks,
                    validation_mode=validation_mode,
                    validation_batch_size=validation_batch_size,
                    validation_sample_size=validation_sample_size,
                    interval_column=interval_column,
                    interval_lookback=interval_lookback,
                    allow_empty=accept_empty,
                )
                log_event(
                    logger, "debug", "target_table_store_selected", table_store=table_store_name
                )

                result = ingester.run_ingestion(
                    partition_key=partition_date,
                    parameters={
                        "branch_name": write_branch_name,
                        "target_branch_name": branch_name,
                        "catalog_system": get_catalog_system_from_context(runtime),
                        "run_id": run_id,
                        "project_id": project_id,
                        "attempt": attempt,
                    },
                )

                yield from result.check_results
                if result.status == "no_data":
                    yield MaterializeResult(
                        metadata={
                            "branch": branch_name,
                            "write_branch": write_branch_name,
                            "partition_date": partition_date,
                            "rows_loaded": 0,
                            "status": "no_data",
                        },
                        status="no_data",
                    )
                    return
                yield MaterializeResult(
                    metadata={
                        "branch": branch_name,
                        "write_branch": write_branch_name,
                        "partition_date": partition_date,
                        "rows_inserted": result.rows_inserted,
                        "rows_deleted": result.rows_deleted,
                        **{
                            key: result.metadata[key]
                            for key in (
                                "rows_skipped",
                                "rows_conflicting",
                                "rows_updated",
                                "rows_unchanged",
                                "rows_rejected",
                            )
                            if key in result.metadata
                        },
                        "unique_key": table_config.unique_key,
                        "table_name": table_config.full_table_name,
                        "snapshot_id": str(result.metadata["snapshot_id"])
                        if result.metadata.get("snapshot_id") is not None
                        else None,
                        "table_store": table_store_name,
                        "total_elapsed_seconds": result.metadata.get("total_elapsed_seconds", 0.0),
                        "dropped_source_columns": result.metadata.get("dropped_source_columns", []),
                    },
                    status=result.status,
                )

            except (DomainQualityValidationError, PanderaContractValidationError) as exc:
                # The orchestrator must record every staged check before the run raises.
                yield from exc.check_results
                raise

        asset_spec = AssetSpec(
            key=table_config.ingestion_asset_key,
            group=group,
            description=func.__doc__ or f"Ingests {table_config.table_name} data to table_store",
            kinds={"dlt", "table_store"},
            tags={
                "provider": "dlt",
                "asset_type": "ingestion",
                "source": "dlt",
                **approval,
                # dlt always reports ingestion; a validated table also reports
                # its Pandera contract result.
                **evidence_providers_tag(
                    EVIDENCE_PROVIDER,
                    PANDERA_EVIDENCE_PROVIDER
                    if validate and table_config.validation_schema is not None
                    else None,
                ),
            },
            metadata={
                "provider": "dlt",
                "asset_type": "ingestion",
                "source_name": getattr(func, "__name__", table_config.table_name),
                "table_name": table_config.table_name,
                "phlo/relation": table_config.full_table_name,
                **table_checks_metadata(
                    schema_checks(table_config.full_table_name, table_config.validation_schema)
                    if validate and table_config.validation_schema is not None
                    else ()
                ),
                "write_mode": merge_strategy,
                "primary_key": [unique_key] if isinstance(unique_key, str) else list(unique_key),
                "schema_ref": getattr(table_config.validation_schema, "__name__", None),
                "quality_provider": "pandera"
                if validate and table_config.validation_schema is not None
                else None,
                "unique_key": table_config.unique_key,
                "on_schema_change": on_schema_change,
                **({"pii": dict(pii_policy)} if pii_policy else {}),
                **(
                    {"change_tracking": table_config.change_tracking.as_metadata()}
                    if table_config.change_tracking is not None
                    else {}
                ),
                **(
                    {
                        "rejected_rows": table_config.rejected_rows.as_metadata(),
                        "rejected_rows_table": rejected_table_name(table_config.full_table_name),
                    }
                    if table_config.rejected_rows is not None
                    else {}
                ),
                "group": table_config.group_name,
                "owner": owner,
                "consumers": serialize_consumers(normalized_consumers),
                "sla": serialize_sla(sla),
                **({"phlo/layer": layer} if layer is not None else {}),
                **retention_metadata(retention_policy, [table_config.full_table_name]),
            },
            partitions=PartitionSpec(kind="daily") if partitioned else None,
            capability_overrides=dict(capabilities or {}),
            run=RunSpec(
                fn=run,
                isolated_write=IsolatedWriteSpec(ref=required_write_ref, actor=required_actor)
                if required_write_ref is not None and required_actor is not None
                else None,
                max_runtime_seconds=max_runtime_seconds,
                max_retries=max_retries,
                retry_delay_seconds=retry_delay_seconds,
                cron=cron,
                freshness_hours=freshness_hours,
            ),
            checks=check_specs,
        )

        captured = _CAPTURED_ASSETS.get()
        (captured if captured is not None else _INGESTION_ASSETS).append(asset_spec)
        cast(Any, func)._phlo_table_config = table_config
        return func

    return decorator
