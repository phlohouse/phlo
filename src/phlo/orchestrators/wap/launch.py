"""Pre-launch write-audit-publish coordination shared by every orchestrator.

Prepares an isolated WAP staging ref and tags before the orchestrator starts
work, then keeps content-addressed launch manifests and lifecycle reports under
.phlo/wap-reports so promotion binds to the exact audited launch. Each
orchestrator submits the prepared launch its own way and records the physical
run ID it was given (persisted as ``dagster_run_id`` for report compatibility).
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import os
import tempfile
import time
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any

import phlo.telemetry as phlo_observe
from phlo._correlation import resolve_project_identity
from phlo.capabilities.interfaces import SnapshotPromotionCatalog, VersionedCatalog
from phlo.capabilities.resolver import resolve_capability
from phlo.capabilities.runtime import configured_project_id
from phlo.config.process import get_process_settings
from phlo.exceptions import PhloConfigError
from phlo.logging import get_logger
from phlo.orchestrators.wap.context import (
    WAP_BINDING_TAG,
    WapContext,
    WapPartitioning,
    resolve_wap_context,
    validate_wap_context,
)
from phlo.wap_evidence import WapEvidence

if TYPE_CHECKING:
    from collections.abc import Generator, Iterable

WAP_BRANCH_TAG = "phlo/wap_branch"
WAP_REF_TAG = "phlo/ref"
WAP_RUN_ID_TAG = "phlo/run_id"
WAP_PROJECT_ID_TAG = "phlo/project_id"
WAP_ATTEMPT_TAG = "phlo/attempt"
WAP_CATALOG_SYSTEM_TAG = "phlo/catalog_system"
WAP_BRANCH_PREFIX = "pipeline-run-"
WAP_STRATEGY_BRANCH = "branch"
WAP_STRATEGY_SNAPSHOT = "snapshot"
_PROMOTED_OUTCOME_FIELDS = frozenset({"failure_reason", "review_required", "review_message"})
logger = get_logger(__name__)


class WapStatus(StrEnum):
    """Commands accepted by the WAP report owner, not arbitrary status strings."""

    PREPARED = "branch_created"
    SUBMITTING = "launch_submitting"
    LAUNCH_UNKNOWN = "launch_ambiguous"
    REJECTED = "launch_rejected"
    LAUNCHED = "launched"
    PENDING = "promotion_pending"
    BLOCKED = "promotion_blocked"
    PUBLICATION_FAILED = "promotion_failed"
    PROMOTED = "promoted"
    FAILED = "failed"
    CANCELLED = "cancelled"
    CLEANED = "cleanup_complete"
    CLEANUP_PENDING = "cleanup_incomplete"
    INCOMPLETE = "incomplete"


_LAUNCH_STATES = frozenset(
    {"branch_created", "launch_submitting", "launch_ambiguous", "launch_rejected", "launched"}
)
_PUBLICATION_STATES = frozenset(
    {"promotion_pending", "promotion_blocked", "promotion_failed", "promoted"}
)
_TERMINAL_STATES = frozenset({"promoted", "failed", "cancelled", "launch_rejected"})
_IDENTITY_FIELDS = frozenset(
    {
        "branch",
        "strategy",
        "context",
        "launch_tags",
        "dagster_run_id",
        "launch_manifest_checksum",
        "launch_source_hash",
        "launch_target_hash_before",
        "asset_selection",
        "partitioning",
    }
)
_MERGE_RECEIPT_FIELDS = frozenset(
    {
        "source_hash",
        "target_branch",
        "target_hash_before",
        "target_hash_after",
        "release_id",
        "candidates",
    }
)
_PHASE_TRANSITIONS: dict[str, dict[str | None, frozenset[str]]] = {
    "launch_state": {
        None: _LAUNCH_STATES,
        "branch_created": _LAUNCH_STATES - {"branch_created"},
        "launch_submitting": frozenset({"launch_ambiguous", "launch_rejected", "launched"}),
        "launch_ambiguous": frozenset({"launched", "launch_rejected"}),
        "launch_rejected": frozenset(),
        "launched": frozenset(),
    },
    "publication_state": {
        None: _PUBLICATION_STATES,
        "promotion_pending": _PUBLICATION_STATES - {"promotion_pending"},
        "promotion_blocked": _PUBLICATION_STATES - {"promotion_blocked"},
        "promotion_failed": _PUBLICATION_STATES - {"promotion_failed"},
        "promoted": frozenset(),
    },
    "cleanup_state": {
        None: frozenset({"cleanup_complete", "cleanup_incomplete"}),
        "cleanup_incomplete": frozenset({"cleanup_complete"}),
        "cleanup_complete": frozenset(),
    },
    "merge_state": {
        None: frozenset({"merge_started", "merged", "merge_failed", "review_required"}),
        "merge_started": frozenset({"merged", "merge_failed", "review_required"}),
        "merge_failed": frozenset({"merge_started"}),
        "review_required": frozenset({"merge_started"}),
        "merged": frozenset(),
    },
}


def _validate_report_receipts(payload: dict[str, Any], updates: dict[str, Any]) -> None:
    """Keep immutable identity and acknowledged effects across all phase updates."""
    for field in _IDENTITY_FIELDS:
        if field in payload and field in updates and payload[field] != updates[field]:
            raise ValueError(f"WAP launch identity is immutable: {field}")
    if payload.get("merge_state") == "merged":
        if updates.get("merge_state", "merged") != "merged":
            raise ValueError("An acknowledged publication cannot regress")
        for field in _MERGE_RECEIPT_FIELDS:
            if field in payload and field in updates and payload[field] != updates[field]:
                raise ValueError(f"WAP publication receipt is immutable: {field}")
    if updates.get("merge_state", payload.get("merge_state")) == "merged":
        if updates.get("status") in {
            WapStatus.PUBLICATION_FAILED,
            WapStatus.BLOCKED,
            WapStatus.FAILED,
            WapStatus.CANCELLED,
            WapStatus.REJECTED,
        }:
            raise ValueError("An acknowledged publication cannot become failed or blocked")
        if "merge_state" in updates and payload.get("status") == WapStatus.REJECTED:
            raise ValueError("A launch that was refused has nothing to publish")
    if payload.get("source_deleted") and updates.get("source_deleted") is False:
        raise ValueError("Acknowledged cleanup cannot regress")


def _advance_report_phase(
    payload: dict[str, Any], updates: dict[str, Any], phase: str, state: str
) -> None:
    previous = payload.get(phase)
    if state != previous and state not in _PHASE_TRANSITIONS[phase].get(previous, frozenset()):
        raise ValueError(f"Invalid WAP {phase} transition: {previous} -> {state}")
    updates[phase] = state


def _apply_status_update(
    payload: dict[str, Any], updates: dict[str, Any], status: WapStatus | None
) -> None:
    """Advance the requested phase without replacing another phase's outcome."""
    old_status = payload.get("status")
    if status in {WapStatus.CLEANED, WapStatus.CLEANUP_PENDING}:
        _advance_report_phase(payload, updates, "cleanup_state", status)
        # Cleanup does not replace the execution/publication outcome.
        if old_status:
            updates["status"] = old_status
    elif status is not None:
        if old_status in _TERMINAL_STATES and status != old_status:
            raise ValueError("A terminal WAP outcome cannot regress")
        if status in _LAUNCH_STATES:
            if (
                payload.get("publication_state")
                or old_status == "launched"
                and status != old_status
            ):
                raise ValueError("Publication cannot return to launch preparation")
            _advance_report_phase(payload, updates, "launch_state", status)
        elif status in _PUBLICATION_STATES:
            _advance_report_phase(payload, updates, "publication_state", status)
        else:
            updates["execution_state"] = status


def _apply_report_update(payload: dict[str, Any], updates: dict[str, Any]) -> dict[str, Any]:
    """Advance separately owned phases under the versioned report writer lock."""
    if {"launch_state", "publication_state", "cleanup_state", "execution_state"} & updates.keys():
        raise ValueError("WAP phases can only change through a lifecycle command")
    status = WapStatus(updates["status"]) if "status" in updates else None
    _validate_report_receipts(payload, updates)
    if "merge_state" in updates:
        _advance_report_phase(payload, updates, "merge_state", updates["merge_state"])
    if "source_deleted" in updates:
        _advance_report_phase(
            payload,
            updates,
            "cleanup_state",
            "cleanup_complete" if updates["source_deleted"] else "cleanup_incomplete",
        )
    _apply_status_update(payload, updates, status)
    result = {**payload, **updates}
    if updates.get("delivery_complete") and result.get("status") != "promoted":
        raise ValueError("Evidence delivery cannot complete before publication")
    if status == WapStatus.PROMOTED:
        if result.get("merge_state") != "merged" or result.get("source_deleted") is not True:
            raise ValueError("Promotion requires publication and cleanup receipts")
        for field in _PROMOTED_OUTCOME_FIELDS:
            result.pop(field, None)
    return result


@contextlib.contextmanager
def wap_lifecycle_lock(path: Path, *, blocking: bool = True) -> Generator[None, None, None]:
    """Serialize read/transition/write across CLI and sensor processes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a+b") as handle:
        if os.name == "nt":
            import msvcrt

            handle.write(b"\0")
            handle.flush()
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK if blocking else msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                if not blocking and exc.errno in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}:
                    raise BlockingIOError(exc.errno, "WAP lifecycle lock is already held") from exc
                raise
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        yield


class WapLaunchError(RuntimeError):
    """Submission failed, optionally after the orchestrator accepted a physical run."""

    def __init__(self, message: str, *, run_id: str | None = None, rejected: bool = False) -> None:
        super().__init__(message)
        self.run_id = run_id
        self.rejected = rejected


def _evidence() -> WapEvidence:
    return WapEvidence(Path(get_process_settings().get("PHLO_PROJECT_PATH", ".")))


def _write_launch_manifest(
    *,
    logical_run_id: str,
    dagster_run_id: str,
    branch: str,
    tags: dict[str, str],
    source_hash: str | None,
    target_hash_before: str | None,
    context: WapContext | None = None,
    asset_selection: tuple[str, ...] | None = None,
    partitioning: WapPartitioning | None = None,
) -> str | None:
    """Write the immutable, content-addressed binding used for promotion.

    ``asset_selection``, when the orchestrator names it before launch, binds
    the run to exactly those asset keys: the worker and promotion refuse a run
    that carries the launch's tags with any other selection. ``partitioning``
    binds the partition it builds and which of those assets are partitioned.
    """
    payload = {
        "schema_version": "phlo.wap_launch_manifest.v1",
        "logical_run_id": logical_run_id,
        "dagster_run_id": dagster_run_id,
        "branch": branch,
        "tags": tags,
        "source_hash": source_hash,
        "target_branch": context.target_ref if context else "main",
        "target_hash_before": target_hash_before,
    }
    if context:
        payload["schema_version"] = "phlo.wap_launch_manifest.v2"
        payload["context"] = context.to_dict()
    if asset_selection is not None:
        payload["asset_selection"] = list(asset_selection)
    if partitioning is not None:
        payload["partitioning"] = partitioning.to_dict()
    serialized = json.dumps(payload, indent=2, sort_keys=True)
    checksum = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    path = _evidence().binding_path(logical_run_id, checksum)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_text(serialized, encoding="utf-8")
            # Read-only so a later launch cannot silently rewrite a binding
            # that promotion verifies by digest.
            path.chmod(0o444)
    except OSError:
        logger.warning(
            "wap_launch_manifest_write_failed",
            logical_run_id=logical_run_id,
            path=str(path),
            exc_info=True,
        )
        return None
    return checksum


def write_wap_report(
    logical_run_id: str, *, expected_version: int | None = None, **updates: Any
) -> bool:
    """Persist the durable WAP launch manifest and lifecycle audit record.

    The logical ID is created before GraphQL submission, so this record exists
    even when the orchestrator rejects a run or a response is lost in transit.
    """
    evidence = _evidence()
    try:
        path = evidence.report_path(logical_run_id)
        with wap_lifecycle_lock(path):
            try:
                snapshot = evidence.read_report_snapshot(logical_run_id, strict=True)
            except FileNotFoundError:
                payload = {}
            else:
                if snapshot is None:
                    return False
                payload = snapshot[1]
            version = int(payload.get("version", 0))
            if expected_version is not None and expected_version != version:
                return False
            updated = _apply_report_update(payload, updates)
            if version and updated == payload:
                # Nothing new: a held run is looked at every few seconds, and
                # each write would keep one more copy of the same report.
                return True
            payload = updated
            now = datetime.now(UTC).isoformat()
            payload.update(
                created_at=payload.get("created_at", now),
                schema_version="phlo.wap_report.v2",
                run_id=logical_run_id,
                updated_at=now,
                version=version + 1,
            )
            raw = evidence.encode_report(payload)
            # Publish the immutable snapshot before the mutable pointer. A
            # failed snapshot write must not acknowledge an unrecorded update.
            snapshot_path = evidence.snapshot_path(logical_run_id, hashlib.sha256(raw).hexdigest())
            snapshot_path.parent.mkdir(parents=True, exist_ok=True)
            if not snapshot_path.exists():
                snapshot_path.write_bytes(raw)
            with tempfile.NamedTemporaryFile(
                mode="wb", dir=path.parent, prefix=f".{path.name}.", delete=False
            ) as temporary:
                temporary.write(raw)
                temporary.flush()
                os.fsync(temporary.fileno())
                temporary_path = Path(temporary.name)
            try:
                temporary_path.replace(path)
            finally:
                temporary_path.unlink(missing_ok=True)
    except (OSError, ValueError, RecursionError):
        logger.warning("wap_report_update_refused", logical_run_id=logical_run_id, exc_info=True)
        return False
    return True


@dataclass(frozen=True)
class WapLaunch:
    """The logical identity and staging ref prepared before an orchestrator run starts.

    ``branch`` carries the staging ref for both strategies: a versioned-catalog
    branch under the ``branch`` strategy, or a candidate namespace under the
    ``snapshot`` strategy. ``catalog`` is the provider bound to that strategy.
    """

    logical_run_id: str
    branch: str
    catalog: Any
    created_branch: bool
    source_hash: str | None
    target_hash_before: str | None
    project_id: str
    attempt: int
    strategy: str = WAP_STRATEGY_BRANCH
    # The resolved catalog provider's name ("nessie", "polaris", ...) — the
    # system that owns the staging ref. Carried as a run tag so sensors and
    # telemetry build branch://<system>/<ref> entities against the right
    # owner instead of assuming Nessie.
    catalog_system: str | None = None
    context: WapContext | None = None
    binding_checksum: str | None = None
    # The asset keys the launch runs, sorted, in the orchestrator's key form;
    # None when the orchestrator selects its assets after launch.
    asset_selection: tuple[str, ...] | None = None
    # The partition the launch builds and which selected assets are
    # partitioned; None when the orchestrator decides partitions per run.
    partitioning: WapPartitioning | None = None

    @classmethod
    def recover(cls, logical_run_id: str) -> WapLaunch:
        """Recover a prepared identity from its verified, pre-submission seal."""
        evidence = _evidence()
        report = evidence.read_report(logical_run_id) or {}
        tags = report.get("launch_tags", {})
        project = resolve_project_identity(tags, configured_project_id())
        checksum = tags.get(WAP_BINDING_TAG, "")
        binding = evidence.read_execution_seal(
            logical_run_id, checksum, tags, project_id=project.project_id or ""
        )
        if binding is None:
            raise WapLaunchError("Cannot recover WAP launch without a verified execution seal")
        context = WapContext(**binding["context"])
        return cls(
            logical_run_id=logical_run_id,
            branch=binding["branch"],
            catalog=None,
            created_branch=False,
            source_hash=binding["source_hash"],
            target_hash_before=binding["target_hash_before"],
            project_id=tags[WAP_PROJECT_ID_TAG],
            attempt=int(tags[WAP_ATTEMPT_TAG]),
            strategy=context.strategy,
            catalog_system=tags.get(WAP_CATALOG_SYSTEM_TAG),
            context=context,
            binding_checksum=checksum,
            asset_selection=_selection(binding.get("asset_selection")),
            partitioning=WapPartitioning.from_dict(binding.get("partitioning")),
        )

    @property
    def tags(self) -> dict[str, str]:
        """Return the run tags that bind stages to this WAP staging ref."""
        tags = {
            WAP_RUN_ID_TAG: self.logical_run_id,
            WAP_BRANCH_TAG: self.branch,
            WAP_REF_TAG: self.branch,
            WAP_PROJECT_ID_TAG: self.project_id,
            WAP_ATTEMPT_TAG: str(self.attempt),
        }
        if self.catalog_system:
            tags[WAP_CATALOG_SYSTEM_TAG] = str(self.catalog_system)
        if self.context:
            tags["environment"] = self.context.environment
        if self.binding_checksum:
            tags[WAP_BINDING_TAG] = self.binding_checksum
        return tags

    def seal(self) -> WapLaunch:
        """Persist routing proof before GraphQL can schedule execution."""
        checksum = _write_launch_manifest(
            logical_run_id=self.logical_run_id,
            dagster_run_id="",
            branch=self.branch,
            tags=self.tags,
            source_hash=self.source_hash,
            target_hash_before=self.target_hash_before,
            context=self.context,
            asset_selection=self.asset_selection,
            partitioning=self.partitioning,
        )
        if checksum is None:
            raise PhloConfigError(message="Cannot persist WAP execution binding; branch retained")
        return replace(self, binding_checksum=checksum)

    def cleanup_if_created(self) -> None:
        """Remove only the staging ref created by this launch attempt.

        Normal WAP callers intentionally do not invoke this method: retained
        refs and their reports are the audit trail for failed checks.
        """
        if not self.created_branch:
            return
        if self.strategy == WAP_STRATEGY_SNAPSHOT:
            self.catalog.abort_candidates(namespace=self.branch)
        else:
            self.catalog.delete_branch(self.branch)

    def record_launch_result(
        self,
        *,
        status: str,
        dagster_run_id: str | None = None,
        error: str | None = None,
    ) -> bool:
        """Update the pre-created manifest without changing its staging binding."""
        updates: dict[str, Any] = {
            "status": status,
            "strategy": self.strategy,
            "branch": self.branch,
            "launch_tags": self.tags,
            # These are immutable launch facts.  Promotion's source_hash and
            # target_hash_before instead describe the current merge attempt.
            # Under the snapshot strategy they record the release-pointer
            # revision the promotion CAS guard compares against.
            "launch_source_hash": self.source_hash,
            "launch_target_hash_before": self.target_hash_before,
            "source_hash": self.source_hash,
            "target_branch": self.context.target_ref if self.context else "main",
            "target_hash_before": self.target_hash_before,
        }
        if dagster_run_id is not None:
            updates["dagster_run_id"] = dagster_run_id
        if error is not None:
            updates["launch_error"] = error
        if status == "launch_rejected":
            # Names the reason, so that promotion removes the empty staging branch.
            updates["failure_reason"] = "launch_rejected"
        if self.context:
            updates["context"] = self.context.to_dict()
        if self.asset_selection is not None:
            updates["asset_selection"] = list(self.asset_selection)
        if self.partitioning is not None:
            updates["partitioning"] = self.partitioning.to_dict()
        if dagster_run_id is not None:
            checksum = _write_launch_manifest(
                logical_run_id=self.logical_run_id,
                dagster_run_id=dagster_run_id,
                branch=self.branch,
                tags=self.tags,
                source_hash=self.source_hash,
                target_hash_before=self.target_hash_before,
                context=self.context,
                asset_selection=self.asset_selection,
                partitioning=self.partitioning,
            )
            if checksum is None:
                return False
            updates["launch_manifest_checksum"] = checksum
        return write_wap_report(self.logical_run_id, **updates)


def _prepare_snapshot_wap_launch(
    *,
    logical_run_id: str,
    project_id: str,
    attempt: int,
    environment: str | None = None,
    asset_selection: tuple[str, ...] | None = None,
    partitioning: WapPartitioning | None = None,
) -> WapLaunch:
    """Open a run-scoped candidate namespace on a snapshot-promotion catalogue."""
    resolution = resolve_capability("catalog")
    if resolution is None or not (
        resolution.support.supports_promote and resolution.support.supports_snapshots
    ):
        raise PhloConfigError(
            message=("WAP snapshot strategy requires a catalogue with snapshot promotion support."),
            suggestions=[
                "Configure a snapshot-promotion catalogue such as phlo-polaris, or set "
                "wap.strategy to 'branch' for a versioned catalogue such as phlo-nessie."
            ],
        )
    catalog: Any = resolution.provider
    if not isinstance(catalog, SnapshotPromotionCatalog):
        raise PhloConfigError(
            message="Configured catalogue does not implement snapshot-based WAP promotion.",
            suggestions=[
                "Configure a SnapshotPromotionCatalog-compatible provider, or set "
                "wap.strategy to 'branch'."
            ],
        )

    catalog_system = str(getattr(resolution, "name", None) or "catalog")
    namespace = f"{WAP_BRANCH_PREFIX}{logical_run_id}"
    context = resolve_wap_context(environment, resolution=resolution)
    revision = int(catalog.release_revision())
    phlo_observe.emit(
        "wap.branch.create",
        category="wap",
        outcome="success",
        attributes={
            "branch": namespace,
            "strategy": WAP_STRATEGY_SNAPSHOT,
            "phlo_run_id": logical_run_id,
            "project_id": project_id,
            "source_hash": str(revision),
        },
        correlation={"branch": namespace},
        # The snapshot staging ref is a candidate namespace owned by the
        # resolved catalog (e.g. polaris), not a Nessie branch — the entity id
        # must name the system that actually owns it.
        entities={"branch": phlo_observe.branch_entity_id(namespace, system=catalog_system)},
    )
    launch = WapLaunch(
        logical_run_id=logical_run_id,
        branch=namespace,
        catalog=catalog,
        created_branch=True,
        source_hash=str(revision),
        target_hash_before=str(revision),
        project_id=project_id,
        attempt=attempt,
        strategy=WAP_STRATEGY_SNAPSHOT,
        catalog_system=catalog_system,
        context=context,
        asset_selection=asset_selection,
        partitioning=partitioning,
    ).seal()
    if not launch.record_launch_result(status="branch_created"):
        raise PhloConfigError(
            message=f"Could not persist the WAP launch report for namespace {namespace!r}.",
            suggestions=[
                "Repair .phlo/wap-reports storage before retrying; the candidate namespace "
                "was retained."
            ],
        )
    return launch


def _selection(keys: Iterable[str] | None) -> tuple[str, ...] | None:
    """A launch's asset selection in its sealed form: unique, sorted keys."""
    if keys is None:
        return None
    selection = tuple(sorted({str(key) for key in keys}))
    if not selection or any(not key.strip() for key in selection):
        raise PhloConfigError(message="A WAP launch needs at least one named asset")
    return selection


def prepare_wap_launch(
    *,
    logical_run_id: str,
    environment: str | None = None,
    asset_selection: Iterable[str] | None = None,
    partitioning: WapPartitioning | None = None,
) -> WapLaunch:
    """Create a WAP staging ref and tags before asking the orchestrator to start work.

    ``asset_selection`` seals the asset keys the run will build (all of them
    land on the one staging ref and publish as one commit). ``partitioning``
    seals the partition key and which of those assets build it; the others
    are unpartitioned and rebuilt whole in the same run.
    """
    selection = _selection(asset_selection)
    if partitioning is not None and (
        selection is None or not set(partitioning.partitioned_assets) <= set(selection)
    ):
        raise PhloConfigError(
            message="WAP partitioning names assets outside the sealed asset selection"
        )
    from phlo.infrastructure.config import load_wap_config

    project = resolve_project_identity(configured_project=configured_project_id())
    if not project.project_id:
        raise PhloConfigError(
            message="WAP materialization requires PHLO_PROJECT for run correlation.",
            suggestions=["Set PHLO_PROJECT before retrying the WAP materialization."],
        )
    attempt = 1
    strategy = load_wap_config().strategy
    if strategy == WAP_STRATEGY_SNAPSHOT:
        return _prepare_snapshot_wap_launch(
            logical_run_id=logical_run_id,
            project_id=project.project_id,
            attempt=attempt,
            environment=environment,
            asset_selection=selection,
            partitioning=partitioning,
        )

    resolution = resolve_capability("catalog")
    if resolution is None or not (
        resolution.support.supports_refs and resolution.support.supports_promote
    ):
        active = f" (the active catalogue, {resolution.name}, has none)" if resolution else ""
        raise PhloConfigError(
            message=(
                "WAP materialization requires a catalogue with refs and promotion support"
                f"{active}. Nothing was written."
            ),
            suggestions=[
                "Configure a versioned catalogue such as phlo-nessie before enabling wap.",
                "Or set wap.enabled: false in phlo.yaml to write to the catalogue directly.",
            ],
        )

    catalog: Any = resolution.provider
    if not isinstance(catalog, VersionedCatalog):
        raise PhloConfigError(
            message="Configured catalogue does not implement the WAP branch lifecycle.",
            suggestions=["Configure a VersionedCatalog-compatible provider before using --wap."],
        )

    context = resolve_wap_context(environment, resolution=resolution)
    branch = f"{WAP_BRANCH_PREFIX}{logical_run_id}"
    if catalog.get_branch_hash(branch):
        raise PhloConfigError(
            message=f"WAP branch {branch!r} already exists; refusing to reuse it for a new run.",
            suggestions=["Retry the command to create a new WAP branch."],
        )

    catalog_system = str(getattr(resolution, "name", "") or "") or None
    ensure_history = getattr(catalog, "ensure_ref_history", None)
    if callable(ensure_history):
        # A branch of a ref without commits could never be rebased onto it.
        ensure_history(context.target_ref)
    target_hash_before = catalog.get_branch_hash(context.target_ref)
    if not target_hash_before:
        raise PhloConfigError(
            message="Configured WAP target ref is missing or unavailable; no fallback"
        )
    with phlo_observe.wap_branch_create(branch=branch, base_branch=context.target_ref) as branch_op:
        # Branch at the hash recorded as the launch base, not whatever the
        # target is by now: rebase and drift checks compare against it.
        if (
            catalog.create_branch(branch, from_ref=context.target_ref, from_hash=target_hash_before)
            is None
        ):
            raise PhloConfigError(
                message=f"Could not create WAP branch {branch!r} from {context.target_ref!r}.",
                suggestions=[
                    "Confirm the configured catalogue can create branches from the target."
                ],
            )
        # wap_branch_create pins the branch entity to nessie; restamp it with
        # the resolved catalog system so a non-Nessie VersionedCatalog owns its
        # own branch entity (same convention as the snapshot path).
        branch_entity = phlo_observe.branch_entity_id(branch, system=catalog_system or "nessie")
        if branch_entity:
            with contextlib.suppress(Exception):
                branch_op.set_entity("branch", branch_entity)
        branch_op.set(
            phlo_run_id=logical_run_id,
            project_id=project.project_id,
            strategy=WAP_STRATEGY_BRANCH,
        )

    try:
        source_hash = catalog.get_branch_hash(branch)
        if source_hash != target_hash_before:
            raise PhloConfigError(
                message="WAP target moved during branch creation; branch retained"
            )
        launch = WapLaunch(
            logical_run_id=logical_run_id,
            branch=branch,
            catalog=catalog,
            created_branch=True,
            source_hash=source_hash,
            target_hash_before=target_hash_before,
            project_id=project.project_id,
            attempt=attempt,
            catalog_system=catalog_system,
            context=context,
            asset_selection=selection,
            partitioning=partitioning,
        ).seal()
        if not launch.record_launch_result(status="branch_created"):
            raise PhloConfigError(
                message=f"Could not persist the WAP launch report for branch {branch!r}.",
                suggestions=[
                    "Repair .phlo/wap-reports storage before retrying; the branch was retained."
                ],
            )
        return launch
    except Exception as exc:
        # Name what this attempt created, so whoever records the failure can
        # have promotion's cleanup remove exactly that branch (and no other).
        exc.__dict__["wap_created_branch"] = (branch, target_hash_before)
        raise


@contextlib.contextmanager
def bind_wap_audit(run: Any) -> Generator[dict[str, Any], None, None]:
    """Bind a read-only check to a stable WAP branch, or do nothing in legacy mode.

    Query the run's candidate ref inside this scope and attach the returned
    metadata to the check result. A branch change during the check raises rather
    than emitting an approval for a state the check may not have read.
    """
    from phlo.infrastructure.config import load_wap_config

    require_binding = load_wap_config().require_candidate_bound_checks
    # Validate launch policy before allowing a tagged run to use legacy mode.
    # Live configuration cannot downgrade an already strict launch.
    if require_binding or (run.tags or {}).get(WAP_BRANCH_TAG):
        verify_wap_execution(run)
    if not require_binding:
        yield {}
        return
    resolution = resolve_capability("catalog")
    if resolution is None:
        raise ValueError("WAP audit catalogue unavailable")
    catalog = resolution.provider
    branch = run.tags[WAP_BRANCH_TAG]
    source_hash = catalog.get_branch_hash(branch)
    if not isinstance(source_hash, str) or not source_hash:
        raise ValueError("WAP audit candidate hash unavailable")
    yield {"phlo/wap_candidate": {"ref": branch, "hash": source_hash}}
    if catalog.get_branch_hash(branch) != source_hash:
        raise ValueError("WAP audit candidate changed during check; re-audit the candidate")


def verify_wap_execution(
    run: Any, *, capability_overrides: dict[str, str] | None = None
) -> dict[str, Any]:
    """Wait for trusted launch acknowledgement before allowing any asset writes.

    Returns the verified launch binding, so an asset step can check its own
    partition against it (:func:`validate_asset_partition`).
    """
    tags = run.tags or {}
    logical_run_id = tags.get(WAP_RUN_ID_TAG, "")
    checksum = tags.get(WAP_BINDING_TAG, "")
    if not logical_run_id and not checksum:
        # Started by the orchestrator itself (its UI's materialize button, a
        # job of its own): no launch prepared a staging ref for it.
        raise PhloConfigError(
            message="write-audit-publish is on and this run was not started by phlo, so it "
            "has no private copy to write to. Nothing was written.",
            suggestions=[
                "Start the run with `phlo run <asset>` or from the Observatory; "
                "a cron or watch on the asset starts its own runs.",
                "Runs started in the orchestrator's own UI are refused while wap.enabled is true.",
            ],
        )
    evidence = _evidence()
    project = resolve_project_identity(tags, configured_project_id())
    binding = evidence.read_execution_seal(
        logical_run_id, checksum, tags, project_id=project.project_id or ""
    )
    if binding is None:
        raise PhloConfigError(
            message="WAP execution binding invalid or legacy_launch_context_missing: "
            "retain branch; review and relaunch"
        )
    if capability_overrides:
        raise PhloConfigError(message="WAP execution capability routing is invalid")
    validate_wap_context(run, binding)
    # GraphQL assigns physical IDs. A first-claim-wins file would let a run
    # carrying copied tags win a race against the intended run. Only the
    # launcher's acknowledgement may register that identity. Lost responses
    # block execution and retain the branch instead of guessing ownership.
    deadline = time.monotonic() + 30
    while True:
        report = evidence.read_report(logical_run_id) or {}
        if report.get("dagster_run_id"):
            registered = evidence.verify(
                logical_run_id, run.run_id, tags, project_id=project.project_id
            )
            if registered is None:
                raise PhloConfigError(
                    message="WAP physical run does not match trusted launch registration: "
                    f"this is not the run WAP launch {logical_run_id} started (a "
                    "re-execution, or a run carrying its tags). Nothing was written.",
                    suggestions=[
                        "Start a new run with `phlo run <asset>`; each WAP run "
                        "stages on a branch of its own."
                    ],
                )
            validate_wap_context(run, binding)
            return binding
        if time.monotonic() >= deadline:
            raise PhloConfigError(
                message="WAP launch registration unavailable; branch retained; review launch response"
            )
        time.sleep(0.1)
