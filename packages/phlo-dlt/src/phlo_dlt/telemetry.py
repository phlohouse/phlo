"""dlt telemetry helpers, fail-open when phlo-observe is not live.

These lived in core ``phlo.telemetry``; the dlt plugin owns them so core
names no ingestion engine.
"""

from __future__ import annotations

import contextlib
from typing import Any

import phlo.telemetry as phlo_observe

_INTEGRATION = "phlo_observe.integrations.dlt"


def dlt_pipeline_scope(pipeline: Any) -> Any:
    """Bind a dlt pipeline identity for contained events."""
    scope = phlo_observe.integration_helper(_INTEGRATION, "dlt_pipeline_scope")
    if scope is None:
        return contextlib.nullcontext()
    try:
        return scope(pipeline)
    except Exception:  # noqa: BLE001  # reason: telemetry must never break callers
        return contextlib.nullcontext()


def dlt_pipeline_run(pipeline: Any, **kwargs: Any) -> Any:
    """Wrap nested dlt staging without creating a second observer run."""
    pipeline_name = getattr(pipeline, "pipeline_name", None)
    attributes = {
        "pipeline_name": pipeline_name,
        "destination": getattr(pipeline, "destination_name", None),
        "dataset_name": getattr(pipeline, "dataset_name", None),
        **(kwargs.get("attributes") or {}),
    }
    return phlo_observe.observe(
        "ingestion.stage",
        category="pipeline",
        attributes={key: value for key, value in attributes.items() if value is not None},
        correlation={"pipeline": pipeline_name} if pipeline_name is not None else {},
        producer="dlt",
    )


def dlt_load_info_attributes(load_info: Any) -> dict[str, Any]:
    """Extract canonical attributes from a dlt ``LoadInfo``."""
    extract = phlo_observe.integration_helper(_INTEGRATION, "load_info_attributes")
    if extract is None:
        return {}
    try:
        return extract(load_info)
    except Exception:  # noqa: BLE001  # reason: telemetry must never break callers
        return {}
