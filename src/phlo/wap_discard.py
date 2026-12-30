"""Discard an ended, unpublished WAP run's staging data now.

A WAP run that failed, was cancelled, failed its checks or was rejected keeps
its staging branch for audit until the cleanup sensor's retention period ends.
``phlo wap discard`` asks for that branch to go now: the request is written to
``.phlo/state/wap-discards`` and the promotion sensor (or Airflow's promotion
DAG) deletes the branch and its query catalogue on its next tick, after checking
again that nothing of the run was published or is still running.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from phlo.wap_requests import WapRequestError, WapRequests

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

# A launch rejected before any run started (refused, or its launcher died
# between preparing and submitting) wrote nothing to its staging branch.
_ENDED = frozenset({"failed", "cancelled", "launch_rejected"})
# Reasons a held run is not published as it is: its checks failed or did not
# say what they looked at, a person rejected it, the target it was audited
# against has moved on in the same tables, or its launch no longer verifies.
# A run that waits for a person's approval is rejected instead.
_NOT_PUBLISHED = frozenset(
    {
        "asset_checks_failed",
        "audit_candidate_binding_missing",
        "audit_candidate_changed",
        "quality_evidence_unavailable",
        "independent_gold_review_required",
        "approval_rejected",
        "target_hash_drift",
        "launch_manifest_or_immutable_tags_invalid",
        "wap_launch_context_invalid",
        "wap_strategy_mismatch",
    }
)


class DiscardError(WapRequestError):
    """A discard that cannot be requested, with a reason fit to show a person."""


def discard_refusal(report: Mapping[str, Any] | None) -> str | None:
    """Why a run's staging data cannot be discarded, or None when it can.

    Only runs that ended without publishing anything qualify: failed or
    cancelled runs, and runs held for one of ``_NOT_PUBLISHED``. A run whose merge
    started may hold the only copy of published data, so it never does.
    """
    if report is None:
        return "No such WAP run in this project."
    if report.get("strategy", "branch") != "branch":
        return "Only branch-strategy runs have a private copy to delete."
    if report.get("merge_state") in {"merge_started", "merged"} or report.get("status") in {
        "promoted",
        "merged",
    }:
        return (
            "The data of this run went live, or started to, so there is no private copy to delete."
        )
    if report.get("cleanup_state") == "cleanup_complete" or report.get("status") == (
        "cleanup_complete"
    ):
        return "The private copy of this run is already gone."
    status = report.get("status")
    ended = status in _ENDED or (
        status == "promotion_blocked" and report.get("failure_reason") in _NOT_PUBLISHED
    )
    if ended and not report.get("branch"):
        return "This run never wrote to a private copy, so there is nothing to delete."
    if ended:
        return None
    if report.get("failure_reason") in {"approval_required", "approval_stale"}:
        return "This run waits for a person's decision. Reject it with `phlo wap reject` first."
    return f"This run is still going, or may still go live (status: {status})."


class WapDiscards(WapRequests):
    """Write-once discard requests for a project's WAP runs."""

    folder = "wap-discards"
    schema = "phlo.wap_discard.v1"
    error = DiscardError


def request_discard(
    project_root: Path,
    logical_run_id: str,
    *,
    actor: str,
    reason: str | None = None,
    approve: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """Ask for an ended, unpublished run's staging data to be deleted now.

    ``approve`` runs once the run is known to be discardable and before the
    request is recorded, so a caller can ask a person first (it raises to stop).
    """
    from phlo.wap_evidence import WapEvidence

    try:
        report = WapEvidence(project_root).read_report(logical_run_id)
    except ValueError as exc:
        raise DiscardError(str(exc)) from exc
    refusal = discard_refusal(report)
    if refusal is not None:
        raise DiscardError(f"Cannot discard {logical_run_id}: {refusal}")
    if approve is not None:
        approve()
    return WapDiscards(project_root).record(logical_run_id, actor=actor, reason=reason)
