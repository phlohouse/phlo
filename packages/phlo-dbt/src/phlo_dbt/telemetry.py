"""dbt telemetry helpers, fail-open when phlo-observe is not live.

These lived in core ``phlo.telemetry``; the dbt plugin owns them so core
names no transform engine.
"""

from __future__ import annotations

from typing import Any

import phlo.telemetry as phlo_observe
from phlo.logging_context import get_logger

logger = get_logger(__name__)

_INTEGRATION = "phlo_observe.integrations.dbt"


def emit_dbt_run_results(path_or_dict: Any) -> int:
    """Emit dbt results, keeping nested invocations in the ambient Phlo run."""
    emit_results = phlo_observe.integration_helper(_INTEGRATION, "emit_run_results")
    if emit_results is None:
        return 0
    try:
        if phlo_observe.ambient_run_id() is not None:
            normalize = phlo_observe.integration_helper(_INTEGRATION, "run_results_events")
            if normalize is None:
                return 0
            payloads = normalize(path_or_dict)
            for payload in payloads:
                correlation = dict(payload.get("correlation") or {})
                correlation.pop("run_id", None)
                entities = dict(payload.get("entities") or {})
                entities["run"] = phlo_observe.run_entity_id()
                phlo_observe.emit(
                    "transform.invocation"
                    if payload["event"] == "dbt.invocation"
                    else payload["event"],
                    category=payload.get("category"),
                    severity=payload.get("severity"),
                    outcome=payload.get("outcome"),
                    duration_ms=payload.get("duration_ms"),
                    attributes=payload.get("attributes"),
                    correlation=correlation,
                    entities=entities,
                    producer="dbt",
                )
            return len(payloads)
        return emit_results(path_or_dict)
    except Exception as exc:  # noqa: BLE001  # reason: telemetry must never break callers
        logger.debug("phlo_observe_dbt_results_failed", error=str(exc))
        return 0
