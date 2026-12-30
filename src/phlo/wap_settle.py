"""Say how the publication of a held WAP run ended, when phlo cannot tell.

Two holds wait for something only a person can find out. After
``merge_outcome_unknown`` the target moved while phlo was publishing, and its
history does not say whether this run's data went in. After
``independent_gold_review_required`` a second person publishes the branch
outside phlo's own promotion, which phlo does not see. ``phlo wap settle``
records the answer under ``.phlo/state/wap-settlements``, and the next promotion
check acts on it: a published run is finished as usual, one that was not
published is published again through every check and approval.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from phlo.wap_requests import WapRequestError, WapRequests

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

Outcome = Literal["published", "not_published"]

OUTCOME_UNKNOWN = "merge_outcome_unknown"
REVIEW_REQUIRED = "independent_gold_review_required"


class SettleError(WapRequestError):
    """A settlement that cannot be recorded, with a reason fit to show a person."""


class WapSettlements(WapRequests):
    """What people said about the outcome of a project's held WAP runs."""

    folder = "wap-settlements"
    schema = "phlo.wap_settlement.v1"
    error = SettleError


def settle_refusal(report: Mapping[str, Any] | None, outcome: str) -> str | None:
    """Why this outcome cannot be recorded for a run, or None when it can."""
    if report is None:
        return "No such WAP run in this project."
    if report.get("strategy", "branch") != "branch":
        return "Only branch-strategy runs can be settled."
    if report.get("status") == "promoted" or report.get("merge_state") == "merged":
        return "The data of this run is already live."
    held_for = report.get("failure_reason")
    if held_for == REVIEW_REQUIRED and outcome == "not_published":
        return (
            "This run waits for a second person to put it live, so it is known not to be "
            "live. Delete its private copy with `phlo wap discard` if it is not wanted."
        )
    if held_for not in {OUTCOME_UNKNOWN, REVIEW_REQUIRED}:
        return f"phlo knows how this run stands ({held_for or report.get('status')})."
    return None


def request_settlement(
    project_root: Path,
    logical_run_id: str,
    outcome: Outcome,
    *,
    actor: str,
    reason: str,
    approve: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """Record how a held run's publication ended, for the next promotion check.

    ``approve`` runs once the run is known to wait for this answer and before it
    is recorded, so a caller can ask a person first (it raises to stop).
    """
    from phlo.wap_evidence import WapEvidence

    if not reason.strip():
        raise SettleError("Say how you know: a reason is required.")
    try:
        report = WapEvidence(project_root).read_report(logical_run_id)
    except ValueError as exc:
        raise SettleError(str(exc)) from exc
    refusal = settle_refusal(report, outcome)
    if refusal is not None or report is None:
        raise SettleError(f"Cannot settle {logical_run_id}: {refusal}")
    if approve is not None:
        approve()
    request = WapSettlements(project_root).record(
        logical_run_id,
        actor=actor,
        reason=reason,
        outcome=outcome,
        held_for=report["failure_reason"],
        source_hash=report.get("source_hash"),
    )
    if request.get("outcome") != outcome:
        raise SettleError(
            f"{request['actor']} already settled {logical_run_id} as "
            f"{str(request.get('outcome')).replace('_', ' ')}."
        )
    return request
