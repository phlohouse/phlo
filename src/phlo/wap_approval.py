"""Human sign-off between audit and publish: the ``approve=`` policy.

An asset declared with ``approve=True`` (or every asset, with
``wap.require_approval`` in ``phlo.yaml``) is still written and audited on its
WAP staging reference, but the promotion sensor holds publication until a
person approves the exact candidate. The policy is an asset tag, so every
decorator family carries it the same way and no engine is named here.

Decisions are bound to the candidate identity the promotion sensor will
publish: a versioned-catalog branch hash, or the candidate snapshot IDs of a
snapshot-promotion catalogue. A candidate that changes after review needs a new
decision. Each decision is written once, with an exclusive create, under
``.phlo/state/wap-approvals``; the WAP report keeps the copy that travels with
the run's evidence.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from phlo.exceptions import PhloConfigError

APPROVAL_TAG = "phlo/approve"
APPROVAL_REQUIRED = "required"
# Tag that asks for approval on SQL models (dbt, phlo-transform).
MODEL_TAG = "phlo:approve"
# ``required_by`` entry for runs gated by the project-wide policy.
PROJECT_POLICY = "wap.require_approval"

AWAITING_REASONS = frozenset({"approval_required", "approval_stale"})
Decision = Literal["approved", "rejected"]

_SCHEMA = "phlo.wap_approval.v1"
_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_LIMIT = 64 * 1024
_REASON_LIMIT = 2000


class ApprovalError(ValueError):
    """An approval request that cannot be recorded, with a user-facing message."""


class ApprovalConflict(ApprovalError):
    """A decision for this candidate already exists."""

    def __init__(self, existing: ApprovalDecision):
        super().__init__(
            f"Run {existing.logical_run_id} was already {existing.decision} "
            f"by {existing.actor} at {existing.decided_at}."
        )
        self.existing = existing


def approval_tags(approve: bool) -> dict[str, str]:
    """Return the asset tags for an ``approve=`` decorator argument."""
    if not isinstance(approve, bool):
        raise PhloConfigError(
            message=f"approve must be True or False, not {approve!r}",
            suggestions=["Use approve=True to hold publication until a person approves it"],
        )
    return {APPROVAL_TAG: APPROVAL_REQUIRED} if approve else {}


def requires_approval(tags: Mapping[str, Any] | None) -> bool:
    """Whether asset tags declare the approval policy."""
    return isinstance(tags, Mapping) and tags.get(APPROVAL_TAG) == APPROVAL_REQUIRED


def meta_approval(meta: Any) -> bool:
    """Read ``approve`` from a model's ``meta: {phlo: {approve: true}}`` block.

    Used by transform engines whose models are not Python decorators (dbt).
    Anything other than a boolean is refused rather than guessed.
    """
    if not isinstance(meta, Mapping):
        return False
    phlo_meta = meta.get("phlo")
    if not isinstance(phlo_meta, Mapping) or "approve" not in phlo_meta:
        return False
    return bool(approval_tags(phlo_meta["approve"]))


def model_approval(*, tags: Any = (), meta: Any = None) -> dict[str, str]:
    """Approval tags for a SQL model declared with the ``phlo:approve`` tag or meta."""
    tagged = isinstance(tags, (list, tuple, set, frozenset)) and MODEL_TAG in tags
    return approval_tags(tagged or meta_approval(meta))


@dataclass(frozen=True)
class ApprovalDecision:
    """One person's recorded decision on one candidate."""

    logical_run_id: str
    candidate: str
    decision: Decision
    actor: str
    decided_at: str
    reason: str | None = None
    channel: str = "cli"

    def to_report(self) -> dict[str, Any]:
        """Return the fields copied into the WAP report."""
        return {
            "candidate": self.candidate,
            "decided_by": self.actor,
            "decided_at": self.decided_at,
            "decision_reason": self.reason,
            "decision_channel": self.channel,
        }


def awaiting_candidate(report: Mapping[str, Any] | None) -> str | None:
    """Return the candidate a WAP report is waiting on a decision for, if any."""
    if not isinstance(report, Mapping):
        return None
    approval = report.get("approval")
    if (
        report.get("status") != "promotion_blocked"
        or report.get("failure_reason") not in AWAITING_REASONS
        or not isinstance(approval, Mapping)
        or approval.get("state") != "awaiting"
    ):
        return None
    candidate = approval.get("candidate")
    return candidate if isinstance(candidate, str) and candidate else None


class WapApprovals:
    """Write-once approval decisions for a project's WAP runs."""

    def __init__(self, project_root: Path):
        self.directory = project_root / ".phlo" / "state" / "wap-approvals"

    def path(self, logical_run_id: str, candidate: str) -> Path:
        """Locate the decision file for one candidate of one run."""
        if not _ID.fullmatch(logical_run_id):
            raise ApprovalError("Invalid WAP run ID.")
        if not candidate:
            raise ApprovalError("The private copy to decide on is unknown.")
        digest = hashlib.sha256(candidate.encode("utf-8")).hexdigest()[:32]
        return self.directory / f"{logical_run_id}.{digest}.json"

    def read(self, logical_run_id: str, candidate: str) -> ApprovalDecision | None:
        """Return the decision for this exact candidate, or None.

        Raises: ApprovalError when the record exists but cannot be trusted, so a
        damaged decision blocks publication instead of reading as absent.
        """
        path = self.path(logical_run_id, candidate)
        try:
            with path.open("rb") as handle:
                raw = handle.read(_LIMIT + 1)
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise ApprovalError(f"Approval record unreadable: {exc}") from exc
        try:
            payload = json.loads(raw)
            decision = ApprovalDecision(
                logical_run_id=payload["logical_run_id"],
                candidate=payload["candidate"],
                decision=payload["decision"],
                actor=payload["actor"],
                decided_at=payload["decided_at"],
                reason=payload.get("reason"),
                channel=payload.get("channel", "cli"),
            )
        except (ValueError, KeyError, TypeError) as exc:
            raise ApprovalError("Approval record is damaged.") from exc
        if (
            len(raw) > _LIMIT
            or payload.get("schema_version") != _SCHEMA
            or decision.logical_run_id != logical_run_id
            or decision.candidate != candidate
            or decision.decision not in ("approved", "rejected")
            or not isinstance(decision.actor, str)
            or not decision.actor
        ):
            raise ApprovalError("The approval does not match its run and private copy.")
        return decision

    def record(
        self,
        logical_run_id: str,
        *,
        candidate: str,
        decision: Decision,
        actor: str,
        reason: str | None = None,
        channel: str = "cli",
    ) -> ApprovalDecision:
        """Write a decision once; a second decision for the same candidate conflicts."""
        if decision not in ("approved", "rejected"):
            raise ApprovalError(f"Unknown decision {decision!r}.")
        if not actor or not actor.strip():
            raise ApprovalError("The approver's identity is unknown.")
        reason = (reason or "").strip() or None
        if decision == "rejected" and reason is None:
            raise ApprovalError("Give a reason when rejecting a run.")
        if reason is not None and len(reason) > _REASON_LIMIT:
            raise ApprovalError(f"The reason is longer than {_REASON_LIMIT} characters.")
        result = ApprovalDecision(
            logical_run_id=logical_run_id,
            candidate=candidate,
            decision=decision,
            actor=actor.strip(),
            decided_at=datetime.now(UTC).isoformat(),
            reason=reason,
            channel=channel,
        )
        path = self.path(logical_run_id, candidate)
        path.parent.mkdir(parents=True, exist_ok=True)
        raw = json.dumps({"schema_version": _SCHEMA, **asdict(result)}, indent=2).encode()
        # A unique temporary file per write: two decisions in one process (API
        # worker threads) must never share, truncate or rewrite each other's file.
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
        )
        temporary = Path(temporary_name)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            # A hard link is an atomic exclusive create of a complete file: a
            # concurrent approve and reject cannot both win, and a reader never
            # sees a partly written decision.
            os.link(temporary, path)
        except FileExistsError:
            existing = self.read(logical_run_id, candidate)
            # reason: only reachable if the record is deleted between link and read.
            if existing is None:  # pragma: no cover
                raise ApprovalError("Approval record changed during the decision.") from None
            raise ApprovalConflict(existing) from None
        finally:
            temporary.unlink(missing_ok=True)
        return result


def decide(
    project_root: Path,
    logical_run_id: str,
    *,
    decision: Decision,
    actor: str,
    expected_candidate: str | None = None,
    reason: str | None = None,
    channel: str = "cli",
) -> ApprovalDecision:
    """Record a decision on the candidate a run is currently waiting on.

    ``expected_candidate`` is what the person reviewed; when given it must match
    the candidate the run is waiting on, so a decision never lands on data that
    changed after review.
    """
    from phlo.wap_evidence import WapEvidence

    try:
        report = WapEvidence(project_root).read_report(logical_run_id)
    except ValueError as exc:
        raise ApprovalError(str(exc)) from exc
    if report is None:
        raise ApprovalError(f"No WAP run {logical_run_id} was found in this project.")
    candidate = awaiting_candidate(report)
    if candidate is None:
        status = report.get("status")
        raise ApprovalError(f"Run {logical_run_id} is not waiting for approval (status: {status}).")
    if expected_candidate is not None and expected_candidate != candidate:
        raise ApprovalError(
            f"Run {logical_run_id} changed since it was reviewed: it now waits on "
            f"private copy {candidate}. Review it again."
        )
    return WapApprovals(project_root).record(
        logical_run_id,
        candidate=candidate,
        decision=decision,
        actor=actor,
        reason=reason,
        channel=channel,
    )


def pending_approvals(project_root: Path) -> list[dict[str, Any]]:
    """List WAP runs waiting for a decision, newest first."""
    return [item for item in unpublished_runs(project_root) if item["candidate"] is not None]


# Why a run that ended is not published, where its report gives no reason.
_ENDED = frozenset({"promotion_blocked", "promotion_failed", "failed", "cancelled"})
# Reasons of a run that waits for something which may need a person.
_STUCK_REASONS = frozenset({"merge_outcome_unknown", "catalog_hash_unavailable"})
# A refused launch may have no staging branch whose clean-up ends it.
_REJECTED_SHOWN_FOR = timedelta(hours=24)


def unpublished_runs(project_root: Path) -> list[dict[str, Any]]:
    """List the WAP runs that ended or are held without being published, newest first.

    A run leaves the list once it is published or its staging data is gone.
    ``candidate`` is set only for a run that waits for a person's decision.
    """
    from phlo.wap_evidence import WapEvidence

    evidence = WapEvidence(project_root)
    items: list[dict[str, Any]] = []
    try:
        paths = sorted(evidence.directory.glob("*.json"))
    except OSError:
        return []
    for path in paths:
        try:
            report = evidence.read_report(path.stem)
        except ValueError:
            continue
        if report is None or not _unpublished(report):
            continue
        recorded = report.get("approval")
        approval = recorded if isinstance(recorded, dict) else {}
        reason = str(report.get("failure_reason") or report.get("status"))
        items.append(
            {
                "run_id": path.stem,
                "dagster_run_id": report.get("dagster_run_id"),
                "staging_ref": report.get("branch"),
                "target_ref": report.get("target_branch"),
                "reason": reason,
                "note": report.get("settlement_refused"),
                "assets": list(report.get("asset_selection") or []),
                "candidate": awaiting_candidate(report),
                "required_by": list(approval.get("required_by") or []),
                "stale": reason == "approval_stale",
                "waiting_since": approval.get("requested_at") or report.get("updated_at"),
            }
        )
    return sorted(items, key=lambda item: str(item["waiting_since"]), reverse=True)


def _unpublished(report: Mapping[str, Any]) -> bool:
    status = report.get("status")
    if report.get("cleanup_state") == "cleanup_complete":
        return False
    if status == "launch_rejected":
        try:
            ended = datetime.fromisoformat(str(report.get("updated_at")))
        except ValueError:
            return False
        return ended > datetime.now(UTC) - _REJECTED_SHOWN_FOR
    return status in _ENDED or report.get("failure_reason") in _STUCK_REASONS
