"""Provider-neutral models for durable pipeline run evidence.

Versioned dataclasses for runs, events, stages, resources, lineage edges,
quality results, catalogue changes, and artifacts. Every record carries
project/run/attempt identity plus a validated resource_ref, and __post_init__
rejects non-positive attempt numbers.
Data-model core of phlo.run_evidence, imported by its hooks, reconciliation, and
store modules; derives ResourceRef from phlo.capabilities.interfaces.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, TypedDict

from phlo.capabilities.interfaces import ResourceRef  # noqa: TC001  # reason: re-exported for callers

RUN_EVIDENCE_SCHEMA_VERSION = 5


class RunStatus(StrEnum):
    """Canonical lifecycle vocabulary shared by runs, stages and observations."""

    UNKNOWN = "unknown"
    OBSERVED = "observed"
    UNSUPPORTED = "unsupported"
    INCOMPLETE = "incomplete"
    QUEUED = "queued"
    NOT_STARTED = "not_started"
    STARTING = "starting"
    STARTED = "started"
    START = "start"
    RUNNING = "running"
    CANCELING = "canceling"
    SUCCESS = "success"
    FAILED = "failed"
    ERROR = "error"
    CANCELLED = "cancelled"
    SKIPPED = "skipped"
    NO_DATA = "no_data"
    ABANDONED = "abandoned"

    @classmethod
    def parse(cls, value: str) -> RunStatus:
        """Normalize documented provider aliases, rejecting other stored statuses."""
        if not isinstance(value, str):
            raise ValueError("run status must be a string")
        normalized = value.strip().lower()
        return cls(
            {"canceled": "cancelled", "failure": "failed", "succeeded": "success"}.get(
                normalized, normalized
            )
        )


def _now() -> datetime:
    return datetime.now(UTC)


def _positive_attempt(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError("attempt must be a positive integer")
    return value


class StagedObject(TypedDict, total=False):
    """Redacted staged-object inventory item; it never contains row values."""

    identity: str
    checksum: str
    byte_count: int
    record_count: int | None


class EvidenceCompleteness(StrEnum):
    """Evidence availability, kept separate from the run outcome."""

    COMPLETE = "complete"
    INCOMPLETE = "incomplete"
    MISSING = "missing"
    EXPIRED = "expired"
    REDACTED = "redacted"


@dataclass(frozen=True, slots=True)
class PipelineRun:
    """Authoritative project-scoped record for one pipeline execution."""

    project_id: str
    run_id: str
    pipeline_name: str | None = None
    provider_run_id: str | None = None
    trigger: str | None = None
    initiator: str | None = None
    effective_identity: str | None = None
    partition_key: str | None = None
    code_version: str | None = None
    config_version: str | None = None
    attempt: int = 1
    trace_id: str | None = None
    status: RunStatus | str = RunStatus.RUNNING
    started_at: datetime | None = field(default_factory=_now)
    finished_at: datetime | None = None
    failure_summary: str | None = None
    evidence_completeness: EvidenceCompleteness = EvidenceCompleteness.INCOMPLETE

    def __post_init__(self) -> None:
        object.__setattr__(self, "attempt", _positive_attempt(self.attempt))
        object.__setattr__(self, "status", RunStatus.parse(self.status))


@dataclass(frozen=True, slots=True)
class RunEvent:
    """Immutable lifecycle event with producer-scoped idempotency identity."""

    project_id: str
    run_id: str
    event_id: str
    event_type: str
    producer: str
    payload: dict[str, Any]
    stage_id: str | None = None
    schema_version: str = "1.0"
    observed_at: datetime = field(default_factory=_now)
    sequence: int | None = None
    attempt: int = 1
    resource_ref: ResourceRef | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "attempt", _positive_attempt(self.attempt))
        _validate_resource_ref(self.resource_ref, self.project_id)


@dataclass(frozen=True, slots=True)
class RunStage:
    """Observed lifecycle stage within a pipeline run."""

    project_id: str
    run_id: str
    stage_id: str
    stage_type: str = "unknown"
    provider: str | None = None
    tool: str | None = None
    asset: str | None = None
    attempt: int = 1
    status: RunStatus | str = RunStatus.UNKNOWN
    started_at: datetime | None = None
    finished_at: datetime | None = None
    metrics: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    resource_ref: ResourceRef | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "attempt", _positive_attempt(self.attempt))
        object.__setattr__(self, "status", RunStatus.parse(self.status))
        _validate_resource_ref(self.resource_ref, self.project_id)


@dataclass(frozen=True, slots=True)
class RunResource:
    """Input, staged, or output resource observed by a run."""

    project_id: str
    run_id: str
    resource_id: str
    resource_kind: str = "unknown"
    role: str = "unknown"
    normalized_identity: str | None = None
    uri: str | None = None
    table_name: str | None = None
    catalog: str | None = None
    ref_name: str | None = None
    schema_hash: str | None = None
    watermark: str | None = None
    record_count: int | None = None
    byte_count: int | None = None
    staged_objects: list[str | StagedObject] = field(default_factory=list)
    snapshot_before: str | None = None
    snapshot_after: str | None = None
    attempt: int = 1
    schema_hash_before: str | None = None
    schema_hash_after: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    resource_ref: ResourceRef | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "attempt", _positive_attempt(self.attempt))
        _validate_resource_ref(self.resource_ref, self.project_id)
        for item in self.staged_objects:
            if isinstance(item, str):
                continue
            if not isinstance(item, dict) or not isinstance(item.get("identity"), str):
                raise ValueError("staged_objects entries require a stable identity")


@dataclass(frozen=True, slots=True)
class RunLineageEdge:
    """Historical lineage edge observed or declared for one run."""

    project_id: str
    run_id: str
    source: str
    target: str
    lineage_edge_id: str
    column_mapping: dict[str, Any] = field(default_factory=dict)
    origin: str = "observed"
    derivation: str = "exact"
    confidence: float | None = None
    attempt: int = 1
    source_resource_ref: ResourceRef | None = None
    target_resource_ref: ResourceRef | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "attempt", _positive_attempt(self.attempt))
        _validate_resource_ref(self.source_resource_ref, self.project_id)
        _validate_resource_ref(self.target_resource_ref, self.project_id)


@dataclass(frozen=True, slots=True)
class RunQualityResult:
    """One quality result correlated to its run and optional stage."""

    project_id: str
    run_id: str
    quality_result_id: str
    check_id: str
    asset: str | None = None
    stage_id: str | None = None
    severity: str | None = None
    blocking: bool = False
    passed: bool = False
    evaluated_count: int | None = None
    failed_count: int | None = None
    failure_artifact_id: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    attempt: int = 1
    resource_ref: ResourceRef | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "attempt", _positive_attempt(self.attempt))
        _validate_resource_ref(self.resource_ref, self.project_id)


MERGE_OUTCOMES = frozenset({"merged", "failed", "conflict", "skipped", "cancelled"})
_MERGE_OUTCOME_ALIASES = {"promoted": "merged", "canceled": "cancelled"}


def canonical_merge_outcome(value: str | None) -> str | None:
    """Map a publisher's detailed outcome onto the stored merge-outcome vocabulary.

    Publishers record why nothing merged (``rejected_quality``,
    ``skipped_quality_evidence_unavailable``) and that text is kept in the store
    for reports. Readers that need the merge result use this mapping; outcomes
    that are not about a merge (``deleted``) map to None.
    """
    if value is None:
        return None
    text = value.strip().lower()
    text = _MERGE_OUTCOME_ALIASES.get(text, text)
    if text in MERGE_OUTCOMES:
        return text
    if text.startswith(("skipped_", "rejected_")):
        return "skipped"
    return None


@dataclass(frozen=True, slots=True)
class RunCatalogChange:
    """Catalog/WAP change associated with a run."""

    project_id: str
    run_id: str
    catalog_change_id: str
    operation: str
    catalog_ref: str | None = None
    content_key: str | None = None
    source_hash: str | None = None
    target_hash: str | None = None
    commit_hash: str | None = None
    commit_message: str | None = None
    merge_outcome: str | None = None
    snapshot_before: str | None = None
    snapshot_after: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    attempt: int = 1
    quality_decision_id: str | None = None
    resource_ref: ResourceRef | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "attempt", _positive_attempt(self.attempt))
        _validate_resource_ref(self.resource_ref, self.project_id)


@dataclass(frozen=True, slots=True)
class RunArtifact:
    """Durable identity for an artifact even after its content expires."""

    project_id: str
    run_id: str
    artifact_id: str
    artifact_kind: str
    uri: str | None = None
    content_type: str | None = None
    checksum: str | None = None
    retention_class: str | None = None
    expires_at: datetime | None = None
    legal_hold: bool = False
    status: EvidenceCompleteness = EvidenceCompleteness.COMPLETE
    attempt: int = 1
    resource_ref: ResourceRef | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "attempt", _positive_attempt(self.attempt))
        _validate_resource_ref(self.resource_ref, self.project_id)


def _validate_resource_ref(value: ResourceRef | None, project_id: str) -> None:
    """Keep report authorization identities project-scoped and serializable."""
    if value is None:
        return
    if not value.resource_type.strip() or not value.resource_id.strip():
        raise ValueError("resource_ref requires non-empty resource_type and resource_id")
    if value.tenant != project_id:
        raise ValueError("resource_ref tenant must match the evidence project_id")
