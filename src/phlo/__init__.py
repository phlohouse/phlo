"""Phlo - A modern data lakehouse platform.

Phlo is a decorator-driven data lakehouse framework that combines Apache Iceberg,
Project Nessie, Trino, dbt, and Dagster into an integrated platform.

This package provides the core Phlo API with lazy-loaded exports to defer
optional dependencies until first use. All major functionality is
available through this top-level module.

Key Features:
    - Write-Audit-Publish pattern with Git-like branching
    - Type-safe data quality with automatic validation
    - Production-oriented building blocks; v1 production readiness remains gated
    - Schema-first development with Pandera

Lazy-Loaded Modules:
    The following modules are loaded on first access to keep startup lightweight:
    - ``phlo.ingest``: Data ingestion operations
    - ``phlo.quality``: Data quality validation
    - ``phlo.metrics``: Platform metrics collection

Direct Exports:
    - :class:`Consumer`: Data consumer contract
    - :class:`SLA`: Service level agreement contract
    - :func:`get_quality_checks`: Retrieve quality checks
    - Quality check classes: NullCheck, RangeCheck, FreshnessCheck, etc.

Plugin Entry Points:
    Phlo discovers plugins through the ``phlo.plugins.*`` entry-point groups:
    - ``phlo.plugins.assets``: Asset definitions
    - ``phlo.plugins.catalogs``: Metadata catalogs
    - ``phlo.plugins.cli``: CLI command extensions
    - ``phlo.plugins.hooks``: Hook handlers
    - ``phlo.plugins.ingestion_providers``: Ingestion providers
    - ``phlo.plugins.observatory``: Observatory UI/backend extensions
    - ``phlo.plugins.orchestrators``: Orchestrator adapters
    - ``phlo.plugins.quality`` / ``phlo.plugins.quality_providers``: Quality checks and providers
    - ``phlo.plugins.resources``: Resource definitions
    - ``phlo.plugins.services``: Infrastructure services
    - ``phlo.plugins.sources``: Data source connectors
    - ``phlo.plugins.transforms`` / ``phlo.plugins.transformation_providers``: Transform providers

Version Information:
    - ``__version__``: Current Phlo version string

Example:
    ```python
    import phlo

    # Access ingestion decorator
    @phlo.ingest.dlt(source="api", table_name="events")
    def load_events():
        return fetch_events()

    # Access quality decorator
    @phlo.quality.pandera(schema=UserSchema)
    def validate_users():
        return load_users()

    # Access quality check classes
    from phlo import NullCheck, RangeCheck
    ```

See Also:
    - Documentation: https://phlohouse.github.io/phlo/docs
    - Repository: https://github.com/phlohouse/phlo
    - Plugin API: :mod:`phlo.plugins.base`
    - Configuration: :mod:`phlo.config`

Note:
    This module uses ``__getattr__`` to defer optional dependency loading.
    All public exports are listed in ``__all__``.

"""

from __future__ import annotations

from importlib import import_module
from importlib.metadata import version
from typing import TYPE_CHECKING, Any

from phlo._arrow_timezones import keep_arrow_timezones

if TYPE_CHECKING:
    from types import ModuleType

    from phlo import (
        ingest as ingest,
    )
    from phlo import (
        metrics as metrics,
    )
    from phlo import (
        quality as quality,
    )
    from phlo import (
        transform as transform,
    )

    helpers: ModuleType
    from phlo.config.workflow import (
        workflow_settings as settings,  # noqa: F401  # reason: static TYPE_CHECKING alias for lazy __getattr__ export
    )
    from phlo.contracts import SLA as SLA
    from phlo.contracts import Consumer as Consumer
    from phlo.exports import export as export
    from phlo.flow import (
        access as access,
    )
    from phlo.flow import (
        clear_access_policies as clear_access_policies,
    )
    from phlo.flow import (
        clear_backfill_assets as clear_backfill_assets,
    )
    from phlo.flow import (
        clear_contract_specs as clear_contract_specs,
    )
    from phlo.flow import (
        clear_flow_declarations as clear_flow_declarations,
    )
    from phlo.flow import (
        clear_observe_assets as clear_observe_assets,
    )
    from phlo.flow import (
        clear_publish_assets as clear_publish_assets,
    )
    from phlo.flow import (
        clear_schedules as clear_schedules,
    )
    from phlo.flow import (
        contract as contract,
    )
    from phlo.flow import (
        get_access_policies as get_access_policies,
    )
    from phlo.flow import (
        get_backfill_assets as get_backfill_assets,
    )
    from phlo.flow import (
        get_contract_specs as get_contract_specs,
    )
    from phlo.flow import (
        get_observe_assets as get_observe_assets,
    )
    from phlo.flow import (
        get_publish_assets as get_publish_assets,
    )
    from phlo.flow import (
        get_schedules as get_schedules,
    )
    from phlo.flow import (
        observe as observe,
    )
    from phlo.flow import (
        publish as publish,
    )
    from phlo.helpers.io import read_dataframe as read_dataframe
    from phlo.helpers.sql import synthetic_key as synthetic_key
    from phlo.quality import (
        PANDERA_CONTRACT_CHECK_NAME as PANDERA_CONTRACT_CHECK_NAME,
    )
    from phlo.quality import (
        AggregateConsistencyCheck as AggregateConsistencyCheck,
    )
    from phlo.quality import (
        AggregateSpec as AggregateSpec,
    )
    from phlo.quality import (
        ChecksumReconciliationCheck as ChecksumReconciliationCheck,
    )
    from phlo.quality import (
        CountCheck as CountCheck,
    )
    from phlo.quality import (
        CustomSQLCheck as CustomSQLCheck,
    )
    from phlo.quality import (
        FreshnessCheck as FreshnessCheck,
    )
    from phlo.quality import (
        KeyParityCheck as KeyParityCheck,
    )
    from phlo.quality import (
        MultiAggregateConsistencyCheck as MultiAggregateConsistencyCheck,
    )
    from phlo.quality import (
        NullCheck as NullCheck,
    )
    from phlo.quality import (
        PatternCheck as PatternCheck,
    )
    from phlo.quality import (
        QualityCheck as QualityCheck,
    )
    from phlo.quality import (
        QualityCheckContract as QualityCheckContract,
    )
    from phlo.quality import (
        RangeCheck as RangeCheck,
    )
    from phlo.quality import (
        ReconciliationCheck as ReconciliationCheck,
    )
    from phlo.quality import (
        SchemaCheck as SchemaCheck,
    )
    from phlo.quality import (
        UniqueCheck as UniqueCheck,
    )
    from phlo.quality import (
        clear_quality_checks as clear_quality_checks,
    )
    from phlo.quality import (
        dbt_check_name as dbt_check_name,
    )
    from phlo.quality import (
        get_quality_checks as get_quality_checks,
    )
    from phlo.quality_rules import (
        accepted_values as accepted_values,
    )
    from phlo.quality_rules import (
        freshness as freshness,
    )
    from phlo.quality_rules import (
        grain as grain,
    )
    from phlo.quality_rules import (
        not_null as not_null,
    )
    from phlo.quality_rules import (
        range_between as range_between,
    )
    from phlo.quality_rules import (
        reconcile_aggregate as reconcile_aggregate,
    )
    from phlo.quality_rules import (
        unique as unique,
    )
    from phlo.references import (
        LogicalRelation as LogicalRelation,
    )
    from phlo.references import (
        quote_identifier as quote_identifier,
    )
    from phlo.references import (
        ref as ref,
    )
    from phlo.references import (
        source as source,
    )
    from phlo.runs.capture import log as log

keep_arrow_timezones()

__version__ = version("phlo")

_CONTRACT_EXPORTS = {"Consumer", "SLA"}
_QUALITY_EXPORTS = {
    "get_quality_checks",
    "clear_quality_checks",
    "QualityCheck",
    "NullCheck",
    "RangeCheck",
    "FreshnessCheck",
    "UniqueCheck",
    "CountCheck",
    "SchemaCheck",
    "CustomSQLCheck",
    "PatternCheck",
    "ReconciliationCheck",
    "AggregateConsistencyCheck",
    "AggregateSpec",
    "KeyParityCheck",
    "MultiAggregateConsistencyCheck",
    "ChecksumReconciliationCheck",
    "PANDERA_CONTRACT_CHECK_NAME",
    "QualityCheckContract",
    "dbt_check_name",
}
_QUALITY_RULE_EXPORTS = {
    "accepted_values",
    "freshness",
    "grain",
    "not_null",
    "range_between",
    "reconcile_aggregate",
    "unique",
}
_FLOW_EXPORTS = {
    "access",
    "clear_access_policies",
    "clear_backfill_assets",
    "clear_contract_specs",
    "clear_flow_declarations",
    "clear_observe_assets",
    "clear_publish_assets",
    "clear_schedules",
    "contract",
    "get_access_policies",
    "get_backfill_assets",
    "get_contract_specs",
    "get_observe_assets",
    "get_publish_assets",
    "get_schedules",
    "observe",
    "publish",
}
_CONFIG_EXPORTS = {"settings"}
_REFERENCE_EXPORTS = {"LogicalRelation", "quote_identifier", "ref", "source"}
_SUBMODULE_EXPORTS = {"helpers", "ingest", "metrics", "quality", "transform"}
_HELPER_EXPORTS = {"read_dataframe", "synthetic_key"}
_RUN_EXPORTS = {"log"}

__all__ = tuple(
    sorted(
        {
            "__version__",
            "export",
            *_SUBMODULE_EXPORTS,
            *_HELPER_EXPORTS,
            *_RUN_EXPORTS,
            *_CONTRACT_EXPORTS,
            *_QUALITY_EXPORTS,
            *_QUALITY_RULE_EXPORTS,
            *_FLOW_EXPORTS,
            *_CONFIG_EXPORTS,
            *_REFERENCE_EXPORTS,
        }
    )
)


def __getattr__(name: str) -> Any:
    """Resolve top-level exports without importing optional packages eagerly.

    Raises: AttributeError when the attribute is not exported by this module.

    """

    if name == "export":
        from phlo.exports import export

        globals()[name] = export
        return export
    if name in _SUBMODULE_EXPORTS:
        module = import_module(f"{__name__}.{name}")
        globals()[name] = module
        return module
    if name in _HELPER_EXPORTS:
        from phlo.helpers.io import read_dataframe
        from phlo.helpers.sql import synthetic_key

        globals().update({"read_dataframe": read_dataframe, "synthetic_key": synthetic_key})
        return globals()[name]
    if name in _RUN_EXPORTS:
        from phlo.runs.capture import log

        globals()["log"] = log
        return log
    if name in _CONTRACT_EXPORTS:
        from phlo.contracts import SLA, Consumer

        globals().update({"Consumer": Consumer, "SLA": SLA})
        return globals()[name]
    if name in _QUALITY_RULE_EXPORTS:
        from phlo.quality_rules import (
            accepted_values,
            freshness,
            grain,
            not_null,
            range_between,
            reconcile_aggregate,
            unique,
        )

        globals().update(
            {
                "accepted_values": accepted_values,
                "freshness": freshness,
                "grain": grain,
                "not_null": not_null,
                "range_between": range_between,
                "reconcile_aggregate": reconcile_aggregate,
                "unique": unique,
            }
        )
        return globals()[name]
    if name in _FLOW_EXPORTS:
        from phlo.flow import (
            access,
            clear_access_policies,
            clear_backfill_assets,
            clear_contract_specs,
            clear_flow_declarations,
            clear_observe_assets,
            clear_publish_assets,
            clear_schedules,
            contract,
            get_access_policies,
            get_backfill_assets,
            get_contract_specs,
            get_observe_assets,
            get_publish_assets,
            get_schedules,
            observe,
            publish,
        )

        globals().update(
            {
                "access": access,
                "clear_access_policies": clear_access_policies,
                "clear_backfill_assets": clear_backfill_assets,
                "clear_contract_specs": clear_contract_specs,
                "clear_flow_declarations": clear_flow_declarations,
                "clear_observe_assets": clear_observe_assets,
                "clear_publish_assets": clear_publish_assets,
                "clear_schedules": clear_schedules,
                "contract": contract,
                "get_access_policies": get_access_policies,
                "get_backfill_assets": get_backfill_assets,
                "get_contract_specs": get_contract_specs,
                "get_observe_assets": get_observe_assets,
                "get_publish_assets": get_publish_assets,
                "get_schedules": get_schedules,
                "observe": observe,
                "publish": publish,
            }
        )
        return globals()[name]
    if name in _CONFIG_EXPORTS:
        from phlo.config.workflow import workflow_settings

        globals()["settings"] = workflow_settings
        return globals()[name]
    if name in _REFERENCE_EXPORTS:
        from phlo.references import LogicalRelation, quote_identifier, ref, source

        globals().update(
            {
                "LogicalRelation": LogicalRelation,
                "quote_identifier": quote_identifier,
                "ref": ref,
                "source": source,
            }
        )
        return globals()[name]
    if name in _QUALITY_EXPORTS:
        from phlo.quality import (
            PANDERA_CONTRACT_CHECK_NAME,
            AggregateConsistencyCheck,
            AggregateSpec,
            ChecksumReconciliationCheck,
            CountCheck,
            CustomSQLCheck,
            FreshnessCheck,
            KeyParityCheck,
            MultiAggregateConsistencyCheck,
            NullCheck,
            PatternCheck,
            QualityCheck,
            QualityCheckContract,
            RangeCheck,
            ReconciliationCheck,
            SchemaCheck,
            UniqueCheck,
            clear_quality_checks,
            dbt_check_name,
            get_quality_checks,
        )

        globals().update(
            {
                "AggregateConsistencyCheck": AggregateConsistencyCheck,
                "AggregateSpec": AggregateSpec,
                "ChecksumReconciliationCheck": ChecksumReconciliationCheck,
                "CountCheck": CountCheck,
                "CustomSQLCheck": CustomSQLCheck,
                "FreshnessCheck": FreshnessCheck,
                "KeyParityCheck": KeyParityCheck,
                "MultiAggregateConsistencyCheck": MultiAggregateConsistencyCheck,
                "NullCheck": NullCheck,
                "PANDERA_CONTRACT_CHECK_NAME": PANDERA_CONTRACT_CHECK_NAME,
                "PatternCheck": PatternCheck,
                "QualityCheck": QualityCheck,
                "QualityCheckContract": QualityCheckContract,
                "RangeCheck": RangeCheck,
                "ReconciliationCheck": ReconciliationCheck,
                "SchemaCheck": SchemaCheck,
                "UniqueCheck": UniqueCheck,
                "clear_quality_checks": clear_quality_checks,
                "dbt_check_name": dbt_check_name,
                "get_quality_checks": get_quality_checks,
            }
        )
        return globals()[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    """Return the list of available attributes for dir()."""
    return sorted(set(__all__))
