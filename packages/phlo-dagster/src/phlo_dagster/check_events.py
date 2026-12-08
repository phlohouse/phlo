"""Read asset-check results from Dagster events."""

from __future__ import annotations

from typing import Any

from dagster._core.definitions.asset_checks.asset_check_evaluation import AssetCheckEvaluation


def check_evaluation(dagster_event: Any) -> AssetCheckEvaluation | None:
    """Return the check evaluation an ASSET_CHECK_EVALUATION event carries.

    ``DagsterEvent.asset_check_evaluation`` is a constructor, not the result, so
    the evaluation has to come from ``event_specific_data``.
    """
    data = getattr(dagster_event, "event_specific_data", None)
    return data if isinstance(data, AssetCheckEvaluation) else None
