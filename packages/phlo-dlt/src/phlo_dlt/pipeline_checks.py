"""DLT's own checks for ingestion pipeline files.

Shared validation (``phlo.pipeline_validation``) imports the pipeline file
and checks what every provider has in common; these are the checks only DLT
can make about its ``@phlo.ingest.dlt`` functions.
"""

from __future__ import annotations

import inspect
import re
from typing import TYPE_CHECKING, Any

from phlo.plugins.base import IngestionPipeline, PipelineFinding

if TYPE_CHECKING:
    from collections.abc import Callable

_SNAKE_CASE = re.compile(r"^[a-z_][a-z0-9_]*$")


def check_dlt_pipeline(pipeline: IngestionPipeline) -> list[PipelineFinding]:
    """Check the DLT functions a pipeline file defines."""
    findings: list[PipelineFinding] = []
    freshness = {
        asset.key: asset.run.freshness_hours if asset.run is not None else None
        for asset in pipeline.assets
    }
    whole = {asset.key for asset in pipeline.assets if asset.partitions is None}
    for name, func, config in _dlt_functions(pipeline.module):
        key = config.asset_key or f"dlt_{config.table_name}"
        for label, value in (("table_name", config.table_name), ("unique_key", config.unique_key)):
            if not _is_snake_case(value):
                findings.append(
                    PipelineFinding("error", f"{label} {value!r} must be snake_case", key)
                )
        argument = "data_interval" if config.interval_column else "partition_date"
        # Without partitions there is no date to pass, so the function may go without.
        may_omit = key in whole and not config.interval_column and _accepts(func)
        if not may_omit and not _accepts(func, argument):
            loaded = "time window" if config.interval_column else "partition"
            findings.append(
                PipelineFinding(
                    "error",
                    f"{name} must accept a {argument} argument: DLT calls "
                    f"it with the {loaded} being loaded.",
                    key,
                )
            )
        if key in freshness and freshness[key] is None:
            findings.append(
                PipelineFinding(
                    "warning", "No freshness_hours: the table has no freshness check.", key
                )
            )
    return findings


def _dlt_functions(module: Any) -> list[tuple[str, Callable[..., Any], Any]]:
    """Functions in the module that ``@phlo.ingest.dlt`` decorated, with their config."""
    return [
        (name, value, config)
        for name, value in vars(module).items()
        if callable(value) and (config := getattr(value, "_phlo_table_config", None)) is not None
    ]


def _accepts(func: Callable[..., Any], *arguments: str) -> bool:
    try:
        inspect.signature(func).bind(**dict.fromkeys(arguments))
    except (TypeError, ValueError):
        return False
    return True


def _is_snake_case(value: str) -> bool:
    return bool(_SNAKE_CASE.match(value)) and "__" not in value
