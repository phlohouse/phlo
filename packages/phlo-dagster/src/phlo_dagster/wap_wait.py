"""Wait for a Write-Audit-Publish run to be published, blocked or failed.

A WAP launch returns once Dagster accepts the run; the run then executes and
the promotion sensor publishes it on a later tick. Scripts, CI jobs and
schedulers that call ``phlo materialize --wait`` or ``phlo backfill`` need
to know when the data is on the target and whether it got there, so this
follows the run in Dagster and its WAP report until one of them settles.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from phlo.wap_evidence import WapEvidence

from phlo_dagster.operations import get_run_status
from phlo_dagster.settings import get_process_settings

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
_FAILED_RUN_STATUSES = frozenset({"FAILURE", "CANCELED", "CANCELLED", "ABORTED"})
_MAX_POLL_FAILURES = 5


@dataclass(frozen=True)
class WapOutcome:
    """How a WAP run ended for the caller who waited on it.

    ``reason_code`` is ``published`` for a published run, otherwise the WAP
    report's failure reason (``asset_checks_failed``, ``approval_required``,
    ``target_hash_drift``, ...), ``dagster_run_<status>`` for a run that
    failed, or ``wait_timeout``. ``commit_hash`` is the target's hash after
    publication.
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


def _outcome_from_report(
    report: dict[str, Any], *, logical_run_id: str, run_id: str
) -> WapOutcome | None:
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
    dagster_url: str,
    access_token: str | None,
    timeout_seconds: float,
    poll_seconds: float = 2.0,
    project_root: Path | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> WapOutcome:
    """Follow a launched WAP run until it is published, blocked or failed.

    A run that fails in Dagster ends the wait at once (it will never be
    published). Transient polling failures are retried with backoff; five in a
    row raise. Running out of time returns ``wait_timeout``: the run carries
    on and is published or blocked as usual.
    """
    root = project_root or Path(get_process_settings().get("PHLO_PROJECT_PATH", "."))
    evidence = WapEvidence(root)
    deadline = time.monotonic() + timeout_seconds
    failures = 0
    while True:
        try:
            report = evidence.read_report(logical_run_id) or {}
            run_status = asyncio.run(
                get_run_status(dagster_url=dagster_url, run_id=run_id, access_token=access_token)
            ).upper()
        except Exception:
            failures += 1
            if failures >= _MAX_POLL_FAILURES:
                raise
            sleep(min(poll_seconds * (2**failures), 30))
            continue
        failures = 0
        outcome = _outcome_from_report(report, logical_run_id=logical_run_id, run_id=run_id)
        if outcome is not None:
            return outcome
        if run_status in _FAILED_RUN_STATUSES:
            return WapOutcome(
                published=False,
                status="failed",
                reason_code=f"dagster_run_{run_status.lower()}",
                logical_run_id=logical_run_id,
                run_id=run_id,
                target_ref=report.get("target_branch"),
                message=f"The Dagster run ended {run_status}; nothing was published.",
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
                    f"Not settled after {timeout_seconds:g}s; the run carries on and is "
                    "published or blocked as usual."
                ),
            )
        sleep(poll_seconds)
