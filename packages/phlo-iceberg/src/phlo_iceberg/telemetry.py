"""Iceberg telemetry helper, fail-open when phlo-observe is not live."""

from __future__ import annotations

from typing import Any

import phlo.telemetry as phlo_observe


def iceberg_commit(*, table: str, **kwargs: Any) -> Any:
    """Emit ``iceberg.commit`` around a table operation."""
    helper = phlo_observe.integration_helper("phlo_observe.integrations.iceberg", "iceberg_commit")
    if helper is None:
        return phlo_observe.null_scope()
    try:
        return helper(table=table, **kwargs)
    except Exception:  # noqa: BLE001  # reason: telemetry must never break callers
        return phlo_observe.null_scope()
