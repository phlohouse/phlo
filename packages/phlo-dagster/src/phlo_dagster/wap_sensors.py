"""write-audit-publish (WAP) sensors for Dagster.

Promotion, approval holds and staging-ref cleanup live in
:mod:`phlo.orchestrators.wap.promotion`, shared with every orchestrator.
This module reads Dagster's run storage for them and runs them on sensors:

- ``wap_auto_promotion_sensor`` publishes audited runs (every
  ``PHLO_WAP_PROMOTION_INTERVAL_SECONDS``, default 60).
- ``wap_branch_cleanup_sensor`` and ``wap_candidate_cleanup_sensor`` remove
  staging refs past retention (every ``PHLO_WAP_CLEANUP_INTERVAL_SECONDS``,
  default 3600); each tick runs only the one ``wap.strategy`` selects.

Example::

    from phlo_dagster.wap_sensors import get_wap_definitions

    defs = dg.Definitions.merge(your_defs, get_wap_definitions())
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import dagster as dg
from phlo.logging import get_logger
from phlo.orchestrators.wap import promotion
from phlo.orchestrators.wap.launch import WAP_RUN_ID_TAG
from phlo.wap_approval import requires_approval

from phlo_dagster.run_evidence import DagsterRunEvidenceSource
from phlo_dagster.settings import WapSensorSettings

if TYPE_CHECKING:
    from collections.abc import Iterable
    from datetime import datetime

logger = get_logger(__name__)

DEFAULT_CLEANUP_INTERVAL_SECONDS = WapSensorSettings().cleanup_interval_seconds
DEFAULT_PROMOTION_INTERVAL_SECONDS = WapSensorSettings().promotion_interval_seconds

_TERMINAL_STATUSES = [
    dg.DagsterRunStatus.SUCCESS,
    dg.DagsterRunStatus.FAILURE,
    dg.DagsterRunStatus.CANCELED,
]


class DagsterWapRunStore:
    """The WAP run store over a Dagster instance's run and event storage."""

    # Names this orchestrator in failure reasons (``dagster_run_failed``).
    orchestrator = "dagster"

    def __init__(self, instance: Any) -> None:
        self.instance = instance

    def terminal_runs(self, *, updated_after: datetime) -> Iterable[Any]:
        return self.instance.get_runs(
            filters=dg.RunsFilter(statuses=_TERMINAL_STATUSES, updated_after=updated_after)
        )

    def terminal_runs_by_id(self, run_ids: list[str]) -> Iterable[Any]:
        return self.instance.get_runs(
            filters=dg.RunsFilter(run_ids=run_ids, statuses=_TERMINAL_STATUSES)
        )

    def runs_with_logical_id(self, logical_run_id: str) -> Iterable[Any]:
        return self.instance.get_runs(filters=dg.RunsFilter(tags={WAP_RUN_ID_TAG: logical_run_id}))

    def check_records(self, run_id: str) -> list[dict[str, Any]] | None:
        """Asset check evaluations; severity defaults to error and blocking to True (fail closed)."""
        try:
            check_records = self.instance.get_records_for_run(
                run_id,
                of_type=dg.DagsterEventType.ASSET_CHECK_EVALUATION,
            )
        except Exception:
            return None
        checks: list[dict[str, Any]] = []
        for record in getattr(check_records, "records", ()):
            entry = getattr(record, "event_log_entry", None)
            evaluation = getattr(entry, "asset_check_evaluation", None)
            if evaluation is None:
                continue
            storage_id = getattr(record, "storage_id", None) or getattr(entry, "storage_id", None)
            check: dict[str, Any] = {
                "event_id": f"dagster-quality:{storage_id}" if storage_id is not None else None,
                "passed": bool(getattr(evaluation, "passed", False)),
                "severity": promotion._severity_label(getattr(evaluation, "severity", None)),
                "blocking": bool(getattr(evaluation, "blocking", True)),
            }
            metadata = getattr(evaluation, "metadata", None)
            candidate = metadata.get("phlo/wap_candidate") if isinstance(metadata, dict) else None
            if isinstance(candidate, dg.JsonMetadataValue) and isinstance(candidate.value, dict):
                check["candidate"] = candidate.value
            checks.append(check)
        return checks

    def mark_promoted(self, run_id: str) -> None:
        self.instance.add_run_tags(run_id, {"phlo/wap_promoted": "true"})

    def evidence_source(self, *, project_id: str) -> Any:
        return DagsterRunEvidenceSource(self.instance, project_id=project_id)


def _approval_assets(context: Any) -> frozenset[str] | None:
    """Asset keys whose tags declare ``approve=True``; None when the graph is unreadable."""
    repository = getattr(context, "repository_def", None)
    if repository is None:
        return None
    try:
        graph = repository.asset_graph
        return frozenset(
            key.to_user_string()
            for key in graph.get_all_asset_keys()
            if requires_approval(graph.get(key).tags)
        )
    except Exception:
        logger.warning("wap_approval_policy_unavailable", exc_info=True)
        return None


def _asset_tags(context: Any) -> dict[str, dict[str, str]] | None:
    """Every asset's tags, where it declares its evidence providers; None when unreadable."""
    repository = getattr(context, "repository_def", None)
    if repository is None:
        return None
    try:
        graph = repository.asset_graph
        return {
            key.to_user_string(): dict(graph.get(key).tags or {})
            for key in graph.get_all_asset_keys()
        }
    except Exception:
        logger.warning("wap_asset_tags_unavailable", exc_info=True)
        return None


@dg.sensor(
    name="wap_auto_promotion_sensor",
    description="Puts private copies live once their checks pass",
    minimum_interval_seconds=DEFAULT_PROMOTION_INTERVAL_SECONDS,
    default_status=dg.DefaultSensorStatus.RUNNING,
)
def wap_auto_promotion_sensor(context: dg.SensorEvaluationContext):
    """Publish staging refs of terminal WAP runs whose checks passed (see promotion.promote_wap_runs)."""
    if (skip := promotion._wap_disabled_skip()) is not None:
        return dg.SkipReason(skip)
    cursor = promotion.promote_wap_runs(
        DagsterWapRunStore(context.instance),
        cursor=context.cursor,
        approval_policy=promotion.approval_policy(_approval_assets(context)),
        asset_tags=_asset_tags(context),
    )
    if cursor is not None:
        context.update_cursor(cursor)
    return None


@dg.sensor(
    name="wap_branch_cleanup_sensor",
    description="Deletes stale WAP pipeline branches past retention period",
    minimum_interval_seconds=DEFAULT_CLEANUP_INTERVAL_SECONDS,
    default_status=dg.DefaultSensorStatus.RUNNING,
)
def wap_branch_cleanup_sensor(context: dg.SensorEvaluationContext):
    """Delete stale WAP branches past retention (see promotion.cleanup_wap_branches)."""
    skip = promotion.cleanup_wap_branches(DagsterWapRunStore(context.instance))
    return dg.SkipReason(skip) if skip else None


@dg.sensor(
    name="wap_candidate_cleanup_sensor",
    description="Deletes old private copies that never went live (snapshot strategy)",
    minimum_interval_seconds=DEFAULT_CLEANUP_INTERVAL_SECONDS,
    default_status=dg.DefaultSensorStatus.RUNNING,
)
def wap_candidate_cleanup_sensor(context: dg.SensorEvaluationContext):
    """Abort stale candidate namespaces past retention (see promotion.cleanup_wap_candidates)."""
    skip = promotion.cleanup_wap_candidates(DagsterWapRunStore(context.instance))
    return dg.SkipReason(skip) if skip else None


def get_wap_definitions() -> dg.Definitions:
    """Return Dagster definitions for the WAP lifecycle sensors."""
    logger.debug("dagster_wap_definitions_built", sensor_count=3)
    return dg.Definitions(
        sensors=[
            wap_auto_promotion_sensor,
            wap_branch_cleanup_sensor,
            wap_candidate_cleanup_sensor,
        ],
    )
