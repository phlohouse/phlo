"""Wait for a write-audit-publish run to be published, blocked or failed.

A WAP launch returns once the orchestrator accepts the run; the run then
executes and promotion publishes it on a later pass. Scripts, CI jobs and
schedulers that call ``phlo run --wait`` or ``phlo backfill`` need to
know when the data is on the target and whether it got there, so this follows
the run's WAP report until it settles. Each orchestrator passes a check for
its own run, so a run that failed ends the wait at once instead of at the
timeout.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from phlo.wap_evidence import WapEvidence

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# Report states that end a wait without publication. A blocked run may still
# be published later (for example once a person approves it), but the caller
# has to act first, so the wait reports it rather than holding on.
_SETTLED_UNPUBLISHED = frozenset(
    {
        "promotion_blocked",
        "promotion_failed",
        "failed",
        "cancelled",
        "launch_rejected",
        "launch_ambiguous",
    }
)
_MAX_POLL_FAILURES = 5


@dataclass(frozen=True)
class WapOutcome:
    """How a WAP run ended for the caller who waited on it.

    ``reason_code`` is ``published`` for a published run, otherwise the WAP
    report's failure reason (``asset_checks_failed``, ``approval_required``,
    ``target_hash_drift``, ...), the orchestrator's reason for a run that
    failed (``dagster_run_failed``, ``airflow_run_failed``, ...), or
    ``wait_timeout``. ``commit_hash`` is the target's hash after publication.
    """

    published: bool
    status: str
    reason_code: str
    logical_run_id: str
    run_id: str
    target_ref: str | None = None
    commit_hash: str | None = None
    message: str | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """The outcome as JSON for ``--json`` results."""
        payload: dict[str, Any] = {
            "published": self.published,
            "status": self.status,
            "reason_code": self.reason_code,
            "logical_run_id": self.logical_run_id,
            "run_id": self.run_id,
            "target_ref": self.target_ref,
            "commit_hash": self.commit_hash,
        }
        if self.message:
            payload["message"] = self.message
        return payload


@dataclass(frozen=True)
class RunEnded:
    """An orchestrator's word that the run failed and will never be published."""

    reason_code: str
    message: str


def outcome_from_report(
    report: dict[str, Any], *, logical_run_id: str, run_id: str
) -> WapOutcome | None:
    """The settled outcome a WAP report records, or ``None`` while it is still open."""
    status = str(report.get("status") or "")
    target = report.get("target_branch")
    if status == "promoted":
        return WapOutcome(
            published=True,
            status=status,
            reason_code="published",
            logical_run_id=logical_run_id,
            run_id=run_id,
            target_ref=target,
            commit_hash=report.get("target_hash_after"),
        )
    if status in _SETTLED_UNPUBLISHED:
        return WapOutcome(
            published=False,
            status=status,
            reason_code=str(report.get("failure_reason") or status),
            logical_run_id=logical_run_id,
            run_id=run_id,
            target_ref=target,
            message=report.get("review_message") or report.get("launch_error"),
        )
    return None


def wait_for_wap_outcome(
    *,
    logical_run_id: str,
    run_id: str,
    timeout_seconds: float,
    run_ended: Callable[[], RunEnded | None] | None = None,
    poll_seconds: float = 2.0,
    project_root: Path | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> WapOutcome:
    """Follow a launched WAP run until it is published, blocked or failed.

    ``run_ended`` asks the orchestrator whether the run failed; a failed run
    ends the wait at once (it will never be published). Transient polling
    failures are retried with backoff; five in a row raise. Running out of
    time returns ``wait_timeout``: the run carries on and is published or
    blocked as usual.
    """
    if project_root is None:
        from phlo.orchestrators.wap.launch import _evidence

        evidence = _evidence()
    else:
        evidence = WapEvidence(project_root)
    deadline = time.monotonic() + timeout_seconds
    failures = 0
    while True:
        try:
            report = evidence.read_report(logical_run_id) or {}
            ended = run_ended() if run_ended is not None else None
        except Exception:
            failures += 1
            if failures >= _MAX_POLL_FAILURES:
                raise
            sleep(min(poll_seconds * (2**failures), 30))
            continue
        failures = 0
        outcome = outcome_from_report(report, logical_run_id=logical_run_id, run_id=run_id)
        if outcome is not None:
            return outcome
        if ended is not None:
            return WapOutcome(
                published=False,
                status="failed",
                reason_code=ended.reason_code,
                logical_run_id=logical_run_id,
                run_id=run_id,
                target_ref=report.get("target_branch"),
                message=ended.message,
            )
        if time.monotonic() >= deadline:
            return WapOutcome(
                published=False,
                status=str(report.get("status") or "launched"),
                reason_code="wait_timeout",
                logical_run_id=logical_run_id,
                run_id=run_id,
                target_ref=report.get("target_branch"),
                message=(
                    f"Not settled after {timeout_seconds:g}s; the run carries on and "
                    "goes live or is blocked as usual."
                ),
            )
        sleep(poll_seconds)
