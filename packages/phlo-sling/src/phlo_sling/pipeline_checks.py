"""Sling's own checks for ingestion pipeline files.

Shared validation (``phlo.pipeline_validation``) imports the pipeline file
and checks what every provider has in common; these are the checks only
Sling can make about its replication functions.
"""

from __future__ import annotations

import inspect
from typing import TYPE_CHECKING, Any

from phlo.plugins.base import IngestionPipeline, PipelineFinding

if TYPE_CHECKING:
    from collections.abc import Callable


def check_sling_pipeline(pipeline: IngestionPipeline) -> list[PipelineFinding]:
    """Check the Sling replications a pipeline file defines."""
    findings: list[PipelineFinding] = []
    for name, func, config in _sling_functions(pipeline.module):
        key = config.asset_key
        if not _accepts_runtime_context(func):
            findings.append(
                PipelineFinding(
                    "error",
                    f"{name} must accept one argument: Sling calls it with the "
                    "run context so it can return overrides (or None).",
                    key,
                )
            )
    return findings


def _sling_functions(module: Any) -> list[tuple[str, Callable[..., Any], Any]]:
    """Functions in the module that a Sling replication decorator registered."""
    return [
        (name, value, config)
        for name, value in vars(module).items()
        if callable(value)
        and (config := getattr(value, "_phlo_replication_config", None)) is not None
    ]


def _accepts_runtime_context(func: Callable[..., Any]) -> bool:
    try:
        inspect.signature(func).bind(object())
    except (TypeError, ValueError):
        return False
    return True
