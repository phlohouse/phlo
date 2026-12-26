"""Discard an ended, unpublished WAP run's staging data now.

A WAP run that failed, was cancelled, failed its checks or was rejected keeps
its staging branch for audit until the cleanup sensor's retention period ends.
``phlo wap discard`` asks for that branch to go now: the request is written to
``.phlo/state/wap-discards`` and the promotion sensor (or Airflow's promotion
DAG) deletes the branch and its query catalog on its next tick, after checking
again that nothing of the run was published or is still running.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_SCHEMA = "phlo.wap_discard.v1"
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_LIMIT = 16 * 1024
_REASON_LIMIT = 2000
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


class DiscardError(ValueError):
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
        return "Only branch-strategy runs have a staging branch to discard."
    if report.get("merge_state") in {"merge_started", "merged"} or report.get("status") in {
        "promoted",
        "merged",
    }:
        return "This run was published (or its publication started); there is nothing to discard."
    if report.get("cleanup_state") == "cleanup_complete" or report.get("status") == (
        "cleanup_complete"
    ):
        return "This run's staging data is already gone."
    status = report.get("status")
    ended = status in _ENDED or (
        status == "promotion_blocked" and report.get("failure_reason") in _NOT_PUBLISHED
    )
    if ended and not report.get("branch"):
        return "This run never staged anything, so there is nothing to discard."
    if ended:
        return None
    if report.get("failure_reason") in {"approval_required", "approval_stale"}:
        return "This run waits for a person's decision. Reject it with `phlo wap reject` first."
    return f"This run is still going or may still be published (status: {status})."


class WapDiscards:
    """Write-once discard requests for a project's WAP runs."""

    def __init__(self, project_root: Path):
        self.directory = project_root / ".phlo" / "state" / "wap-discards"

    def path(self, logical_run_id: str) -> Path:
        """Locate the request file for one run."""
        if not _ID.fullmatch(logical_run_id):
            raise DiscardError("Invalid WAP run ID.")
        return self.directory / f"{logical_run_id}.json"

    def read(self, logical_run_id: str) -> dict[str, Any] | None:
        """Return the request for this run, or None when there is none or it is damaged."""
        try:
            with self.path(logical_run_id).open("rb") as handle:
                raw = handle.read(_LIMIT + 1)
            payload = json.loads(raw)
        except (OSError, ValueError, DiscardError):
            return None
        if (
            len(raw) > _LIMIT
            or not isinstance(payload, dict)
            or payload.get("schema_version") != _SCHEMA
            or payload.get("logical_run_id") != logical_run_id
            or not isinstance(payload.get("actor"), str)
        ):
            return None
        return payload

    def requested(self) -> list[str]:
        """Runs with a discard request, oldest name first."""
        try:
            names = sorted(path.stem for path in self.directory.glob("*.json"))
        except OSError:
            return []
        return [name for name in names if _ID.fullmatch(name)]

    def record(self, logical_run_id: str, *, actor: str, reason: str | None) -> dict[str, Any]:
        """Write a request once; asking again keeps the first request."""
        if not actor or not actor.strip():
            raise DiscardError("Who is asking is unknown.")
        reason = (reason or "").strip() or None
        if reason is not None and len(reason) > _REASON_LIMIT:
            raise DiscardError(f"The reason is longer than {_REASON_LIMIT} characters.")
        existing = self.read(logical_run_id)
        if existing is not None:
            return existing
        payload = {
            "schema_version": _SCHEMA,
            "logical_run_id": logical_run_id,
            "actor": actor.strip(),
            "requested_at": datetime.now(UTC).isoformat(),
            "reason": reason,
        }
        path = self.path(logical_run_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
        )
        temporary = Path(temporary_name)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(json.dumps(payload, indent=2).encode())
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(temporary, path)
        except FileExistsError:
            return self.read(logical_run_id) or payload
        finally:
            temporary.unlink(missing_ok=True)
        return payload

    def finish(self, logical_run_id: str) -> None:
        """Remove a request once it has been carried out or can never be."""
        try:
            self.path(logical_run_id).unlink(missing_ok=True)
        except (OSError, DiscardError):
            return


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
