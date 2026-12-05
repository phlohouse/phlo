"""Trino telemetry helper, fail-open when phlo-observe is not live."""

from __future__ import annotations

from typing import Any

import phlo.telemetry as phlo_observe


def trino_query(**kwargs: Any) -> Any:
    """Wrap a Trino query; emits ``trino.query`` on exit."""
    helper = phlo_observe.integration_helper("phlo_observe.integrations.trino", "trino_query")
    if helper is None:
        return phlo_observe.null_scope()
    try:
        return helper(**kwargs)
    except Exception:  # noqa: BLE001  # reason: telemetry must never break callers
        return phlo_observe.null_scope()
