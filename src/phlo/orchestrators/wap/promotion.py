"""write-audit-publish promotion and cleanup shared by every orchestrator.

Promotes a run's staging ref (a versioned-catalog branch, or candidate
snapshots) once the run succeeded and its blocking checks passed, holds runs
that need a person's approval, and removes staging refs past retention.

The orchestrator supplies a :class:`WapRunStore`: its terminal runs, the runs
carrying a logical WAP run ID, each run's check outcomes, and its run
evidence. Dagster calls these from sensors, Airflow from a platform DAG.
"""

from __future__ import annotations

import hashlib
import json
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from phlo._attempt import attempt_from_tags
from phlo._correlation import ProjectIdentity, resolve_project_identity
from phlo.capabilities.interfaces import (
    CommitMetadata,
    IndependentReviewRequired,
    PublishedViewRebinder,
    RefQueryCatalogManager,
    SnapshotPromotionCatalog,
    VersionedCatalog,
)
from phlo.capabilities.resolver import resolve_capability
from phlo.capabilities.runtime import configured_project_id
from phlo.config.process import get_process_settings
from phlo.hooks.bus import get_hook_bus
from phlo.hooks.events import HookCorrelation, QualityResultEvent
from phlo.logging import get_logger
from phlo.orchestrators.wap.context import validate_wap_context
from phlo.orchestrators.wap.launch import (
    WAP_BRANCH_TAG,
    WAP_CATALOG_SYSTEM_TAG,
    WAP_STRATEGY_BRANCH,
    WAP_STRATEGY_SNAPSHOT,
    write_wap_report,
)
from phlo.plugins.observatory_settings import StorageUnavailableError, get_operational_settings
from phlo.run_evidence.declared import union_declared_providers
from phlo.run_evidence.emit import emit_observation
from phlo.run_evidence.hooks import UNDECLARED_EVIDENCE_PROVIDER
from phlo.run_evidence.profiles import (
    compose_evidence_profile,
    discover_evidence_contributions,
    run_contribution_ids,
)
from phlo.run_evidence.reconciliation import RequiredEvidenceProfile, RunReconciler
from phlo.run_evidence.store import default_run_evidence_store
from phlo.wap_approval import (
    PROJECT_POLICY,
    ApprovalDecision,
    ApprovalError,
    WapApprovals,
)
from phlo.wap_evidence import VerifiedWapEvidence, WapEvidence

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

logger = get_logger(__name__)


class WapRunStore(Protocol):
    """What promotion and cleanup read from, and record in, an orchestrator.

    Runs are the orchestrator's own objects: they need ``run_id`` (the physical
    ID), ``tags`` (the launch's WAP tags), ``status`` (a terminal state name
    such as ``success``, ``failure`` or ``canceled``; anything else is active)
    and optionally ``asset_selection`` (asset keys, as strings or objects with
    ``to_user_string()``) and ``job_name``. A store may name its orchestrator
    in ``orchestrator`` (``dagster`` when absent) for failure reasons such as
    ``airflow_run_failed``.
    """

    def terminal_runs(self, *, updated_after: datetime) -> Iterable[Any]:
        """Finished runs updated after ``updated_after``."""
        ...

    def terminal_runs_by_id(self, run_ids: list[str]) -> Iterable[Any]:
        """Finished runs among these physical IDs."""
        ...

    def runs_with_logical_id(self, logical_run_id: str) -> Iterable[Any]:
        """Every run tagged with this logical WAP run ID, in any state."""
        ...

    def check_records(self, run_id: str) -> list[dict[str, Any]] | None:
        """Check outcomes: ``passed``, ``severity``, ``blocking``, ``event_id``, ``candidate``.

        Return None when they cannot be read.
        """
        ...

    def mark_promoted(self, run_id: str) -> None:
        """Record on the run that its staging ref was published."""
        ...

    def evidence_source(self, *, project_id: str) -> Any:
        """The run evidence source that reconciles this run's history."""
        ...


def _asset_key_text(key: Any) -> str:
    to_user_string = getattr(key, "to_user_string", None)
    return str(to_user_string()) if callable(to_user_string) else str(key)


WAP_BRANCH_PREFIX = "pipeline-"
OWNED_WAP_BRANCH_PREFIX = "pipeline-run-"
# Sensor ticks a published run retries reconciling its evidence before it
# settles with evidence "unknown" (see _finish_branch_promotion).
RECONCILIATION_ATTEMPTS = 5
# A refused publication is tried again on the next passes: usually another
# writer moved the target in between, and the run fits on top of it.
PUBLICATION_ATTEMPTS = 3
# Reasons that hold a succeeded run only until something answers again.
_RETRIED_REASONS = frozenset(
    {
        "catalog_hash_unavailable",
        "governance_settings_unavailable",
        "quality_evidence_unavailable",
    }
)
# A prepared launch is submitted within seconds. One still unsubmitted after
# this long, with no run in the orchestrator, was left by a launcher that died.
LAUNCH_ABANDONED_AFTER = timedelta(minutes=10)
_UNSUBMITTED_STATES = frozenset({"branch_created", "launch_submitting"})
WAP_TAG_KEY = WAP_BRANCH_TAG
DEFAULT_RETENTION_HOURS = 24
# Who launched a run, recorded by the orchestrators' launchers.
PHLO_LAUNCHED_BY_TAG = "phlo/launched_by"

WAP_PROFILE_ID = "wap"
WAP_PROFILE_VERSION = "1"


@dataclass(frozen=True)
class EvidenceContext:
    """What one promotion tick knows about the providers a run used.

    ``asset_tags`` maps each asset key the orchestrator defines to its tags,
    where assets declare the evidence providers that report for them; None
    means the definitions could not be read, which holds the run to every
    installed contribution (fail closed). ``catalog_provider`` is the
    evidence provider of the catalogue that publishes WAP runs, if it has one.
    """

    asset_tags: Mapping[str, Mapping[str, str]] | None = None
    catalog_provider: str | None = None


_EVIDENCE_CONTEXT: ContextVar[EvidenceContext | None] = ContextVar(
    "phlo_wap_evidence_context", default=None
)


def _evidence_context() -> EvidenceContext:
    """The current tick's evidence context; outside a tick, nothing is known."""
    return _EVIDENCE_CONTEXT.get() or EvidenceContext()


def _catalog_evidence_provider(catalog: Any) -> str | None:
    """The evidence provider a catalogue names for its publications, if any."""
    provider = getattr(catalog, "evidence_provider", None)
    return provider if isinstance(provider, str) and provider.strip() else None


def _declared_providers(run: Any, asset_tags: Mapping[str, Mapping[str, str]] | None):
    """Providers the run's assets declare; None when the definitions were unreadable."""
    if asset_tags is None:
        return None
    selection = getattr(run, "asset_selection", None)
    # A run without an explicit selection may materialize any asset.
    keys = [_asset_key_text(key) for key in selection] if selection else list(asset_tags)
    return union_declared_providers(asset_tags.get(key) for key in keys)


def wap_run_contributions(
    orchestrator: str,
    *,
    catalog_provider: str | None,
    used_providers: Iterable[str] | None,
    contributions: Iterable[Any],
) -> tuple[str, ...]:
    """The WAP contributions one run's evidence must satisfy.

    The orchestrator that observed the run and the catalogue that published
    it always apply; the other providers apply when the run used them (its
    assets declared them or its evidence shows them). Nothing here names a
    provider: each contributes under its own name.
    """
    return run_contribution_ids(
        WAP_PROFILE_ID,
        WAP_PROFILE_VERSION,
        contributions,
        required_providers=(orchestrator, *((catalog_provider,) if catalog_provider else ())),
        used_providers=used_providers,
    )


def _branch_hash(catalog: VersionedCatalog, branch: str) -> str | None:
    get_branch_hash = getattr(catalog, "get_branch_hash", None)
    if not callable(get_branch_hash):
        return None
    try:
        value = get_branch_hash(branch)
    except Exception:
        logger.warning("wap_report_branch_hash_failed", branch_name=branch, exc_info=True)
        return None
    return str(value) if value else None


def _publication_settled(
    prior_report: dict[str, Any] | None, target_hash: str | None, source_hash: str | None
) -> bool:
    """Return whether the catalogue proves what an unacknowledged publication did.

    Branch publication is a conditional assignment of the target to the
    pinned source hash, made only while the target is at the pinned
    ``target_hash_before``. So the target being at the pinned source hash
    proves it published, and the target still at its pinned hash, with the
    source branch unchanged, proves it did not. Any other target means
    someone else moved it, which the catalogue alone cannot settle.
    """
    if not prior_report or not target_hash:
        return False
    pinned_source = prior_report.get("source_hash")
    pinned_target = prior_report.get("target_hash_before")
    if not pinned_source or not pinned_target:
        return False
    if target_hash == pinned_source:
        return True
    return target_hash == pinned_target and source_hash == pinned_source


def _publish_pinned(
    catalog: VersionedCatalog,
    branch_name: str,
    target_ref: str,
    *,
    message: str | None,
    source_hash: str,
    target_hash: str,
    commit_meta: CommitMetadata | None = None,
) -> bool:
    """Assign the target to the pinned source hash, conditional on its pinned hash.

    A refused assignment whose target now publishes the pinned source hash
    means an earlier attempt, whose answer was lost, already published it.
    """
    merged = catalog.merge_branch(
        source=branch_name,
        target=target_ref,
        message=message,
        expected_target_hash=target_hash,
        expected_source_hash=source_hash,
        commit_meta=commit_meta,
    )
    if not merged and _published_hash(catalog, target_ref) == source_hash:
        return True
    return bool(merged)


def _published_source(catalog: Any, ref: str, commit_hash: str | None) -> str | None:
    """Map a target hash to the source hash it publishes.

    A catalogue that records who published on a merge commit leaves the target
    at that commit, whose content is exactly the pinned source's; any other
    hash publishes itself.
    """
    resolve = getattr(catalog, "published_source_hash", None)
    if not commit_hash or not callable(resolve):
        return commit_hash
    try:
        published = resolve(ref, commit_hash)
    except Exception:
        logger.warning("wap_published_source_lookup_failed", ref=ref, exc_info=True)
        return commit_hash
    return published if isinstance(published, str) and published else commit_hash


def _published_hash(catalog: Any, ref: str) -> str | None:
    """Return the source hash the ref currently publishes."""
    return _published_source(catalog, ref, _branch_hash(catalog, ref))


_AUTHOR_TAGS = ("phlo/actor", "phlo/initiating_principal", PHLO_LAUNCHED_BY_TAG)
_SELECTION_PROPERTY_LIMIT = 1000


def _publication_commit_meta(run: Any, logical_run_id: str) -> CommitMetadata:
    """Say who triggered a run and what it ran, for the commit that publishes it.

    Authors are the signed-in person who launched it, the person who started
    its trigger, the host user of ``phlo run``, then the schedule or
    sensor that launched it and the platform principal that ran it.
    """
    tags = getattr(run, "tags", None) or {}
    authors: list[str] = []

    def add(author: object) -> None:
        if isinstance(author, str) and author.strip() and author.strip() not in authors:
            authors.append(author.strip())

    for tag in _AUTHOR_TAGS:
        add(tags.get(tag))
    # Orchestrator-started runs carry the orchestrator's tags; WAP launches a
    # schedule or sensor prepared itself carry phlo's.
    for kind in ("schedule", "sensor"):
        name = tags.get(f"dagster/{kind}_name") or tags.get(f"phlo/{kind}_name")
        if name:
            add(f"{kind}:{name}")
    add(tags.get("phlo/executing_principal"))
    properties: dict[str, str] = {
        "phlo.run_id": logical_run_id,
        "phlo.dagster_run_id": str(getattr(run, "run_id", "") or ""),
        "phlo.version": _phlo_version(),
    }
    if job_name := getattr(run, "job_name", None):
        properties["phlo.job"] = str(job_name)
    selection = getattr(run, "asset_selection", None)
    if selection:
        keys = ",".join(sorted(_asset_key_text(key) for key in selection))
        if len(keys) > _SELECTION_PROPERTY_LIMIT:
            keys = keys[: _SELECTION_PROPERTY_LIMIT - 3] + "..."
        properties["phlo.asset_selection"] = keys
    for tag, name in (
        ("phlo/code_version", "phlo.code_version"),
        ("phlo/project_id", "phlo.project_id"),
        ("dagster/partition", "phlo.partition"),
        ("phlo/trigger", "phlo.trigger"),
    ):
        if tags.get(tag):
            properties[name] = str(tags[tag])
    approval = (_evidence().read_report(logical_run_id) or {}).get("approval")
    if (
        isinstance(approval, dict)
        and approval.get("state") == "approved"
        and approval.get("decided_by")
    ):
        properties["phlo.approved_by"] = str(approval["decided_by"])
    return CommitMetadata(authors=tuple(authors) or ("unattributed",), properties=properties)


def _phlo_version() -> str:
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("phlo")
    except PackageNotFoundError:
        return "unknown"


def _load_versioned_catalog() -> VersionedCatalog:
    """Resolve the active versioned catalogue capability for WAP flows.

    Raises RuntimeError when no catalogue capability is available or it does
    not support refs and promotion.

    """
    resolution = resolve_capability("catalog")
    if resolution is None:
        raise RuntimeError("WAP sensors require a catalogue capability with ref/promotion support.")

    if not (resolution.support.supports_refs and resolution.support.supports_promote):
        raise RuntimeError(
            "WAP sensors require a catalogue capability that supports refs and promotion."
        )

    provider = resolution.provider
    if not isinstance(provider, VersionedCatalog):
        raise RuntimeError("WAP sensors require a VersionedCatalog-compatible provider.")
    return provider


def _load_snapshot_promotion_catalog() -> SnapshotPromotionCatalog:
    """Resolve the active snapshot-promotion catalogue capability for WAP flows.

    Raises RuntimeError when no catalogue capability is available or it does
    not support snapshot-based release promotion.
    """
    resolution = resolve_capability("catalog")
    if resolution is None:
        raise RuntimeError("WAP sensors require a catalogue capability with promotion support.")
    if not (resolution.support.supports_promote and resolution.support.supports_snapshots):
        raise RuntimeError(
            "WAP snapshot sensors require a catalogue capability that supports snapshot promotion."
        )
    provider = resolution.provider
    if not isinstance(provider, SnapshotPromotionCatalog):
        raise RuntimeError(
            "WAP snapshot sensors require a SnapshotPromotionCatalog-compatible provider."
        )
    return provider


def _wap_disabled_skip(strategy: str | None = None) -> str | None:
    """Skip a tick while project policy disables WAP or selects another strategy.

    Code locations load definitions once, so the sensors stay registered and
    honour the current ``phlo.yaml`` on every tick instead of at load time.
    """
    from phlo.infrastructure import config as infrastructure_config

    infrastructure_config.clear_config_cache()
    config = infrastructure_config.load_wap_config()
    if not config.enabled:
        return "WAP is disabled in phlo.yaml"
    if strategy is not None and config.strategy != strategy:
        return f"WAP strategy is {config.strategy!r}, not {strategy!r}"
    return None


def _load_wap_catalog():
    """Resolve the catalogue provider matching the configured WAP strategy."""
    from phlo.infrastructure.config import load_wap_config

    if load_wap_config().strategy == WAP_STRATEGY_SNAPSHOT:
        return _load_snapshot_promotion_catalog()
    return _load_versioned_catalog()


def _release_revision(catalog: Any) -> int:
    """Read the promotion catalogue's release-pointer revision."""
    try:
        return int(catalog.release_revision())
    except Exception:
        logger.warning("wap_release_revision_read_failed", exc_info=True)
        return -1


def _cleanup_owned_candidates(catalog: SnapshotPromotionCatalog, namespace: str) -> bool:
    """Abort one owned candidate namespace after its release (or rejection).

    Aborting drops the run-scoped candidate refs so the staged snapshots can
    no longer be promoted; on success the release pointer is what consumers
    resolve. Providers must make abort idempotent for the retry path.
    """
    if not _is_owned_wap_branch(namespace):
        logger.warning("wap_candidate_cleanup_rejected_unowned_ref", namespace=namespace)
        return False
    try:
        return bool(catalog.abort_candidates(namespace=namespace))
    except Exception:
        logger.warning("wap_candidate_cleanup_failed", namespace=namespace, exc_info=True)
        return False


def _load_ref_query_catalog_manager() -> RefQueryCatalogManager | None:
    """Resolve the optional query-catalog cleanup capability for WAP refs.

    The configured query-engine provider may also own a file-backed catalogue for
    each WAP ref. Providers that do not implement this optional capability keep
    the established Nessie-only branch cleanup behaviour.
    """
    resolution = resolve_capability("query_engine")
    if resolution is None or not isinstance(resolution.provider, RefQueryCatalogManager):
        return None
    return resolution.provider


def _is_owned_wap_branch(branch_name: str) -> bool:
    """Return whether a ref was created by phlo's WAP branch lifecycle."""
    return branch_name.startswith(OWNED_WAP_BRANCH_PREFIX)


def _cleanup_owned_wap_branch(
    catalog: VersionedCatalog,
    branch_name: str,
    query_catalog_manager: RefQueryCatalogManager | None,
    *,
    expected_hash: str | None = None,
) -> bool:
    """Clean up one owned WAP ref and its optional query catalogue.

    The query catalogue is removed first so a manager failure leaves the Nessie
    branch available for a truthful retry. If branch deletion then fails, the
    operation is still incomplete; providers must make their catalogue removal
    idempotent for the retry path.
    """
    if not _is_owned_wap_branch(branch_name):
        logger.warning("wap_branch_cleanup_rejected_unowned_ref", branch_name=branch_name)
        return False
    if expected_hash is not None and _branch_hash(catalog, branch_name) != expected_hash:
        return False

    if query_catalog_manager is not None:
        try:
            query_catalog_manager.drop_ref_query_catalog(branch_name)
        except Exception:
            logger.warning(
                "wap_query_catalog_cleanup_failed",
                branch_name=branch_name,
                exc_info=True,
            )
            return False

    try:
        return (
            catalog.delete_branch(branch_name, expected_hash=expected_hash)
            if expected_hash is not None
            else catalog.delete_branch(branch_name)
        )
    except Exception:
        logger.warning("wap_branch_cleanup_failed", branch_name=branch_name, exc_info=True)
        return False


def _rebind_published_views(
    query_catalog_manager: Any,
    logical_run_id: str,
    branch_name: str,
    target_ref: str,
    prior_report: Mapping[str, Any] | None,
    receipt: Mapping[str, Any],
) -> bool:
    """Point the views a merged run published at the target's catalogue.

    A view built in the run names the run's query catalogue, which is dropped
    with the run's branch, so the published view would stop working. Runs
    once per publication, before cleanup; on failure the run stays pending
    and the next pass retries it. Engines that do not name catalogues in view
    definitions do not offer this, and nothing is needed.
    """
    if prior_report is not None and prior_report.get("views_rebound") is not None:
        return True
    if not isinstance(query_catalog_manager, PublishedViewRebinder):
        return True
    try:
        rebound = query_catalog_manager.rebind_published_views(branch_name, target_ref)
    except Exception:
        logger.warning("wap_published_view_rebind_failed", run_id=logical_run_id, exc_info=True)
        return False
    if rebound:
        logger.info("wap_published_views_rebound", run_id=logical_run_id, views=rebound)
    return write_wap_report(
        logical_run_id,
        status="promotion_pending",
        merge_state="merged",
        views_rebound=rebound,
        **receipt,
    )


def _release_run_query_catalog(
    query_catalog_manager: RefQueryCatalogManager | None, branch_name: str
) -> None:
    """Drop an ended run's query catalogue; its branch stays for audit.

    Best effort: a catalogue that cannot be dropped now is dropped with the
    branch by the cleanup sensor.
    """
    if query_catalog_manager is None or not _is_owned_wap_branch(branch_name):
        return
    try:
        query_catalog_manager.drop_ref_query_catalog(branch_name)
    except Exception:
        logger.warning("wap_query_catalog_release_failed", branch_name=branch_name, exc_info=True)


def _wap_branch_name(run_id: str) -> str:
    """Derive the WAP branch name for a Dagster run ID."""
    return f"{WAP_BRANCH_PREFIX}run-{run_id}"


def _project_identity_for_run(run: Any) -> ProjectIdentity:
    """Resolve run tags against the configured single-project identity."""
    return resolve_project_identity(
        getattr(run, "tags", {}) or {},
        configured_project_id(),
    )


def _project_id_for_run(run: Any) -> str | None:
    return _project_identity_for_run(run).project_id


def _attempt_for_run(run: Any) -> int | None:
    """Return a positive attempt or None so missing correlation is observable."""
    attempt, _error = attempt_from_tags(getattr(run, "tags", {}) or {})
    return attempt


def _evidence() -> WapEvidence:
    return WapEvidence(Path(get_process_settings().get("PHLO_PROJECT_PATH", ".")))


def _severity_label(value: Any) -> str:
    """Normalize a Dagster severity (enum or plain string) to lowercase text.

    ``str(AssetCheckSeverity.WARN)`` yields ``"AssetCheckSeverity.WARN"``, not
    ``"WARN"``, so enum values must be unwrapped via ``.value`` before any
    comparison against the plain ``"warn"``/``"error"`` labels.
    """
    raw = getattr(value, "value", value)
    return str(raw or "error").lower()


def _check_is_blocking(value: Any) -> bool:
    """Whether a failed check blocks WAP promotion (single severity rule).

    Only explicit warnings are non-blocking; anything else fails closed
    through the neutral severity contract (error/critical block).
    """
    from phlo.capabilities.specs import CheckSeverity, is_blocking_severity

    label = _severity_label(value)
    mapping = {
        "warn": CheckSeverity.WARNING,
        "warning": CheckSeverity.WARNING,
        "error": CheckSeverity.ERROR,
        "critical": CheckSeverity.CRITICAL,
        "severe": CheckSeverity.ERROR,
    }
    severity = mapping.get(label, CheckSeverity.ERROR)
    return is_blocking_severity(severity)


def _quality_check_records(instance: Any, run_id: str) -> list[dict[str, Any]] | None:
    """Durable check outcomes with severity and blocking classification, from the run store.

    ``None`` means the outcomes could not be read, which blocks promotion.
    """
    try:
        return instance.check_records(run_id)
    except Exception:
        logger.warning("wap_check_records_unreadable", run_id=run_id, exc_info=True)
        return None


def _persist_aggregate_quality_decision(
    *,
    project_id: str,
    run_id: str,
    attempt: int,
    checks: list[dict[str, Any]],
    dagster_run_id: str | None = None,
) -> str | None:
    """Persist and return the durable aggregate quality-result identity.

    An empty check list persists as a vacuous pass: assets without declared
    checks (Sling replications, for example) must still produce durable
    promotion evidence, matching ``_all_checks_passed`` semantics where zero
    executed checks counts as passed. A None return is reserved for unusable
    input - any recorded check missing its durable event id.

    Failed WARN-severity checks are non-blocking: the aggregate still passes,
    but as ``passed_with_warnings`` with severity ``warn`` so downstream
    evidence consumers can surface the warnings without reading a rejection.
    """
    if any(not check.get("event_id") for check in checks):
        return None
    error_failures = [
        c for c in checks if not c["passed"] and _check_is_blocking(c.get("severity"))
    ]
    warn_failures = [
        c for c in checks if not c["passed"] and not _check_is_blocking(c.get("severity"))
    ]
    passed = not error_failures
    severity = "error" if error_failures else ("warn" if warn_failures else None)
    decision = (
        "rejected" if error_failures else ("passed_with_warnings" if warn_failures else "passed")
    )
    event_id = (
        "wap-quality-"
        + hashlib.sha256(
            json.dumps(
                {"run_id": run_id, "attempt": attempt, "checks": checks},
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()[:32]
    )
    event = QualityResultEvent(
        event_type="quality.result",
        event_id=event_id,
        producer="phlo-dagster-nessie",
        asset_key="__pipeline__",
        check_name="wap.aggregate",
        passed=passed,
        severity=severity,
        check_type="aggregate",
        metadata={
            "decision": decision,
            "failed_check_ids": [c["event_id"] for c in error_failures if c["event_id"]],
            "warned_check_ids": [c["event_id"] for c in warn_failures if c["event_id"]],
            "checks": checks,
            "dagster_run_id": dagster_run_id,
        },
        correlation=HookCorrelation(
            project_id=project_id,
            run_id=run_id,
            attempt=attempt,
        ),
    )
    try:
        get_hook_bus().emit(event)
        with default_run_evidence_store() as store:
            results = store.list_quality_results(project_id, run_id, attempt=attempt)
    except Exception:
        logger.warning(
            "wap_aggregate_quality_evidence_persist_failed", run_id=run_id, exc_info=True
        )
        return None
    for result in results:
        metadata = result.get("metadata") or {}
        if (
            result.get("check_id") == "wap.aggregate"
            and bool(result.get("passed")) == passed
            and metadata.get("checks") == checks
        ):
            return str(result["quality_result_id"])
    return None


def _quality_evidence(
    run_id: str,
    instance: Any | None = None,
    *,
    project_id: str | None = None,
    attempt: int | None = None,
    evidence_run_id: str | None = None,
) -> tuple[str | None, dict[str, Any]]:
    """Read report evidence and bind promotion to a durable aggregate decision."""
    evidence = _evidence()
    path = evidence.report_path(run_id)
    snapshot = evidence.read_report_snapshot(run_id)
    raw, report = snapshot if snapshot is not None else (None, None)
    if report is not None and report.get("run_id") != run_id:
        return None, {"quality_evidence": {"status": "unavailable"}}
    quality_id = None
    checks = _quality_check_records(instance, run_id) if instance is not None else None
    failed_check_ids = [
        c["event_id"]
        for c in checks or []
        if not c["passed"] and c["event_id"] and str(c.get("severity", "error")).lower() != "warn"
    ]
    warned_check_ids = [
        c["event_id"]
        for c in checks or []
        if not c["passed"] and c["event_id"] and str(c.get("severity", "error")).lower() == "warn"
    ]
    if checks is not None and project_id and attempt is not None:
        aggregate_id = _persist_aggregate_quality_decision(
            project_id=project_id,
            run_id=evidence_run_id or run_id,
            attempt=attempt,
            checks=checks,
            # ``run_id`` here is the physical Dagster id (used above for
            # instance queries); evidence_run_id carries the logical id.
            dagster_run_id=run_id,
        )
        if aggregate_id is not None:
            quality_id = aggregate_id
    checksum = hashlib.sha256(raw).hexdigest() if raw is not None else None
    snapshot_path = evidence.snapshot_path(run_id, checksum) if checksum is not None else None
    evidence_path = snapshot_path if snapshot_path is not None and snapshot_path.exists() else path
    decision = (
        "rejected"
        if failed_check_ids
        else "passed_with_warnings"
        if warned_check_ids
        else "passed"
        if checks is not None
        else "unavailable"
    )
    return quality_id, {
        "quality_evidence": {
            "uri": str(evidence_path) if raw is not None else None,
            "checksum": checksum,
            "status": "observed" if quality_id else "unavailable",
            "identifier_source": (
                "durable_aggregate_quality_result"
                if quality_id and checks is not None and project_id and attempt is not None
                else None
            ),
            "decision_scope": "aggregate" if checks is not None else "unavailable",
            "decision": decision,
            "failed_check_ids": failed_check_ids,
            "warned_check_ids": warned_check_ids,
        }
    }


def _record_uncorrelated_gap(run_id: str, *, branch: str, missing: list[str], reason: str) -> None:
    """Persist cleanup evidence without letting it masquerade as pipeline evidence."""
    # What became of the run is not for cleanup to say: a held run stays held.
    known = (_evidence().read_report(run_id) or {}).get("status")
    outcome: dict[str, Any] = {} if known else {"status": "incomplete"}
    write_wap_report(
        run_id,
        **outcome,
        branch=branch,
        observation_scope="uncorrelated_maintenance",
        evidence_completeness="incomplete",
        missing_evidence=missing,
        maintenance_observation={"operation": "cleanup", "reason": reason},
    )
    logger.warning(
        "wap_uncorrelated_maintenance_evidence_gap",
        run_id=run_id,
        branch_name=branch,
        missing_evidence=missing,
    )


def _normalized_run_status(run: Any) -> str | None:
    raw_status = getattr(run, "status", None)
    value = getattr(raw_status, "value", raw_status)
    normalized = str(value).rsplit(".", 1)[-1].lower() if value is not None else ""
    return {
        "success": "success",
        "failure": "failed",
        "failed": "failed",
        "canceled": "cancelled",
        "cancelled": "cancelled",
        "skipped": "skipped",
    }.get(normalized)


def _logical_run_id(run: Any) -> str:
    """Return the report identity, falling back to the physical Dagster ID."""
    dagster_run_id = getattr(run, "run_id", None)
    if not dagster_run_id:
        return ""
    tags = getattr(run, "tags", {}) or {}
    logical_run_id = tags.get("phlo/run_id") if isinstance(tags, dict) else None
    return str(logical_run_id or dagster_run_id)


def _migrate_launch_hashes(run: Any) -> VerifiedWapEvidence | None:
    """Backfill legacy lifecycle hashes only after immutable evidence verifies."""
    logical_run_id = _logical_run_id(run)
    dagster_run_id = str(getattr(run, "run_id", "") or "")
    tags = getattr(run, "tags", {}) or {}
    project = _project_identity_for_run(run)
    if not project.project_id:
        return None
    evidence = _evidence()
    verified = evidence.verify(logical_run_id, dagster_run_id, tags, project_id=project.project_id)
    if verified is None:
        return None
    if verified.needs_hash_migration:
        if not write_wap_report(
            logical_run_id,
            launch_source_hash=verified.binding["source_hash"],
            launch_target_hash_before=verified.binding["target_hash_before"],
        ):
            return None
        return evidence.verify(logical_run_id, dagster_run_id, tags, project_id=project.project_id)
    return verified


def _check_wap_run_context(run: Any, branch: str, catalog: Any) -> bool:
    """Guard promotion and retention, including legacy runs and foreign locations."""
    verified = _migrate_launch_hashes(run)
    if verified is None or verified.binding["branch"] != branch:
        return False
    try:
        validate_wap_context(run, verified.binding, catalog)
    except ValueError as exc:
        write_wap_report(
            _logical_run_id(run),
            status="promotion_blocked",
            failure_reason="wap_launch_context_invalid",
            context_error=str(exc),
        )
        return False
    return True


def _publication_target(run: Any) -> str:
    """Read only verified immutable launch facts, never a tag or current default."""
    verified = _evidence().verify(_logical_run_id(run), run.run_id, run.tags or {})
    if verified is None or not verified.binding.get("context"):
        raise ValueError("WAP publication context is missing")
    return verified.binding["context"]["target_ref"]


def _reconcile_promoted_wap_run(run: Any, instance: Any, *, report: bool = False) -> bool:
    """Persist the orchestrator's authoritative history under the WAP logical identity.

    The run is reconciled against the WAP profile of the providers it used.
    With ``report`` the outcome (complete, or what is missing) goes into its
    WAP report; that is the final reconciliation, after the publication itself
    became evidence. Returns False only when reconciliation could not run.
    """
    dagster_run_id = getattr(run, "run_id", None)
    project_id = _project_id_for_run(run)
    logical_run_id = _logical_run_id(run)
    if not dagster_run_id or not project_id:
        return False
    context = _evidence_context()
    try:
        source = instance.evidence_source(project_id=project_id)
        orchestrator = str(getattr(source, "name", "") or "")
        if not orchestrator:
            raise ValueError("the evidence source does not name its orchestrator")
        with default_run_evidence_store() as store:
            declared = _declared_providers(run, context.asset_tags)
            used = None
            if declared is not None:
                observed = {
                    str(stage["provider"])
                    for stage in store.list_stages(project_id, logical_run_id)
                    if stage.get("provider")
                    and stage["provider"] not in {UNDECLARED_EVIDENCE_PROVIDER, orchestrator}
                }
                used = declared | observed
            contributions = discover_evidence_contributions()
            composed = compose_evidence_profile(
                WAP_PROFILE_ID,
                WAP_PROFILE_VERSION,
                wap_run_contributions(
                    orchestrator,
                    catalog_provider=context.catalog_provider,
                    used_providers=used,
                    contributions=contributions,
                ),
                contributions,
            )
            if composed.available:
                profile = composed.profile
            else:
                logger.warning(
                    "wap_promoted_run_evidence_profile_unavailable",
                    dagster_run_id=dagster_run_id,
                    missing=composed.missing_contribution_ids,
                )
                # Without a full profile the observed provider still has to
                # match; the report below says the profile was unavailable.
                profile = RequiredEvidenceProfile(
                    profile_id=WAP_PROFILE_ID, version=WAP_PROFILE_VERSION, provider=orchestrator
                )
            decision = RunReconciler(store, source).reconcile(project_id, dagster_run_id, profile)
    except Exception:
        logger.warning(
            "wap_promoted_run_reconciliation_failed",
            dagster_run_id=dagster_run_id,
            logical_run_id=logical_run_id,
            exc_info=True,
        )
        return False
    if not report:
        return True
    reconciled = getattr(decision.evidence_completeness, "value", decision.evidence_completeness)
    completeness = str(reconciled) if composed.available else "incomplete"
    missing = [
        *(f"contribution:{item}" for item in composed.missing_contribution_ids),
        *(str(item) for item in decision.missing_evidence),
    ]
    if completeness != "complete":
        logger.warning(
            "wap_promoted_run_evidence_incomplete",
            logical_run_id=logical_run_id,
            evidence_completeness=completeness,
            missing_evidence=missing,
        )
    write_wap_report(
        logical_run_id,
        evidence_completeness=completeness,
        missing_evidence=missing,
        evidence_profile={
            "contributions": list(composed.required_contribution_ids),
            "digest": composed.digest,
            "available": composed.available,
        },
    )
    return True


def _emit_wap_observation(
    *,
    run: Any,
    status: str,
    run_status: str | None = None,
    operation: str,
    catalog_ref: str,
    source_hash: str | None = None,
    target_hash: str | None = None,
    merge_outcome: str | None = None,
    quality_decision_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    project_id = _project_id_for_run(run)
    project_identity = _project_identity_for_run(run)
    attempt = _attempt_for_run(run)
    run_id = _logical_run_id(run)
    if not run_id:
        return
    if not project_id or attempt is None:
        _record_uncorrelated_gap(
            run_id,
            branch=catalog_ref,
            missing=[
                field
                for field, value in (
                    (project_identity.error or "project_id", project_id),
                    ("attempt", attempt),
                )
                if not value
            ],
            reason="missing_run_correlation",
        )
        return
    emit_observation(
        project_id=project_id,
        run_id=run_id,
        attempt=attempt,
        observation_type="publish",
        status=status,
        run_status=run_status,
        producer="phlo-dagster-nessie",
        # The publication is the catalogue's publish stage.
        evidence_provider=_evidence_context().catalog_provider,
        catalog_change={
            "operation": operation,
            "catalog_ref": catalog_ref,
            # Physical attempt identity + the run's audit ref let downstream
            # translators bind WAP lifecycle events to the Dagster run row and
            # the canonical branch://<system> entity (catalog_ref is the mutated
            # ref - "main" for promotions, the branch itself for cleanup).
            "dagster_run_id": str(getattr(run, "run_id", "") or "") or None,
            "wap_branch": (getattr(run, "tags", None) or {}).get(WAP_BRANCH_TAG),
            "catalog_system": (getattr(run, "tags", None) or {}).get(WAP_CATALOG_SYSTEM_TAG),
            "resource_identity": {
                "resource_type": "catalog_ref",
                "resource_id": catalog_ref,
                "tenant": project_id,
                "attributes": {
                    key: value
                    for key, value in {
                        "operation": operation,
                        "source_hash": source_hash,
                        "target_hash": target_hash,
                        "merge_outcome": merge_outcome,
                    }.items()
                    if isinstance(value, str) and value
                },
            },
            "source_hash": source_hash,
            "target_hash": target_hash,
            "merge_outcome": merge_outcome,
            "quality_decision_id": quality_decision_id,
            "metadata": metadata or {},
        },
        identity_parts=(operation, catalog_ref, source_hash, target_hash, merge_outcome),
    )


# ---------------------------------------------------------------------------
# Sensor 1: Auto-promotion (audit → publish)
# ---------------------------------------------------------------------------


def _release_resolved_for_run(
    catalog: SnapshotPromotionCatalog, namespace: str, release_id: str
) -> bool:
    """Return whether every candidate in ``namespace`` resolved to our release."""
    try:
        candidates = catalog.list_candidates(namespace=namespace)
    except Exception:
        logger.warning(
            "wap_snapshot_candidates_list_failed",
            namespace=namespace,
            release_id=release_id,
            exc_info=True,
        )
        return False
    if not candidates:
        return False
    for candidate in candidates:
        try:
            record = catalog.resolve_release(table_name=candidate.table_name)
        except Exception:
            logger.warning(
                "wap_snapshot_release_resolve_failed",
                table_name=candidate.table_name,
                release_id=release_id,
                exc_info=True,
            )
            return False
        if record is None or record.release_id != release_id:
            return False
    return True


def _revision_hash(revision: int) -> str | None:
    """Return a release revision as reports hold it, or None when the catalogue gave no answer."""
    return str(revision) if revision >= 0 else None


def _launch_revision(report: dict[str, Any]) -> int:
    """Return the release revision a run was launched on, or -1 when its report has none."""
    try:
        return int(report["launch_target_hash_before"])
    except (KeyError, TypeError, ValueError):
        return -1


def _candidate_rows(
    catalog: SnapshotPromotionCatalog, run: Any, branch_name: str
) -> list[dict[str, str]] | None:
    """Return a run's candidates as reports hold them, or None when they can't be listed."""
    try:
        candidates = catalog.list_candidates(namespace=branch_name)
    except Exception:
        logger.warning(
            "wap_candidate_listing_failed",
            run_id=run.run_id,
            branch_name=branch_name,
            exc_info=True,
        )
        return None
    return [
        {"table": candidate.table_name, "snapshot_id": str(candidate.snapshot_id)}
        for candidate in candidates
    ]


def _advance_snapshot_promotion(
    *,
    catalog: SnapshotPromotionCatalog,
    run: Any,
    branch_name: str,
    logical_run_id: str,
    prior_report: dict[str, Any] | None,
    quality_decision_id: str | None,
    quality_metadata: dict[str, Any],
    approved_candidate: str | None = None,
) -> dict[str, Any] | None:
    """Advance one snapshot-strategy run through promote → candidate abort.

    Mirrors the branch outbox: persist intent before crossing the catalogue
    boundary, promote with a compare-and-swap guard on the release pointer,
    and checkpoint candidate cleanup separately. Returns the promotion state
    for the shared finalize tail, or None when the run was terminalized here
    (the caller must skip to its next run).
    """
    already_merged = prior_report is not None and prior_report.get("merge_state") == "merged"
    merge_started = prior_report is not None and prior_report.get("merge_state") == "merge_started"
    current_revision = _release_revision(catalog)
    if current_revision < 0 and not already_merged:
        # No answer says nothing about who published; a later pass asks again.
        write_wap_report(
            logical_run_id,
            status="promotion_pending",
            branch=branch_name,
            failure_reason="catalog_hash_unavailable",
        )
        return None
    target_hash_before = _revision_hash(current_revision)
    candidate_rows = _candidate_rows(catalog, run, branch_name)
    if candidate_rows is None:
        return None
    # The audited evidence is the exact set of candidate snapshot IDs the
    # release pointer is advanced to; join deterministically for the record.
    source_hash = ",".join(sorted(row["snapshot_id"] for row in candidate_rows)) or None
    if (
        approved_candidate is not None
        and source_hash != approved_candidate
        and not (prior_report or {}).get("merge_state")
    ):
        logger.warning(
            "wap_promotion_approved_candidate_changed",
            run_id=run.run_id,
            branch_name=branch_name,
        )
        return None

    resumed = already_merged or (
        merge_started
        and prior_report is not None
        and prior_report.get("target_hash_before") != target_hash_before
        and _release_resolved_for_run(catalog, branch_name, logical_run_id)
    )
    if (
        merge_started
        and not resumed
        and prior_report is not None
        and prior_report.get("target_hash_before") != target_hash_before
    ):
        # The release pointer moved after our durable intent and our release
        # did not resolve: someone else published. Refuse to guess.
        write_wap_report(
            logical_run_id,
            status="promotion_failed",
            branch=branch_name,
            source_hash=source_hash,
            target_branch="main",
            target_hash_before=prior_report.get("target_hash_before"),
            failure_reason="release_pointer_conflict",
        )
        _emit_wap_observation(
            run=run,
            status="failed",
            run_status="success",
            operation="promotion",
            catalog_ref="main",
            source_hash=source_hash,
            target_hash=prior_report.get("target_hash_before"),
            merge_outcome="failed",
            quality_decision_id=quality_decision_id,
            metadata={
                **quality_metadata,
                "changed_content_keys": {"status": "unavailable"},
            },
        )
        logger.error(
            "wap_promotion_release_conflict",
            run_id=run.run_id,
            branch_name=branch_name,
        )
        return None

    if not resumed:
        expected_revision = _launch_revision(prior_report or {})
        if expected_revision < 0 or expected_revision != current_revision:
            write_wap_report(
                logical_run_id,
                status="promotion_failed",
                branch=branch_name,
                failure_reason="release_pointer_conflict",
            )
            return None
        if not write_wap_report(
            logical_run_id,
            expected_version=(prior_report or {}).get("version", 0),
            status="promotion_pending",
            merge_state="merge_started",
            branch=branch_name,
            source_hash=source_hash,
            target_branch="main",
            target_hash_before=target_hash_before,
            candidates=candidate_rows,
        ):
            logger.warning("wap_promotion_outbox_write_failed", run_id=run.run_id)
            return None
        try:
            promoted_records = catalog.promote_candidates(
                namespace=branch_name,
                release_id=logical_run_id,
                expected_revision=expected_revision,
            )
            merged = bool(promoted_records)
        except IndependentReviewRequired as exc:
            write_wap_report(
                logical_run_id,
                status="promotion_blocked",
                merge_state="review_required",
                branch=branch_name,
                failure_reason="independent_gold_review_required",
                review_required=True,
                review_message=str(exc),
            )
            return None
        except Exception:
            logger.warning(
                "wap_promotion_raise_failed",
                run_id=run.run_id,
                branch_name=branch_name,
                exc_info=True,
            )
            write_wap_report(
                logical_run_id, status="promotion_pending", failure_reason="release_outcome_unknown"
            )
            return None
        if not merged:
            write_wap_report(
                logical_run_id,
                status="promotion_failed",
                merge_state="merge_failed",
                branch=branch_name,
                source_hash=source_hash,
                target_branch="main",
                target_hash_before=target_hash_before,
                failure_reason="release_promotion_failed",
            )
            _emit_wap_observation(
                run=run,
                status="failed",
                run_status="success",
                operation="promotion",
                catalog_ref="main",
                source_hash=source_hash,
                target_hash=target_hash_before,
                merge_outcome="failed",
                quality_decision_id=quality_decision_id,
                metadata={
                    **quality_metadata,
                    "changed_content_keys": {"status": "unavailable"},
                },
            )
            logger.error(
                "wap_promotion_merge_failed",
                run_id=run.run_id,
                branch_name=branch_name,
            )
            return None
        target_hash_after = _revision_hash(_release_revision(catalog))
        # This acknowledged transition is what makes a subsequent sensor
        # evaluation replay evidence/cleanup rather than promote again.
        if not write_wap_report(
            logical_run_id,
            status="promotion_pending",
            merge_state="merged",
            branch=branch_name,
            source_hash=source_hash,
            target_branch="main",
            target_hash_before=target_hash_before,
            target_hash_after=target_hash_after,
            release_id=logical_run_id,
            candidates=candidate_rows,
        ):
            logger.warning("wap_promotion_merge_receipt_write_failed", run_id=run.run_id)
            return None
    else:
        source_hash = (prior_report or {}).get("source_hash") or source_hash
        target_hash_before = (prior_report or {}).get("target_hash_before") or target_hash_before
        target_hash_after = (prior_report or {}).get("target_hash_after") or _revision_hash(
            current_revision
        )

    source_deleted = bool(prior_report and prior_report.get("source_deleted"))
    if not source_deleted:
        source_deleted = _cleanup_owned_candidates(catalog, branch_name)
    if not source_deleted:
        write_wap_report(
            logical_run_id,
            status="promotion_pending",
            merge_state="merged",
            branch=branch_name,
            source_hash=source_hash,
            target_branch="main",
            target_hash_before=target_hash_before,
            target_hash_after=target_hash_after,
            source_deleted=False,
        )
        logger.warning("wap_promotion_cleanup_pending", run_id=run.run_id, branch_name=branch_name)
        return None
    # Checkpoint cleanup independently of the terminal report.  A retry
    # after reconciliation or tag failure must not try to abort it again.
    if not write_wap_report(
        logical_run_id,
        status="promotion_pending",
        merge_state="merged",
        branch=branch_name,
        source_hash=source_hash,
        target_branch="main",
        target_hash_before=target_hash_before,
        target_hash_after=target_hash_after,
        source_deleted=True,
    ):
        logger.warning("wap_promotion_cleanup_receipt_write_failed", run_id=run.run_id)
        return None
    return {
        "source_hash": source_hash,
        "target_hash_before": target_hash_before,
        "target_hash_after": target_hash_after,
        "source_deleted": True,
    }


def _finalize_wap_promotion(
    run: Any,
    instance: Any,
    *,
    logical_run_id: str,
    branch_name: str,
    source_hash: str | None,
    target_hash_before: str | None,
    target_hash_after: str | None,
    source_deleted: bool,
    target_catalog_ref: str,
) -> bool:
    """Write the terminal promotion report, mark the run, and emit evidence.

    Shared by both WAP strategies; returns False when a durable write failed
    so the caller retries on a later tick instead of guessing completion.
    """
    if not write_wap_report(
        logical_run_id,
        status="promoted",
        merge_state="merged",
        branch=branch_name,
        source_hash=source_hash,
        target_branch=_publication_target(run),
        target_hash_before=target_hash_before,
        target_hash_after=target_hash_after,
        source_deleted=source_deleted,
    ):
        logger.warning("wap_promotion_terminal_evidence_write_failed", run_id=run.run_id)
        return False
    quality_decision_id, quality_metadata = _quality_evidence(
        run.run_id,
        instance,
        project_id=_project_id_for_run(run),
        attempt=_attempt_for_run(run),
        evidence_run_id=_logical_run_id(run),
    )
    _emit_wap_observation(
        run=run,
        status="success",
        run_status="success",
        operation="promotion",
        catalog_ref=target_catalog_ref,
        source_hash=source_hash,
        target_hash=target_hash_after,
        merge_outcome="promoted",
        quality_decision_id=quality_decision_id,
        metadata={
            **quality_metadata,
            "changed_content_keys": {"status": "unavailable"},
            "commit": {"status": "unavailable"},
            **_approval_evidence(logical_run_id),
        },
    )
    _emit_wap_observation(
        run=run,
        status="success" if source_deleted else "incomplete",
        run_status="success",
        operation="cleanup",
        catalog_ref=branch_name,
        source_hash=source_hash,
        merge_outcome="deleted" if source_deleted else "failed",
        metadata={"target_ref": target_catalog_ref},
    )
    # Reconcile again now the publication itself is evidence, so the
    # catalogue's publish stage and catalog change count. The pre-publication
    # reconciliation already proved the store reachable; if this one cannot
    # run, the report says the outcome is unknown rather than blocking.
    if not _reconcile_promoted_wap_run(run, instance, report=True):
        write_wap_report(logical_run_id, evidence_completeness="unknown")
    _release_exports(logical_run_id)
    _publish_row_counts(branch_name, _publication_target(run))
    instance.mark_promoted(run.run_id)
    return write_wap_report(logical_run_id, delivery_complete=True)


def _publish_row_counts(branch_name: str, target_ref: str) -> None:
    """Compare the next load with the tables as this run published them."""
    from phlo.row_counts import publish_counts

    if not _is_owned_wap_branch(branch_name):
        return
    try:
        publish_counts(branch_name, target_ref, _project_root())
    except OSError:  # the publication itself already happened
        logger.warning("wap_row_counts_publish_failed", branch_name=branch_name, exc_info=True)


def _release_exports(logical_run_id: str) -> None:
    """Make the run's export sets current and deliver them, now its data is published.

    Each export's outcome is recorded in the report (``export_releases``); a
    failed delivery does not hold back the data already published.
    """
    from phlo.exports import release_wap_exports

    try:
        released = release_wap_exports(logical_run_id, _project_root())
    except Exception as exc:  # the publication itself already happened
        logger.warning("wap_export_release_failed", logical_run_id=logical_run_id, exc_info=True)
        released = {"*": f"release failed: {exc}"}
    if released:
        write_wap_report(logical_run_id, export_releases=released)


def promote_wap_runs(
    instance: WapRunStore,
    *,
    cursor: str | None,
    approval_policy: _ApprovalPolicy,
    asset_tags: Mapping[str, Mapping[str, str]] | None = None,
) -> str | None:
    """Publish pipeline branches whose runs succeeded with all checks passing.

    Scans terminal runs tagged with a WAP branch. Failed and cancelled runs
    are terminalized in their durable reports and retain their branches for
    audit until the cleanup sensor's retention policy applies; their query
    catalogues are dropped at once. For successful runs, verifies that no asset checks failed,
    then advances the bound environment ref and cleans up. Failures are logged as
    warnings.

    """
    if _wap_disabled_skip() is not None:
        return cursor
    from phlo.infrastructure.config import load_wap_config

    configured_strategy = load_wap_config().strategy
    catalog = _load_wap_catalog()
    query_catalog_manager = (
        None if configured_strategy == WAP_STRATEGY_SNAPSHOT else _load_ref_query_catalog_manager()
    )
    token = _EVIDENCE_CONTEXT.set(
        EvidenceContext(
            asset_tags=asset_tags,
            catalog_provider=_catalog_evidence_provider(catalog),
        )
    )
    try:
        return _promote_runs(
            instance,
            cursor=cursor,
            approval_policy=approval_policy,
            configured_strategy=configured_strategy,
            catalog=catalog,
            query_catalog_manager=query_catalog_manager,
        )
    finally:
        _EVIDENCE_CONTEXT.reset(token)


def _promote_runs(
    instance: WapRunStore,
    *,
    cursor: str | None,
    approval_policy: _ApprovalPolicy,
    configured_strategy: str,
    catalog: Any,
    query_catalog_manager: Any,
) -> str | None:

    evaluation_time = datetime.now(UTC)
    cursor_ts = None
    if cursor:
        try:
            cursor_ts = datetime.fromisoformat(cursor)
        except ValueError:
            cursor_ts = None

    # Rewind the cursor slightly so runs updated between the query and the
    # cursor commit are not skipped; a cold start (no cursor) looks back an
    # hour instead of scanning all history.
    cutoff = (
        (cursor_ts - timedelta(minutes=5)) if cursor_ts else (evaluation_time - timedelta(hours=1))
    )

    discovered = list(instance.terminal_runs(updated_after=cutoff))
    terminal_runs = {run.run_id: run for run in discovered}
    pending = sorted(set(_evidence().pending_publication_run_ids()) - terminal_runs.keys())
    if pending:
        terminal_runs.update((run.run_id, run) for run in instance.terminal_runs_by_id(pending))

    promoted = 0
    blocked = 0

    evidence = _evidence()

    def publication_started(run: Any) -> bool:
        report = evidence.read_report(_logical_run_id(run)) or {}
        return report.get("merge_state") == "merge_started"

    # A publication cut off half way is settled first: another run published
    # before it would move the target and hide what became of it.
    for run in sorted(terminal_runs.values(), key=publication_started, reverse=True):
        try:
            run_promoted, run_blocked = _promote_terminal_run(
                run,
                instance,
                configured_strategy,
                catalog,
                query_catalog_manager,
                approval_policy=approval_policy,
            )
        except Exception:
            logger.warning("wap_run_processing_failed", run_id=run.run_id, exc_info=True)
            continue
        promoted += run_promoted
        blocked += run_blocked

    if configured_strategy == WAP_STRATEGY_BRANCH:
        _drop_answered_settlements()
        _carry_out_discards(instance, catalog, query_catalog_manager)
    _settle_abandoned_launches(
        instance, configured_strategy, catalog, query_catalog_manager, evaluation_time
    )

    if promoted or blocked:
        logger.info(
            "wap_auto_promotion_sensor_completed",
            promoted=promoted,
            blocked=blocked,
            scanned_runs=len(terminal_runs),
        )

    return evaluation_time.isoformat()


def _settle_abandoned_launches(
    instance: WapRunStore,
    strategy: str,
    catalog: Any,
    query_catalog_manager: RefQueryCatalogManager | None,
    now: datetime,
) -> None:
    """End launches whose launcher died before the orchestrator was given a run.

    A launch is prepared (staging branch, report) and then submitted. A
    launcher killed in between leaves a report that no run will ever settle,
    and every later launch of its assets would wait behind it. Once such a
    report is older than ``LAUNCH_ABANDONED_AFTER`` and the orchestrator has
    no run for it, it ends as ``launch_rejected`` (``launch_abandoned``). Its
    staging branch is deleted when nothing was written to it.
    """
    evidence = _evidence()
    try:
        paths = sorted(evidence.directory.glob("*.json"))
    except OSError:
        return
    for path in paths:
        report = evidence.read_report(path.stem)
        if report is None or report.get("dagster_run_id"):
            continue
        logical_run_id = path.stem
        if _abandoned_awaiting_cleanup(report):
            # Settled earlier, but its staging ref could not be removed then.
            _clean_abandoned_launch(
                logical_run_id, report, strategy, catalog, query_catalog_manager
            )
            continue
        if report.get("status") not in _UNSUBMITTED_STATES:
            continue
        created = _report_time(report.get("created_at"))
        if created is None or created + LAUNCH_ABANDONED_AFTER > now:
            continue
        try:
            if any(True for _ in instance.runs_with_logical_id(logical_run_id)):
                # The orchestrator did take a run: its end settles the report.
                continue
        except Exception:
            logger.warning("wap_abandoned_launch_lookup_failed", run_id=logical_run_id)
            continue
        if not write_wap_report(
            logical_run_id,
            status="launch_rejected",
            failure_reason="launch_abandoned",
            launch_error="The command or trigger that prepared this launch stopped before "
            "the orchestrator was given a run. Nothing ran.",
        ):
            continue
        cleaned = _clean_abandoned_launch(
            logical_run_id, report, strategy, catalog, query_catalog_manager
        )
        logger.warning(
            "wap_abandoned_launch_settled", run_id=logical_run_id, branch_deleted=cleaned
        )


def _abandoned_awaiting_cleanup(report: dict[str, Any]) -> bool:
    return (
        report.get("status") == "launch_rejected"
        and report.get("failure_reason") in {"launch_abandoned", "launch_failed", "launch_rejected"}
        # Nothing was staged without a branch: nothing to clean up.
        and bool(report.get("branch"))
        and not report.get("cleanup_complete")
        and report.get("cleanup_state") != "cleanup_complete"
    )


def _clean_abandoned_launch(
    logical_run_id: str,
    report: dict[str, Any],
    strategy: str,
    catalog: Any,
    query_catalog_manager: RefQueryCatalogManager | None,
) -> bool:
    """Remove an abandoned launch's staging ref; retried on later passes until done.

    Branch strategy deletes the branch only while it is still at the commit
    it was created from (nothing was written). Snapshot strategy aborts the
    candidate namespace, which publishes nothing.
    """
    branch_name = report.get("branch")
    if not isinstance(branch_name, str) or not branch_name:
        return False
    if report.get("strategy", strategy) != strategy:
        # Written under another strategy: this pass holds the wrong catalogue.
        return False
    if strategy == WAP_STRATEGY_SNAPSHOT:
        cleaned = _cleanup_owned_candidates(catalog, branch_name)
    elif _branch_gone(catalog, branch_name):
        # Deleted already (an earlier pass whose report write failed, or by
        # hand): only its query catalog may be left.
        cleaned = _drop_ref_query_catalog(query_catalog_manager, branch_name)
    else:
        unchanged = report.get("launch_source_hash")
        cleaned = bool(
            isinstance(unchanged, str)
            and unchanged
            and _cleanup_owned_wap_branch(
                catalog, branch_name, query_catalog_manager, expected_hash=unchanged
            )
        )
    if cleaned:
        write_wap_report(
            logical_run_id, status="cleanup_complete", branch=branch_name, cleanup_complete=True
        )
    return cleaned


def _branch_gone(catalog: Any, branch_name: str) -> bool:
    """Whether the catalogue says this branch does not exist (False when it cannot say)."""
    get_branch_hash = getattr(catalog, "get_branch_hash", None)
    if not callable(get_branch_hash):
        return False
    try:
        return not get_branch_hash(branch_name)
    except Exception:
        logger.warning("wap_report_branch_hash_failed", branch_name=branch_name, exc_info=True)
        return False


def _drop_ref_query_catalog(
    query_catalog_manager: RefQueryCatalogManager | None, branch_name: str
) -> bool:
    if query_catalog_manager is None:
        return True
    try:
        query_catalog_manager.drop_ref_query_catalog(branch_name)
    except Exception:
        logger.warning("wap_query_catalog_cleanup_failed", branch_name=branch_name, exc_info=True)
        return False
    return True


def _report_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _settlement(logical_run_id: str, report: dict[str, Any] | None) -> dict[str, Any] | None:
    """What a person said about a held run's publication (``phlo wap settle``), if it still applies.

    The answer is about the hold and the candidate it was given for; once either
    has changed it answers nothing.
    """
    from phlo.wap_settle import WapSettlements, settle_refusal

    request = WapSettlements(_project_root()).read(logical_run_id)
    if request is None or report is None:
        return None
    if (
        settle_refusal(report, str(request.get("outcome"))) is not None
        or request.get("held_for") != report.get("failure_reason")
        or request.get("source_hash") != report.get("source_hash")
    ):
        return None
    return request


def _settled_by(request: dict[str, Any]) -> dict[str, Any]:
    """What the run's report keeps of a person's answer."""
    return {
        "settlement": {
            "outcome": request["outcome"],
            "decided_by": request["actor"],
            "decided_at": request["requested_at"],
            "reason": request.get("reason"),
            "held_for": request["held_for"],
        },
        "settlement_refused": None,
    }


def _drop_answered_settlements() -> None:
    """Remove the settlements of runs that no longer wait for one."""
    from phlo.wap_settle import WapSettlements

    settlements = WapSettlements(_project_root())
    for logical_run_id in settlements.requested():
        try:
            report = _evidence().read_report(logical_run_id)
        except ValueError:
            report = None
        if _settlement(logical_run_id, report) is None:
            settlements.finish(logical_run_id)


def _refuse_settlement(logical_run_id: str) -> None:
    """Drop a "published" for a target that is still where the run found it, and say so."""
    from phlo.wap_settle import WapSettlements

    logger.warning("wap_settlement_refused", run_id=logical_run_id, reason="target_unchanged")
    write_wap_report(
        logical_run_id,
        settlement_refused="Not settled: nothing went live in the target since this run started.",
    )
    WapSettlements(_project_root()).finish(logical_run_id)


def _settle_reviewed_run(
    run,
    instance,
    catalog,
    query_catalog_manager,
    branch_name: str,
    logical_run_id: str,
    prior_report: dict[str, Any],
    request: dict[str, Any],
) -> tuple[int, int]:
    """Finish a run whose branch a second person published outside this promotion.

    Refused while the target is still where the run started from, since then
    nothing can have been published.
    """
    launched_on = prior_report.get("launch_target_hash_before")
    target_hash = _branch_hash(catalog, _publication_target(run))
    if not target_hash:
        # The catalog does not answer; keep the request for the next tick.
        return (0, 1)
    if target_hash == launched_on:
        _refuse_settlement(logical_run_id)
        return (0, 1)
    source_hash = _branch_hash(catalog, branch_name) or prior_report.get("source_hash")
    if not write_wap_report(logical_run_id, review_required=False, **_settled_by(request)):
        return (0, 1)
    logger.info("wap_run_settled", run_id=logical_run_id, outcome="published")
    return _finish_branch_promotion(
        run,
        instance,
        catalog,
        query_catalog_manager,
        branch_name,
        logical_run_id,
        _evidence().read_report(logical_run_id),
        source_hash,
        launched_on,
        False,
    )


def _carry_out_discards(
    instance: WapRunStore,
    catalog: Any,
    query_catalog_manager: RefQueryCatalogManager | None,
) -> None:
    """Delete the staging data of runs someone asked to discard (``phlo wap discard``).

    Each request is checked again here, against the run's report and every
    orchestrator run of its logical id: a run that published anything, or
    still has a run going, keeps its branch.
    """
    from phlo.row_counts import forget_counts
    from phlo.wap_discard import WapDiscards, discard_refusal

    discards = WapDiscards(_project_root())
    for logical_run_id in discards.requested():
        request = discards.read(logical_run_id)
        try:
            report = _evidence().read_report(logical_run_id)
        except ValueError:
            report = None
        refusal = discard_refusal(report)
        if request is None or report is None:
            refusal = refusal or "damaged request"
        elif refusal is None and any(
            _normalized_run_status(run) is None
            for run in instance.runs_with_logical_id(logical_run_id)
        ):
            # A re-execution is still going; try again on a later tick.
            continue
        if refusal is not None or request is None or report is None:
            logger.warning("wap_discard_refused", run_id=logical_run_id, reason=refusal)
            discards.finish(logical_run_id)
            continue
        branch_name = str(report.get("branch") or "")
        if not branch_name:
            # Nothing was staged (refused when asked; guards older requests).
            discards.finish(logical_run_id)
            continue
        if not _cleanup_owned_wap_branch(catalog, branch_name, query_catalog_manager):
            logger.warning("wap_discard_incomplete", run_id=logical_run_id, branch_name=branch_name)
            continue
        forget_counts(branch_name, _project_root())
        write_wap_report(
            logical_run_id,
            status="cleanup_complete",
            branch=branch_name,
            cleanup_complete=True,
            discarded_by=request["actor"],
            discard_reason=request.get("reason"),
        )
        discards.finish(logical_run_id)
        logger.info("wap_run_discarded", run_id=logical_run_id, branch_name=branch_name)


def _all_checks_passed(instance: Any, run_id: str) -> bool:
    """Return True when no ERROR-severity check failed in the run.

    Failed WARN-severity checks are non-blocking: recorded as durable
    warning evidence but never gating promotion (zero executed checks also
    counts as passed). Unreadable outcomes fail closed."""
    records = _quality_check_records(instance, run_id)
    if records is None:
        logger.warning("wap_all_checks_passed_filter_failed", run_id=run_id)
        return False
    warning_failures = 0
    blocking_failure_seen = False
    for record in records:
        if record.get("passed"):
            continue
        if record.get("severity") == "warn":
            warning_failures += 1
            continue
        blocking_failure_seen = True
    if warning_failures:
        logger.info(
            "wap_promotion_warn_check_failures_non_blocking",
            warning_failures=warning_failures,
        )
    return not blocking_failure_seen


# ---------------------------------------------------------------------------
# Sensor 2: Branch cleanup
# ---------------------------------------------------------------------------


def _same_launch(runs: list[Any]) -> bool:
    """Whether runs that share a launch's branch also agree on its project and attempt."""
    identities = {
        tuple(
            (getattr(run, "tags", {}) or {}).get(tag) for tag in ("phlo/project_id", "phlo/attempt")
        )
        for run in runs
    }
    return len(identities) == 1


def _run_of_branch(
    instance: WapRunStore, branch_name: str, logical_run_id: str, report: dict[str, Any] | None
) -> Any | None:
    """The one orchestrator run that wrote a staging branch; None, recorded as a gap, if unclear.

    The branch suffix is a logical run ID, never a physical one: runs are found
    through the logical ``phlo/run_id`` tag and must carry the exact
    ``phlo/wap_branch`` tag.
    """
    matches = [
        run
        for run in instance.runs_with_logical_id(logical_run_id)
        if (getattr(run, "tags", {}) or {}).get(WAP_BRANCH_TAG) == branch_name
    ]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        missing, reason = ["run_status"], "cleanup_no_exact_tagged_run"
    elif not _same_launch(matches):
        missing, reason = ["project_id", "attempt"], "cleanup_correlation_conflict"
    else:
        # A re-execution carries the launch's tags but is refused before it
        # writes, so the run that phlo launched decides, once all have ended.
        registered = (report or {}).get("dagster_run_id")
        own = [run for run in matches if registered and run.run_id == registered]
        ended = all(_normalized_run_status(run) is not None for run in matches)
        if len(own) == 1 and ended:
            return own[0]
        missing, reason = ["run_status"], "cleanup_ambiguous_tagged_runs"
    _record_uncorrelated_gap(logical_run_id, branch=branch_name, missing=missing, reason=reason)
    return None


def _may_still_publish(report: dict[str, Any] | None) -> bool:
    """Whether promotion could still publish a succeeded run on a later pass."""
    if not report or report.get("merge_state") == "merged":
        return False
    status = report.get("status")
    return status in {"launched", "promotion_pending", "incomplete"} or (
        status == "promotion_blocked" and report.get("failure_reason") in _RETRIED_REASONS
    )


def cleanup_wap_branches(instance: WapRunStore) -> str | None:
    """Delete stale WAP pipeline branches past the retention period.

    Scans the versioned catalogue for branches matching the ``pipeline-run-``
    prefix.  For each branch past the 24-hour retention threshold the suffix is
    treated as a logical run ID: Dagster is queried by the ``phlo/run_id`` tag
    and only runs whose ``phlo/wap_branch`` tag exactly equals the candidate
    branch are considered.  The branch is deleted only when a single exact
    match exists, it is terminal, and its project/attempt correlation resolves.

    Branches are retained and an incomplete maintenance evidence gap is
    recorded when the matched run is active, absent, ambiguous, or conflicts on
    project/attempt metadata. Unacknowledged merge intents are also retained
    until their catalogue outcome is resolved. The logical run ID is the cleanup/report
    identity; the physical Dagster run ID is used only for status.

    """
    from phlo.row_counts import forget_counts

    if (skip := _wap_disabled_skip(WAP_STRATEGY_BRANCH)) is not None:
        return skip
    catalog = _load_versioned_catalog()
    query_catalog_manager = _load_ref_query_catalog_manager()

    retention_cutoff = datetime.now(UTC) - timedelta(hours=DEFAULT_RETENTION_HOURS)

    branches = catalog.list_branches()
    pipeline_branches = [b for b in branches if _is_owned_wap_branch(b.name)]

    deleted = 0
    skipped = 0

    for branch in pipeline_branches:
        logical_run_id = branch.name.removeprefix(OWNED_WAP_BRANCH_PREFIX)
        report = _evidence().read_report(logical_run_id)
        # Not every catalogue records when a branch was made (Nessie does not);
        # the run's report is written right after its branch.
        created_at = branch.created_at or _report_time((report or {}).get("created_at"))
        if created_at is None or created_at > retention_cutoff:
            skipped += 1
            continue

        selected_run = _run_of_branch(instance, branch.name, logical_run_id, report)
        if selected_run is None:
            continue

        # Use the run's physical ID only for its status.
        if not _check_wap_run_context(selected_run, branch.name, catalog):
            skipped += 1
            continue
        run_status = _normalized_run_status(selected_run)

        # Active: the matched run has not reached a terminal state.
        if run_status is None:
            _record_uncorrelated_gap(
                logical_run_id,
                branch=branch.name,
                missing=["run_status"],
                reason="cleanup_run_active",
            )
            continue

        # Fail closed when the matched run lacks project/attempt correlation.
        cleanup_run = type(
            "CleanupRun",
            (),
            {
                "run_id": logical_run_id,
                "tags": dict(getattr(selected_run, "tags", {}) or {}),
            },
        )()
        project_id = _project_id_for_run(cleanup_run)
        attempt = _attempt_for_run(cleanup_run)
        if not project_id or attempt is None:
            _record_uncorrelated_gap(
                logical_run_id,
                branch=branch.name,
                missing=[
                    field
                    for field, value in (("project_id", project_id), ("attempt", attempt))
                    if not value
                ],
                reason="cleanup_report_missing_correlation",
            )
            continue

        if run_status == "success" and _may_still_publish(report):
            # Promotion has not decided yet (its sensor was off, or something
            # it needs does not answer). This is the only copy of a good run.
            skipped += 1
            logger.warning(
                "wap_cleanup_waits_for_promotion",
                run_id=logical_run_id,
                branch_name=branch.name,
            )
            continue
        if report and report.get("review_required"):
            skipped += 1
            continue
        if report and report.get("merge_state") == "merge_started":
            # Retention cannot resolve a lost acknowledgement. This ref may
            # still be the only recoverable copy of an unpublished batch.
            skipped += 1
            logger.warning(
                "wap_cleanup_merge_recovery_required",
                run_id=logical_run_id,
                branch_name=branch.name,
            )
            continue

        cleanup_complete = _cleanup_owned_wap_branch(
            catalog,
            branch.name,
            query_catalog_manager,
            expected_hash=report.get("source_hash")
            if report and report.get("merge_state") == "merged"
            else None,
        )
        write_wap_report(
            logical_run_id,
            status="cleanup_complete" if cleanup_complete else "cleanup_incomplete",
            branch=branch.name,
            cleanup_complete=cleanup_complete,
            failure_reason=None if cleanup_complete else "branch_cleanup_incomplete",
        )
        if cleanup_complete:
            if not report or report.get("merge_state") != "merged":
                forget_counts(branch.name, _project_root())
            deleted += 1
            logger.info(
                "wap_branch_cleaned_up",
                branch_name=branch.name,
                created_at=created_at.isoformat(),
            )
            _emit_wap_observation(
                run=cleanup_run,
                status="success",
                run_status=run_status,
                operation="cleanup",
                catalog_ref=branch.name,
                source_hash=branch.hash,
                merge_outcome="deleted",
                metadata={"retention_hours": DEFAULT_RETENTION_HOURS},
            )
        else:
            logger.warning(
                "wap_branch_cleanup_failed",
                branch_name=branch.name,
            )

    if deleted or skipped:
        logger.info(
            "wap_branch_cleanup_sensor_completed",
            deleted=deleted,
            skipped=skipped,
            total_pipeline_branches=len(pipeline_branches),
        )
    return None


# ---------------------------------------------------------------------------
# Definitions helper
# ---------------------------------------------------------------------------


def _iter_snapshot_strategy_reports() -> list[dict[str, Any]]:
    """List durable reports launched under the snapshot strategy."""
    evidence = _evidence()
    try:
        report_dir = evidence.directory
        paths = sorted(report_dir.glob("*.json"))
    except OSError:
        return []
    reports: list[dict[str, Any]] = []
    for path in paths:
        if path.parent.name != "wap-reports":
            continue
        payload = evidence.read_report(path.stem)
        if isinstance(payload, dict) and payload.get("strategy") == WAP_STRATEGY_SNAPSHOT:
            reports.append(payload)
    return reports


def cleanup_wap_candidates(instance: WapRunStore) -> str | None:
    """Abort stale snapshot-strategy candidate namespaces past retention.

    Correlates each snapshot-strategy report to exactly one terminal Dagster
    run through the logical ``phlo/run_id`` tag plus the exact ``phlo/wap_branch``
    tag, mirroring the branch cleanup sensor. Candidate namespaces of runs
    that are active, ambiguous, or uncorrelated are retained for audit.
    """
    if (skip := _wap_disabled_skip(WAP_STRATEGY_SNAPSHOT)) is not None:
        return skip
    catalog = _load_snapshot_promotion_catalog()
    retention_cutoff = datetime.now(UTC) - timedelta(hours=DEFAULT_RETENTION_HOURS)

    aborted = 0
    skipped = 0

    for report in _iter_snapshot_strategy_reports():
        if report.get("review_required") or report.get("merge_state") == "merge_started":
            skipped += 1
            continue
        namespace = report.get("branch")
        logical_run_id = report.get("run_id")
        if not namespace or not logical_run_id:
            continue
        updated_at = report.get("updated_at")
        try:
            report_time = (
                datetime.fromisoformat(updated_at) if isinstance(updated_at, str) else None
            )
        except ValueError:
            report_time = None
        if report_time is None or report_time > retention_cutoff:
            skipped += 1
            continue

        candidate_runs = list(instance.runs_with_logical_id(str(logical_run_id)))
        exact_matches = [
            run
            for run in candidate_runs
            if (getattr(run, "tags", {}) or {}).get(WAP_BRANCH_TAG) == namespace
        ]
        if len(exact_matches) != 1:
            _record_uncorrelated_gap(
                str(logical_run_id),
                branch=str(namespace),
                missing=["run_status"],
                reason="cleanup_ambiguous_or_missing_tagged_run",
            )
            continue

        selected_run = exact_matches[0]
        if not _check_wap_run_context(selected_run, str(namespace), catalog):
            skipped += 1
            continue
        run_status = _normalized_run_status(selected_run)
        if run_status is None:
            skipped += 1
            continue

        cleanup_run = type(
            "CleanupRun",
            (),
            {
                "run_id": logical_run_id,
                "tags": dict(getattr(selected_run, "tags", {}) or {}),
            },
        )()
        cleanup_complete = _cleanup_owned_candidates(catalog, str(namespace))
        write_wap_report(
            str(logical_run_id),
            status="cleanup_complete" if cleanup_complete else "cleanup_incomplete",
            branch=namespace,
            cleanup_complete=cleanup_complete,
            failure_reason=None if cleanup_complete else "candidate_cleanup_incomplete",
        )
        if cleanup_complete:
            aborted += 1
            logger.info(
                "wap_candidates_cleaned_up",
                branch_name=namespace,
                dagster_run_id=selected_run.run_id,
            )
            _emit_wap_observation(
                run=cleanup_run,
                status="success",
                run_status=run_status,
                operation="cleanup",
                catalog_ref=str(namespace),
                source_hash=None,
                merge_outcome="deleted",
                metadata={"retention_hours": DEFAULT_RETENTION_HOURS},
            )
        else:
            logger.warning("wap_candidate_cleanup_failed", branch_name=namespace)

    if aborted or skipped:
        logger.info(
            "wap_candidate_cleanup_sensor_completed",
            aborted=aborted,
            skipped=skipped,
        )
    return None


def _promote_terminal_run(
    run,
    instance,
    configured_strategy,
    catalog,
    query_catalog_manager,
    *,
    approval_policy: _ApprovalPolicy | None = None,
):
    promoted = blocked = 0
    run_tags = run.tags or {}
    branch_name = run_tags.get(WAP_TAG_KEY)
    if not branch_name:
        return (promoted, blocked)

    if not _is_owned_wap_branch(branch_name):
        logger.warning(
            "wap_promotion_skipped_unowned_ref",
            run_id=run.run_id,
            branch_name=branch_name,
        )
        return (promoted, blocked)

    manifest = _migrate_launch_hashes(run)
    if manifest is None:
        logical_run_id = _logical_run_id(run)
        if logical_run_id:
            write_wap_report(
                logical_run_id,
                status="promotion_blocked",
                branch=branch_name,
                failure_reason="launch_manifest_or_immutable_tags_invalid",
            )
        logger.warning(
            "wap_promotion_blocked_launch_manifest_invalid",
            run_id=run.run_id,
            branch_name=branch_name,
        )
        blocked += 1
        return (promoted, blocked)

    manifest_logical_run_id = manifest.report["run_id"]
    # Tags are projections, not the retry queue or completion authority.
    if (
        manifest.report.get("status") == "promoted"
        and manifest.report.get("delivery_complete") is True
    ):
        return (promoted, blocked)
    if (
        manifest.report.get("cleanup_state") == "cleanup_complete"
        and manifest.report.get("merge_state") != "merged"
    ):
        # Discarded, or cleaned up unpublished: the staging ref is gone and
        # the report already says how the run ended.
        return (promoted, blocked)
    if not _check_wap_run_context(run, branch_name, catalog):
        return (promoted, blocked + 1)
    target_ref = _publication_target(run)
    # Fail closed on configuration drift: a run launched under a different
    # strategy must never be advanced with the wrong catalog contract.
    report_strategy = manifest.report["strategy"]
    if report_strategy != configured_strategy:
        write_wap_report(
            manifest_logical_run_id,
            status="promotion_blocked",
            branch=branch_name,
            failure_reason="wap_strategy_mismatch",
        )
        logger.warning(
            "wap_promotion_blocked_strategy_mismatch",
            run_id=run.run_id,
            branch_name=branch_name,
            report_strategy=report_strategy,
            configured_strategy=configured_strategy,
        )
        blocked += 1
        return (promoted, blocked)

    run_status = _normalized_run_status(run)
    if run_status in {"failed", "cancelled"}:
        # Failed WAP runs are audit artifacts, like quality-rejected
        # runs. The cleanup sensor owns their branch's eventual removal after
        # its retention period; promotion must never delete it eagerly. The
        # run's query catalog is only a way into that branch, recreated on
        # demand, so it goes now rather than outliving the run (issue 1610).
        _release_run_query_catalog(query_catalog_manager, branch_name)
        if not write_wap_report(
            _logical_run_id(run),
            status=run_status,
            branch=branch_name,
            dagster_run_id=run.run_id,
            failure_reason=f"{getattr(instance, 'orchestrator', 'dagster')}_run_{run_status}",
        ):
            logger.warning("wap_terminal_run_report_write_failed", run_id=run.run_id)
            return (promoted, blocked)
        blocked += 1
        logger.info(
            "wap_promotion_skipped_terminal_failed_run_branch_retained",
            run_id=run.run_id,
            branch_name=branch_name,
            run_status=run_status,
        )
        return (promoted, blocked)

    if not _all_checks_passed(instance, run.run_id):
        quality_decision_id, quality_metadata = _quality_evidence(
            run.run_id,
            instance,
            project_id=_project_id_for_run(run),
            attempt=_attempt_for_run(run),
            evidence_run_id=_logical_run_id(run),
        )
        if quality_decision_id is None:
            write_wap_report(
                _logical_run_id(run),
                status="promotion_blocked",
                branch=branch_name,
                target_branch=target_ref,
                failure_reason="quality_evidence_unavailable",
            )
            _emit_wap_observation(
                run=run,
                status="incomplete",
                run_status="success",
                operation="promotion",
                catalog_ref=target_ref,
                source_hash=_branch_hash(catalog, branch_name),
                target_hash=_branch_hash(catalog, target_ref),
                merge_outcome="skipped_quality_evidence_unavailable",
                metadata={
                    **quality_metadata,
                    "changed_content_keys": {"status": "unavailable"},
                },
            )
            blocked += 1
            return (promoted, blocked)
        write_wap_report(
            _logical_run_id(run),
            status="promotion_blocked",
            branch=branch_name,
            source_hash=_branch_hash(catalog, branch_name),
            target_branch=target_ref,
            target_hash_before=_branch_hash(catalog, target_ref),
            failure_reason="asset_checks_failed",
        )
        _emit_wap_observation(
            run=run,
            status="rejected",
            run_status="success",
            operation="promotion",
            catalog_ref=target_ref,
            source_hash=_branch_hash(catalog, branch_name),
            target_hash=_branch_hash(catalog, target_ref),
            merge_outcome="rejected_quality",
            quality_decision_id=quality_decision_id,
            metadata={
                **quality_metadata,
                "changed_content_keys": {"status": "unavailable"},
            },
        )
        blocked += 1
        if manifest.report.get("failure_reason") != "asset_checks_failed":
            # Once per run: a blocked run is looked at again on every tick.
            _release_run_query_catalog(query_catalog_manager, branch_name)
        logger.info(
            "wap_promotion_blocked_quality_branch_retained",
            run_id=run.run_id,
            branch_name=branch_name,
        )
        return (promoted, blocked)

    quality_decision_id, quality_metadata = _quality_evidence(
        run.run_id,
        instance,
        project_id=_project_id_for_run(run),
        attempt=_attempt_for_run(run),
        evidence_run_id=_logical_run_id(run),
    )
    if quality_decision_id is None:
        write_wap_report(
            _logical_run_id(run),
            status="promotion_blocked",
            branch=branch_name,
            target_branch=target_ref,
            failure_reason="quality_evidence_unavailable",
        )
        _emit_wap_observation(
            run=run,
            status="incomplete",
            run_status="success",
            operation="promotion",
            catalog_ref=target_ref,
            source_hash=_branch_hash(catalog, branch_name),
            target_hash=_branch_hash(catalog, target_ref),
            merge_outcome="skipped_quality_evidence_unavailable",
            metadata={**quality_metadata, "changed_content_keys": {"status": "unavailable"}},
        )
        blocked += 1
        return (promoted, blocked)
    return _promote_validated_run(
        run,
        instance,
        configured_strategy,
        catalog,
        query_catalog_manager,
        branch_name,
        report_strategy,
        quality_decision_id,
        quality_metadata,
        approval_policy=approval_policy,
    )


@dataclass(frozen=True)
class _ApprovalPolicy:
    """Which publications need a person's approval, read once per sensor tick.

    ``assets`` holds the keys whose tags declare ``approve=True``; ``None``
    means the definitions could not be read, which requires approval for
    every run rather than guessing that none is needed.
    """

    project: bool
    assets: frozenset[str] | None

    def required_by(self, run: Any) -> list[str]:
        reasons = [PROJECT_POLICY] if self.project else []
        if self.assets is None:
            return [*reasons, "approval_policy_unavailable"]
        selection = getattr(run, "asset_selection", None)
        if not selection:
            # A run without an explicit selection may materialize any asset.
            selected = self.assets
        else:
            selected = frozenset(_asset_key_text(key) for key in selection) & self.assets
        return [*reasons, *sorted(f"asset:{key}" for key in selected)]


def approval_policy(approval_assets: frozenset[str] | None) -> _ApprovalPolicy:
    """The tick's approval policy from the asset keys that declare ``approve=True``.

    ``None`` means the orchestrator could not read its asset definitions,
    which requires approval for every run rather than guessing none is needed.
    """
    from phlo.infrastructure.config import load_wap_config

    return _ApprovalPolicy(project=load_wap_config().require_approval, assets=approval_assets)


def _candidate_identity(catalog: Any, strategy: str, branch_name: str) -> str | None:
    """Identity of exactly what promotion would publish now."""
    if strategy == WAP_STRATEGY_SNAPSHOT:
        try:
            candidates = catalog.list_candidates(namespace=branch_name)
        except Exception:
            logger.warning("wap_candidate_listing_failed", branch_name=branch_name, exc_info=True)
            return None
        return ",".join(sorted(str(candidate.snapshot_id) for candidate in candidates)) or None
    return _branch_hash(catalog, branch_name)


def _approval_gate(
    *,
    run: Any,
    catalog: Any,
    strategy: str,
    branch_name: str,
    logical_run_id: str,
    prior_report: dict[str, Any] | None,
    policy: _ApprovalPolicy,
    quality_decision_id: str | None,
    quality_metadata: dict[str, Any],
) -> tuple[bool, str | None]:
    """Hold an audited candidate until a person approves it.

    Returns ``(proceed, approved_candidate)``. A run that once needed approval
    keeps needing it, even if the policy is later removed from its assets.
    The decision must name the candidate promotion would publish now; a
    changed candidate is held again for a new decision.
    """
    previous = (prior_report or {}).get("approval")
    previous = previous if isinstance(previous, dict) else {}
    required_by = sorted(set(policy.required_by(run)) | set(previous.get("required_by") or []))
    if not required_by:
        return True, None
    current = _candidate_identity(catalog, strategy, branch_name)
    if current is None:
        write_wap_report(
            logical_run_id,
            status="promotion_pending",
            failure_reason="catalog_hash_unavailable",
        )
        return False, None
    # phlo itself may have moved the run onto a newer target after a person
    # approved it. The rows are the ones they looked at.
    candidate = _before_rebases(current, prior_report)
    approvals = WapApprovals(_project_root())
    try:
        decision: ApprovalDecision | None = approvals.read(logical_run_id, candidate)
    except ApprovalError:
        logger.warning("wap_approval_record_invalid", run_id=run.run_id, exc_info=True)
        decision = None
    base = {
        "required": True,
        "required_by": required_by,
        "requested_at": previous.get("requested_at") or datetime.now(UTC).isoformat(),
    }
    if decision is None:
        stale = bool(
            previous.get("stale") and previous.get("candidate") == candidate
        ) or _approved_elsewhere(approvals, logical_run_id, previous, candidate)
        approval = {**base, "state": "awaiting", "candidate": candidate, "stale": stale}
        reason = "approval_stale" if stale else "approval_required"
        if previous != approval or not _held_for(prior_report, reason):
            write_wap_report(
                logical_run_id,
                status="promotion_blocked",
                branch=branch_name,
                failure_reason=reason,
                review_required=True,
                review_message="Waiting for a person to approve this private copy before it goes live.",
                approval=approval,
            )
            logger.info(
                "wap_promotion_awaiting_approval",
                run_id=run.run_id,
                branch_name=branch_name,
                required_by=required_by,
            )
        return False, None
    approval = {**base, "state": decision.decision, **decision.to_report()}
    if decision.decision == "rejected":
        if not _held_for(prior_report, "approval_rejected"):
            write_wap_report(
                logical_run_id,
                status="promotion_blocked",
                branch=branch_name,
                failure_reason="approval_rejected",
                review_required=False,
                review_message=decision.reason,
                approval=approval,
            )
        if previous.get("state") != "rejected":
            _emit_wap_observation(
                run=run,
                status="rejected",
                run_status="success",
                operation="promotion",
                catalog_ref=_publication_target(run),
                source_hash=candidate if strategy != WAP_STRATEGY_SNAPSHOT else None,
                merge_outcome="rejected_approval",
                quality_decision_id=quality_decision_id,
                metadata={**quality_metadata, "approval": approval},
            )
            logger.info("wap_promotion_rejected_by_approver", run_id=run.run_id)
        return False, None
    if previous != approval and not write_wap_report(
        logical_run_id,
        review_required=False,
        review_message=None,
        failure_reason=None,
        approval=approval,
    ):
        return False, None
    return True, current


def _held_for(report: dict[str, Any] | None, reason: str) -> bool:
    """Whether a run's report already says that it is held for this reason."""
    return (
        report is not None
        and report.get("status") == "promotion_blocked"
        and report.get("failure_reason") == reason
    )


def _before_rebases(candidate: str, report: dict[str, Any] | None) -> str:
    """The hash that a run's candidate had before phlo moved it onto a newer target."""
    recorded = (report or {}).get("rebases")
    for step in reversed(recorded if isinstance(recorded, list) else []):
        if isinstance(step, dict) and step.get("to") == candidate and step.get("from"):
            candidate = str(step["from"])
    return candidate


def _approved_elsewhere(
    approvals: WapApprovals, logical_run_id: str, previous: dict[str, Any], candidate: str
) -> bool:
    """Whether an earlier candidate of this run was approved before it changed."""
    earlier = previous.get("candidate")
    if not isinstance(earlier, str) or earlier == candidate:
        return False
    if previous.get("state") == "approved":
        return True
    try:
        decision = approvals.read(logical_run_id, earlier)
    except ApprovalError:
        return False
    return decision is not None and decision.decision == "approved"


def _approval_evidence(logical_run_id: str) -> dict[str, Any]:
    """The recorded approval of a promoted run, for its publish observation."""
    approval = (_evidence().read_report(logical_run_id) or {}).get("approval")
    return {"approval": approval} if isinstance(approval, dict) else {}


def _project_root() -> Path:
    return Path(get_process_settings().get("PHLO_PROJECT_PATH", "."))


def _promotion_review_policy(
    *, second_gold_reviewer: bool, require_merge_reason: bool, logical_run_id: str | None
) -> tuple[bool, str | None]:
    """Require independent review before constructing an automatic merge reason."""
    if second_gold_reviewer:
        return True, None
    if require_merge_reason:
        return (
            False,
            f"Put WAP run {logical_run_id} live: all required quality checks passed.",
        )
    return False, None


def _promote_validated_run(
    run,
    instance,
    configured_strategy,
    catalog,
    query_catalog_manager,
    branch_name,
    report_strategy,
    quality_decision_id,
    quality_metadata,
    *,
    approval_policy: _ApprovalPolicy | None = None,
):
    promoted = blocked = 0

    logical_run_id = _logical_run_id(run)
    prior_report = _evidence().read_report(logical_run_id)
    if prior_report and prior_report.get("status") == "promoted":
        completed = _finalize_wap_promotion(
            run,
            instance,
            logical_run_id=logical_run_id,
            branch_name=branch_name,
            source_hash=prior_report.get("source_hash"),
            target_hash_before=prior_report.get("target_hash_before"),
            target_hash_after=prior_report.get("target_hash_after"),
            source_deleted=prior_report.get("source_deleted") is True,
            target_catalog_ref=(
                f"release:{logical_run_id}"
                if report_strategy == WAP_STRATEGY_SNAPSHOT
                else _publication_target(run)
            ),
        )
        return (int(completed), blocked)
    if (
        report_strategy == WAP_STRATEGY_BRANCH
        and prior_report
        and prior_report.get("failure_reason") == "independent_gold_review_required"
        and (settled := _settlement(logical_run_id, prior_report)) is not None
    ):
        return _settle_reviewed_run(
            run,
            instance,
            catalog,
            query_catalog_manager,
            branch_name,
            logical_run_id,
            prior_report,
            settled,
        )
    merge_message = None
    if not prior_report or prior_report.get("merge_state") != "merged":
        try:
            governance = get_operational_settings()
        except StorageUnavailableError:
            write_wap_report(
                logical_run_id,
                status="promotion_blocked",
                branch=branch_name,
                failure_reason="governance_settings_unavailable",
            )
            blocked += 1
            return (promoted, blocked)
        review_required, merge_message = _promotion_review_policy(
            second_gold_reviewer=governance.second_gold_reviewer,
            require_merge_reason=governance.require_merge_reason,
            logical_run_id=logical_run_id,
        )
        if review_required:
            # Neither catalog strategy can prove non-gold classification
            # or carry independent human review. Do not persist merge intent.
            write_wap_report(
                logical_run_id,
                status="promotion_blocked",
                branch=branch_name,
                failure_reason="independent_gold_review_required",
                review_required=True,
                settings_revision=governance.settings_revision,
                review_message="phlo cannot prove by itself that this holds no gold data. "
                "Keep the private copy, and have a second person put it live.",
            )
            blocked += 1
            return (promoted, blocked)
    approved_candidate = None
    if not prior_report or prior_report.get("merge_state") not in {"merge_started", "merged"}:
        proceed, approved_candidate = _approval_gate(
            run=run,
            catalog=catalog,
            strategy=report_strategy,
            branch_name=branch_name,
            logical_run_id=logical_run_id,
            prior_report=prior_report,
            policy=approval_policy or _ApprovalPolicy(project=False, assets=frozenset()),
            quality_decision_id=quality_decision_id,
            quality_metadata=quality_metadata,
        )
        if not proceed:
            return (promoted, blocked + 1)
        if approved_candidate is not None:
            # The gate recorded the decision; later writes compare this version.
            prior_report = _evidence().read_report(logical_run_id)
    if report_strategy == WAP_STRATEGY_SNAPSHOT:
        advance = _advance_snapshot_promotion(
            catalog=catalog,
            run=run,
            branch_name=branch_name,
            logical_run_id=logical_run_id,
            prior_report=prior_report,
            quality_decision_id=quality_decision_id,
            quality_metadata=quality_metadata,
            approved_candidate=approved_candidate,
        )
        if advance is None:
            return (promoted, blocked)
        if _finalize_wap_promotion(
            run,
            instance,
            logical_run_id=logical_run_id,
            branch_name=branch_name,
            source_hash=advance["source_hash"],
            target_hash_before=advance["target_hash_before"],
            target_hash_after=advance["target_hash_after"],
            source_deleted=advance["source_deleted"],
            target_catalog_ref=f"release:{logical_run_id}",
        ):
            promoted += 1
            logger.info(
                "wap_candidate_promoted",
                run_id=run.run_id,
                branch_name=branch_name,
            )
        return (promoted, blocked)
    return _promote_branch(
        run,
        instance,
        catalog,
        query_catalog_manager,
        branch_name,
        logical_run_id,
        prior_report,
        quality_decision_id,
        quality_metadata,
        merge_message,
        approved_candidate=approved_candidate,
    )


def _resume_unacknowledged_publication(
    run,
    catalog,
    branch_name: str,
    target_ref: str,
    logical_run_id: str,
    prior_report: dict[str, Any] | None,
    *,
    source_hash: str | None,
    target_hash: str | None,
    message: str | None,
) -> tuple[bool, str, str] | None:
    """Settle a publication whose intent was recorded but whose outcome was not.

    Returns ``(merged, source_hash, target_hash_before)`` once the catalogue
    proves the outcome, publishing the pinned candidate if it never landed;
    None, after recording why, while it cannot.
    """
    pinned_target_hash = (prior_report or {}).get("target_hash_before")
    if target_hash and target_hash != pinned_target_hash:
        # The target moved: to this run's publication commit, which names the
        # source it publishes. A target still at its pinned hash stays as it
        # is, even when that hash is an earlier run's publication commit.
        target_hash = _published_source(catalog, target_ref, target_hash)
    if _publication_settled(prior_report, target_hash, source_hash):
        # The pinned fast-forward makes the outcome provable: the target is
        # either the pinned source hash (published) or still the hash it was
        # assigned from (never published: repeat the same conditional
        # assignment). Every gate passed before the intent was recorded.
        assert prior_report is not None
        pinned_source = str(prior_report["source_hash"])
        pinned_target = str(prior_report["target_hash_before"])
        logger.info(
            "wap_promotion_merge_outcome_recovered",
            run_id=run.run_id,
            branch_name=branch_name,
            published=target_hash == pinned_source,
        )
        merged = target_hash == pinned_source or _publish_pinned(
            catalog,
            branch_name,
            target_ref,
            message=message,
            source_hash=pinned_source,
            target_hash=pinned_target,
            commit_meta=_publication_commit_meta(run, logical_run_id),
        )
        return merged, pinned_source, pinned_target
    if not target_hash:
        # The catalog is unreachable, not ambiguous: settle it next tick.
        write_wap_report(
            logical_run_id,
            status="promotion_pending",
            failure_reason="catalog_hash_unavailable",
        )
        return None
    published = _found_in_history(catalog, target_ref, prior_report)
    if published is not None and prior_report is not None:
        logger.info(
            "wap_promotion_merge_outcome_recovered",
            run_id=run.run_id,
            branch_name=branch_name,
            published=published,
        )
        if published:
            return True, str(prior_report["source_hash"]), str(prior_report["target_hash_before"])
        # Another writer was first, so the assignment can never land. The next
        # pass starts over against the target as it is now.
        write_wap_report(
            logical_run_id,
            status="promotion_pending",
            merge_state="merge_failed",
            failure_reason="merge_branch_returned_false",
        )
        return None
    # Intent alone cannot distinguish a rejected merge from a committed merge
    # whose acknowledgement was lost when the target moved somewhere else:
    # that may belong to another writer, so retain the source until a
    # person says what the catalog's history shows.
    settled = _settlement(logical_run_id, prior_report)
    if (
        settled is not None
        and settled["outcome"] == "published"
        and (target_hash == pinned_target_hash)
    ):
        _refuse_settlement(logical_run_id)
    elif settled is not None and prior_report is not None:
        logger.info("wap_run_settled", run_id=logical_run_id, outcome=settled["outcome"])
        if settled["outcome"] == "published":
            if not write_wap_report(logical_run_id, **_settled_by(settled)):
                return None
            return True, str(prior_report["source_hash"]), str(prior_report["target_hash_before"])
        # The next pass starts over against the target as it is now.
        write_wap_report(
            logical_run_id,
            status="promotion_pending",
            merge_state="merge_failed",
            failure_reason="merge_branch_returned_false",
            **_settled_by(settled),
        )
        return None
    write_wap_report(
        logical_run_id,
        status="promotion_pending",
        failure_reason="merge_outcome_unknown",
    )
    logger.warning(
        "wap_promotion_merge_recovery_required",
        run_id=run.run_id,
        branch_name=branch_name,
    )
    return None


def _found_in_history(catalog: Any, target_ref: str, report: dict[str, Any] | None) -> bool | None:
    """Whether the target's history holds an interrupted publication; None when it cannot say."""
    was_published = getattr(catalog, "was_published", None)
    source = (report or {}).get("source_hash")
    since = (report or {}).get("target_hash_before")
    if not callable(was_published) or not source or not since:
        return None
    try:
        found = was_published(target_ref, source_hash=source, since_hash=since)
    except Exception:
        logger.warning("wap_publication_history_unavailable", ref=target_ref, exc_info=True)
        return None
    return found if isinstance(found, bool) else None


def _publication_base(
    catalog: Any,
    branch_name: str,
    target_ref: str,
    logical_run_id: str,
    report: dict[str, Any],
    *,
    source_hash: str,
    target_hash: str,
) -> tuple[str | None, str, list[dict[str, str]] | None]:
    """The target hash to publish onto, the source to publish and any rebase record.

    The target is expected where the run launched from; when it moved, the
    run is rebased onto it if the catalogue can combine them.
    """
    expected = report.get("launch_target_hash_before")
    if expected and target_hash != expected:
        rebased = _rebase_onto_moved_target(
            catalog,
            branch_name,
            target_ref,
            logical_run_id,
            report,
            source_hash=source_hash,
            launched_on=expected,
            target_hash=target_hash,
        )
        if rebased is not None:
            new_source, rebases = rebased
            return target_hash, new_source, rebases
    return expected, source_hash, None


def _rebase_onto_moved_target(
    catalog: Any,
    branch_name: str,
    target_ref: str,
    logical_run_id: str,
    report: dict[str, Any],
    *,
    source_hash: str,
    launched_on: str,
    target_hash: str,
) -> tuple[str, list[dict[str, str]]] | None:
    """Combine a run with what was published to its target since it launched.

    Runs launched close together (two schedules, a schedule and a watch, a
    person and a schedule) each stage on a branch of the target as it was at
    launch; once one publishes, the others' target has moved. When the target
    and the run changed different tables, the run's branch is replayed on top
    of the target and published as usual: what the run audited is unchanged.
    When both changed the same table, or the catalogue cannot replay a branch,
    or audits are bound to the candidate hash, the run stays held as
    ``target_hash_drift``. Returns the branch's new hash and the report's
    ``rebases`` record (written with the publication intent), or ``None``. A
    catalogue that fails to answer raises: that says nothing about the tables.
    """
    rebase = getattr(catalog, "rebase_branch", None)
    if not callable(rebase) or report.get("context", {}).get("require_candidate_bound_checks"):
        return None
    rebased = rebase(
        branch_name,
        onto=target_ref,
        expected_hash=source_hash,
        onto_hash=target_hash,
        message=f"Rebase {branch_name} onto {target_ref} for {logical_run_id}",
    )
    if not isinstance(rebased, str) or not rebased:
        write_wap_report(logical_run_id, rebase_refused_on=target_hash)
        return None
    logger.info(
        "wap_promotion_rebased_onto_target",
        branch_name=branch_name,
        target_ref=target_ref,
        onto=target_hash,
        rebased_hash=rebased,
    )
    recorded = report.get("rebases")
    rebases = recorded if isinstance(recorded, list) else []
    if rebased == source_hash:
        return rebased, rebases
    return rebased, [
        *rebases,
        {"from": source_hash, "to": rebased, "launched_on": launched_on, "onto": target_hash},
    ]


def _promote_branch(
    run,
    instance,
    catalog,
    query_catalog_manager,
    branch_name,
    logical_run_id,
    prior_report,
    quality_decision_id,
    quality_metadata,
    merge_message,
    *,
    approved_candidate: str | None = None,
):
    promoted = blocked = 0
    target_ref = _publication_target(run)
    source_hash = _branch_hash(catalog, branch_name)
    target_hash_before = _branch_hash(catalog, target_ref)
    already_merged = prior_report is not None and prior_report.get("merge_state") == "merged"
    merge_started = prior_report is not None and prior_report.get("merge_state") == "merge_started"
    if already_merged and prior_report is not None:
        source_hash = prior_report.get("source_hash") or source_hash
        target_hash_before = prior_report.get("target_hash_before") or target_hash_before
        merged = True
    elif merge_started:
        resumed = _resume_unacknowledged_publication(
            run,
            catalog,
            branch_name,
            target_ref,
            logical_run_id,
            prior_report,
            source_hash=source_hash,
            target_hash=target_hash_before,
            message=merge_message,
        )
        if resumed is None:
            return (promoted, blocked)
        merged, source_hash, target_hash_before = resumed
    else:
        if not source_hash or not target_hash_before:
            write_wap_report(
                logical_run_id,
                status="promotion_pending",
                failure_reason="catalog_hash_unavailable",
            )
            return (promoted, blocked)
        if approved_candidate is not None and source_hash != approved_candidate:
            # The branch moved after the approval gate read it. Publish only
            # what was approved; the next tick asks for a new decision.
            logger.warning(
                "wap_promotion_approved_candidate_changed",
                run_id=run.run_id,
                branch_name=branch_name,
            )
            return (promoted, blocked + 1)
        try:
            expected_hash, source_hash, rebases = _publication_base(
                catalog,
                branch_name,
                target_ref,
                logical_run_id,
                prior_report or {},
                source_hash=source_hash,
                target_hash=target_hash_before,
            )
        except Exception:
            logger.warning("wap_promotion_rebase_failed", branch_name=branch_name, exc_info=True)
            write_wap_report(
                logical_run_id,
                status="promotion_pending",
                failure_reason="catalog_hash_unavailable",
            )
            return (promoted, blocked)
        if not expected_hash or target_hash_before != expected_hash:
            write_wap_report(
                logical_run_id,
                status="promotion_blocked",
                failure_reason="target_hash_drift",
                review_required=False,
                review_message=None,
            )
            return (promoted, blocked + 1)
        if (prior_report or {}).get("context", {}).get("require_candidate_bound_checks"):
            checks = _quality_check_records(instance, run.run_id)
            reason = None
            if not checks or any(
                not check.get("candidate", {}).get("hash")
                or not check.get("candidate", {}).get("ref")
                for check in checks
            ):
                reason = "audit_candidate_binding_missing"
            elif any(
                check["candidate"] != {"ref": branch_name, "hash": source_hash} for check in checks
            ):
                reason = "audit_candidate_changed"
            if reason:
                write_wap_report(
                    logical_run_id,
                    status="promotion_blocked",
                    branch=branch_name,
                    source_hash=source_hash,
                    failure_reason=reason,
                )
                return (promoted, blocked + 1)
        # Persist intent before crossing the catalog boundary.  This is a
        # retry record, not a terminal promotion marker.
        if not write_wap_report(
            logical_run_id,
            expected_version=(prior_report or {}).get("version", 0),
            status="promotion_pending",
            merge_state="merge_started",
            branch=branch_name,
            source_hash=source_hash,
            target_branch=target_ref,
            target_hash_before=target_hash_before,
            publication_method="ref_fast_forward",
            publication_reason=merge_message,
            **({"rebases": rebases} if rebases else {}),
        ):
            logger.warning("wap_promotion_outbox_write_failed", run_id=run.run_id)
            return (promoted, blocked)
        try:
            merged = catalog.merge_branch(
                source=branch_name,
                target=target_ref,
                message=merge_message,
                expected_target_hash=expected_hash,
                expected_source_hash=source_hash,
                commit_meta=_publication_commit_meta(run, logical_run_id),
            )
        except IndependentReviewRequired as exc:
            write_wap_report(
                logical_run_id,
                status="promotion_blocked",
                merge_state="review_required",
                branch=branch_name,
                failure_reason="independent_gold_review_required",
                review_required=True,
                review_message=str(exc),
            )
            blocked += 1
            return (promoted, blocked)
    if not merged:
        refusals = int((prior_report or {}).get("publication_refusals") or 0) + 1
        write_wap_report(
            logical_run_id,
            status="promotion_failed" if refusals >= PUBLICATION_ATTEMPTS else "promotion_pending",
            publication_refusals=refusals,
            merge_state="merge_failed",
            branch=branch_name,
            source_hash=source_hash,
            target_branch=target_ref,
            target_hash_before=target_hash_before,
            failure_reason="merge_branch_returned_false",
        )
        quality_decision_id, quality_metadata = _quality_evidence(
            run.run_id,
            instance,
            project_id=_project_id_for_run(run),
            attempt=_attempt_for_run(run),
            evidence_run_id=_logical_run_id(run),
        )
        _emit_wap_observation(
            run=run,
            status="failed",
            run_status="success",
            operation="promotion",
            catalog_ref=target_ref,
            source_hash=source_hash,
            target_hash=target_hash_before,
            merge_outcome="failed",
            quality_decision_id=quality_decision_id,
            metadata={
                **quality_metadata,
                "changed_content_keys": {"status": "unavailable"},
            },
        )
        logger.error(
            "wap_promotion_merge_failed",
            run_id=run.run_id,
            branch_name=branch_name,
        )
        return (promoted, blocked)
    return _finish_branch_promotion(
        run,
        instance,
        catalog,
        query_catalog_manager,
        branch_name,
        logical_run_id,
        prior_report,
        source_hash,
        target_hash_before,
        already_merged,
    )


def _finish_branch_promotion(
    run,
    instance,
    catalog,
    query_catalog_manager,
    branch_name,
    logical_run_id,
    prior_report,
    source_hash,
    target_hash_before,
    already_merged,
):
    promoted = blocked = 0

    target_ref = _publication_target(run)
    if already_merged and prior_report:
        target_hash_after = prior_report.get("target_hash_after")
    else:
        # Recording who published lands the target on a merge commit holding
        # exactly the source's content; name that commit when it is the one.
        current = _branch_hash(catalog, target_ref)
        published = _published_source(catalog, target_ref, current)
        target_hash_after = current if current and published == source_hash else source_hash
    # This acknowledged transition is what makes a subsequent sensor
    # evaluation replay evidence/cleanup rather than invoke merge again.
    if not already_merged and not write_wap_report(
        logical_run_id,
        status="promotion_pending",
        merge_state="merged",
        branch=branch_name,
        source_hash=source_hash,
        target_branch=target_ref,
        target_hash_before=target_hash_before,
        target_hash_after=target_hash_after,
    ):
        logger.warning("wap_promotion_merge_receipt_write_failed", run_id=run.run_id)
        return (promoted, blocked)
    receipt = {
        "branch": branch_name,
        "source_hash": source_hash,
        "target_branch": target_ref,
        "target_hash_before": target_hash_before,
        "target_hash_after": target_hash_after,
    }
    if not _rebind_published_views(
        query_catalog_manager, logical_run_id, branch_name, target_ref, prior_report, receipt
    ):
        logger.warning("wap_promotion_view_rebind_pending", run_id=run.run_id)
        return (promoted, blocked)
    source_deleted = bool(prior_report and prior_report.get("source_deleted"))
    if already_merged and not source_deleted:
        # A deleted ref is an idempotent cleanup success.  In particular,
        # do not turn a crash after cleanup into an endless retry because
        # providers correctly reject deletion of an absent branch.
        source_deleted = _branch_hash(catalog, branch_name) is None
    if not source_deleted:
        source_deleted = _cleanup_owned_wap_branch(
            catalog,
            branch_name,
            query_catalog_manager,
            expected_hash=source_hash,
        )
    if not source_deleted:
        write_wap_report(
            logical_run_id,
            status="promotion_pending",
            merge_state="merged",
            branch=branch_name,
            source_hash=source_hash,
            target_branch=target_ref,
            target_hash_before=target_hash_before,
            target_hash_after=target_hash_after,
            source_deleted=False,
        )
        logger.warning("wap_promotion_cleanup_pending", run_id=run.run_id, branch_name=branch_name)
        return (promoted, blocked)
    # Checkpoint cleanup independently of the terminal report.  A retry
    # after reconciliation or tag failure must not try to delete it again.
    if not write_wap_report(
        logical_run_id,
        status="promotion_pending",
        merge_state="merged",
        branch=branch_name,
        source_hash=source_hash,
        target_branch=target_ref,
        target_hash_before=target_hash_before,
        target_hash_after=target_hash_after,
        source_deleted=True,
    ):
        logger.warning("wap_promotion_cleanup_receipt_write_failed", run_id=run.run_id)
        return (promoted, blocked)
    if not _reconcile_promoted_wap_run(run, instance):
        # The data is already published. A store that is briefly unreachable
        # is worth a few more ticks; reconciliation that keeps failing must not
        # leave the run unsettled for good (its --wait, and every later run of
        # its assets queued behind it, would wait on it), so after
        # RECONCILIATION_ATTEMPTS the run settles with its evidence "unknown".
        failures = int((prior_report or {}).get("reconciliation_failures") or 0) + 1
        write_wap_report(logical_run_id, reconciliation_failures=failures)
        if failures < RECONCILIATION_ATTEMPTS:
            logger.warning("wap_promotion_reconciliation_pending", run_id=run.run_id)
            return (promoted, blocked)
        logger.warning(
            "wap_promotion_reconciliation_abandoned", run_id=run.run_id, attempts=failures
        )
    if _finalize_wap_promotion(
        run,
        instance,
        logical_run_id=logical_run_id,
        branch_name=branch_name,
        source_hash=source_hash,
        target_hash_before=target_hash_before,
        target_hash_after=target_hash_after,
        source_deleted=source_deleted,
        target_catalog_ref=target_ref,
    ):
        promoted += 1
        logger.info(
            "wap_branch_promoted",
            run_id=run.run_id,
            branch_name=branch_name,
        )
    return promoted, blocked
