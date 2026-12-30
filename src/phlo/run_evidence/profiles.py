"""Neutral run-evidence profile composition (ADR 0048, Plan 007).

Providers contribute declarative evidence requirements through the
``evidence_profile_contribution`` capability family. Composition is
deterministic and versioned: it compares the ADR-frozen required
contribution set with what is actually registered, rejects duplicates,
conflicts, and dependency cycles, and produces a canonical digest. A
missing required contribution yields an unavailable/incomplete profile,
never an empty or partially healthy one.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from phlo.capabilities.resolver import list_capabilities
from phlo.run_evidence.contracts import CANONICAL_STAGES as CANONICAL_STAGES
from phlo.run_evidence.contracts import (
    EvidenceProfileContribution,
)
from phlo.run_evidence.contracts import (
    EvidenceProfileContributionProvider as EvidenceProfileContributionProvider,
)
from phlo.run_evidence.reconciliation import (
    RequiredEvidenceProfile,
    RequiredEvidenceRecord,
    RequiredEvidenceStage,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

PROFILE_SCHEMA_VERSION = "1"


@dataclass(frozen=True, slots=True)
class RequiredEvidenceContributorSet:
    """The ADR-frozen required contribution set for one profile."""

    profile_id: str
    profile_version: str
    required_contribution_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ComposedEvidenceProfile:
    """Deterministic composition result for one profile."""

    profile: RequiredEvidenceProfile
    required_contribution_ids: tuple[str, ...]
    discovered_contribution_ids: tuple[str, ...]
    missing_contribution_ids: tuple[str, ...]
    digest: str
    conflicts: tuple[str, ...] = ()
    available: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "profile_id": self.profile.profile_id,
            "profile_version": self.profile.version,
            "available": self.available,
            "required_contribution_ids": list(self.required_contribution_ids),
            "discovered_contribution_ids": list(self.discovered_contribution_ids),
            "missing_contribution_ids": list(self.missing_contribution_ids),
            "conflicts": list(self.conflicts),
            "digest": self.digest,
        }


class EvidenceProfileCompositionError(RuntimeError):
    """Stable, named composition failure."""

    def __init__(self, code: str, identifiers: Iterable[str] = ()) -> None:
        self.code = code
        self.identifiers = tuple(identifiers)
        super().__init__(f"{code}: {', '.join(identifiers)}")


def _canonical_profile_dict(profile: RequiredEvidenceProfile) -> dict[str, Any]:
    return {
        "profile_id": profile.profile_id,
        "version": profile.version,
        "pipeline_name": profile.pipeline_name,
        "provider": profile.provider,
        "stages": [
            {
                "stage_type": stage.stage_type,
                "provider": stage.provider,
                "required_event_types": list(stage.required_event_types),
                "required_status": stage.required_status,
                "allowed_statuses": list(stage.allowed_statuses),
                "allow_no_data": stage.allow_no_data,
            }
            for stage in profile.stages
        ],
        "run_terminal_event_types": list(profile.run_terminal_event_types),
        "required_run_fields": list(profile.required_run_fields),
        "required_records": [
            {
                "family": record.family,
                "minimum": record.minimum,
                "required_status": record.required_status,
            }
            for record in profile.required_records
        ],
    }


def _digest(
    profile: RequiredEvidenceProfile,
    required: tuple[str, ...],
    discovered: tuple[str, ...],
) -> str:
    payload = {
        "schema_version": PROFILE_SCHEMA_VERSION,
        "profile": _canonical_profile_dict(profile),
        "required_contribution_ids": list(required),
        "discovered_contribution_ids": list(discovered),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def compose_evidence_profile(
    profile_id: str,
    profile_version: str,
    required_contribution_ids: Iterable[str],
    contributions: Iterable[EvidenceProfileContribution],
) -> ComposedEvidenceProfile:
    """Compose one deterministic evidence profile from neutral contributions.

    Steps (ADR 0048 §2): exact profile/version match only; root-set comparison
    before dependencies; dependency presence; cycle rejection; canonical union
    of requirements; conflict rejection; canonical digest.
    """
    required = tuple(sorted(set(required_contribution_ids)))
    if not all(required):
        raise EvidenceProfileCompositionError("blank_contribution_id", required)

    by_id = _matching_contributions(profile_id, profile_version, contributions)

    discovered = tuple(sorted(by_id))
    missing = tuple(sorted(set(required) - set(by_id)))
    if missing:
        unavailable_profile = RequiredEvidenceProfile(
            profile_id=profile_id, version=profile_version
        )
        return ComposedEvidenceProfile(
            profile=unavailable_profile,
            required_contribution_ids=required,
            discovered_contribution_ids=discovered,
            missing_contribution_ids=missing,
            digest=_digest(unavailable_profile, required, discovered),
            available=False,
        )

    selected = _required_closure(required, by_id)
    _validate_contribution_dependencies(selected)
    stages, records, run_fields, requires_terminal = _collect_profile_requirements(selected)

    profile = RequiredEvidenceProfile(
        profile_id=profile_id,
        version=profile_version,
        stages=tuple(sorted(stages.values(), key=lambda s: (s.stage_type, s.provider or ""))),
        required_run_fields=tuple(sorted(run_fields)),
        required_records=tuple(sorted(records.values(), key=lambda r: r.family)),
        run_terminal_event_types=("run.terminal",) if requires_terminal else (),
    )
    return ComposedEvidenceProfile(
        profile=profile,
        required_contribution_ids=required,
        discovered_contribution_ids=discovered,
        missing_contribution_ids=(),
        digest=_digest(profile, required, discovered),
    )


def _matching_contributions(
    profile_id: str,
    profile_version: str,
    contributions: Iterable[EvidenceProfileContribution],
) -> dict[str, EvidenceProfileContribution]:
    by_id: dict[str, EvidenceProfileContribution] = {}
    for contribution in contributions:
        if not isinstance(contribution, EvidenceProfileContribution):
            raise EvidenceProfileCompositionError("invalid_contribution")
        if contribution.contribution_id in by_id:
            raise EvidenceProfileCompositionError(
                "duplicate_contribution", (contribution.contribution_id,)
            )
        if (
            contribution.profile_id == profile_id
            and contribution.profile_version == profile_version
        ):
            by_id[contribution.contribution_id] = contribution
    return by_id


def _required_closure(
    required: tuple[str, ...],
    by_id: dict[str, EvidenceProfileContribution],
) -> dict[str, EvidenceProfileContribution]:
    """Return the root contributions and everything they declare they need.

    A contribution that no root reaches is discovered but adds no requirement:
    an installed provider the run did not use must not demand evidence the run
    will never produce. Dependencies that are not registered stay named so the
    dependency check reports them.
    """
    selected: dict[str, EvidenceProfileContribution] = {}
    pending = list(required)
    while pending:
        contribution_id = pending.pop()
        if contribution_id in selected or contribution_id not in by_id:
            continue
        contribution = by_id[contribution_id]
        selected[contribution_id] = contribution
        pending.extend(contribution.requires_contributions)
    return selected


def run_contribution_ids(
    profile_id: str,
    profile_version: str,
    contributions: Iterable[EvidenceProfileContribution],
    *,
    required_providers: Iterable[str],
    used_providers: Iterable[str] | None,
) -> tuple[str, ...]:
    """Return the contributions one run's evidence must satisfy.

    A run is held to the contributions of the providers it used, and no others:
    an ingestion-only run cannot produce transform evidence. Every provider
    contributes under its own name (``EvidenceProfileContribution.provider``),
    so nothing here names one.

    ``required_providers`` are providers the run used by construction (the
    orchestrator that observed it, the catalogue that published it). One
    without a contribution is named as a ``<provider>.<profile>`` placeholder,
    so the profile is unavailable rather than silently healthy.
    ``used_providers`` are the providers the run's assets declared or its
    stored evidence shows; those add their contributions when installed.
    ``None`` means the run's providers could not be read, which fails closed:
    every discovered contribution for the profile is required.
    """
    matching = [
        contribution
        for contribution in contributions
        if contribution.profile_id == profile_id and contribution.profile_version == profile_version
    ]

    def ids_for(provider: str) -> list[str]:
        return sorted(c.contribution_id for c in matching if c.provider == provider)

    selected: set[str] = set()
    for provider in required_providers:
        selected.update(ids_for(provider) or [f"{provider}.{profile_id}"])
    if used_providers is None:
        selected.update(c.contribution_id for c in matching)
    else:
        for provider in used_providers:
            selected.update(ids_for(provider))
    return tuple(sorted(selected))


def _validate_contribution_dependencies(
    contributions: dict[str, EvidenceProfileContribution],
) -> None:
    for contribution in contributions.values():
        for dependency in contribution.requires_contributions:
            if dependency not in contributions:
                raise EvidenceProfileCompositionError(
                    "missing_dependency", (contribution.contribution_id, dependency)
                )

    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(contribution_id: str) -> None:
        if contribution_id in visited:
            return
        if contribution_id in visiting:
            raise EvidenceProfileCompositionError("dependency_cycle", (contribution_id,))
        visiting.add(contribution_id)
        for dependency in contributions[contribution_id].requires_contributions:
            visit(dependency)
        visiting.remove(contribution_id)
        visited.add(contribution_id)

    for contribution_id in contributions:
        visit(contribution_id)


def _collect_profile_requirements(
    contributions: dict[str, EvidenceProfileContribution],
) -> tuple[
    dict[tuple[str, str | None], RequiredEvidenceStage],
    dict[str, RequiredEvidenceRecord],
    set[str],
    bool,
]:
    stages: dict[tuple[str, str | None], RequiredEvidenceStage] = {}
    records: dict[str, RequiredEvidenceRecord] = {}
    run_fields: set[str] = set()
    requires_terminal = False
    conflicts: list[str] = []
    for contribution in contributions.values():
        requires_terminal |= contribution.requires_terminal_event
        for stage in contribution.stages:
            key = (stage.stage_type, stage.provider)
            existing = stages.get(key)
            if existing is not None and existing != stage:
                conflicts.append(
                    f"{contribution.contribution_id}:{stage.stage_type} conflicts with existing"
                )
            stages[key] = stage
        for record in contribution.required_records:
            existing = records.get(record.family)
            if existing is not None and existing != record:
                conflicts.append(f"{contribution.contribution_id}:{record.family} conflicts")
            records[record.family] = record
        run_fields.update(contribution.required_run_fields)
    if conflicts:
        raise EvidenceProfileCompositionError("conflicting_requirements", conflicts)
    return stages, records, run_fields, requires_terminal


def resolve_composed_evidence_profile(
    profile_id: str,
    profile_version: str,
    required_contribution_ids: Iterable[str],
) -> ComposedEvidenceProfile:
    """Resolve a composed profile from the capability registry.

    Reports an unavailable profile (never an empty healthy one) when a
    required selection has no contributions.
    """
    return compose_evidence_profile(
        profile_id, profile_version, required_contribution_ids, discover_evidence_contributions()
    )


def discover_evidence_contributions() -> list[EvidenceProfileContribution]:
    """Return every evidence profile contribution the installed providers register."""
    from phlo.application.discovery import discover_capabilities
    from phlo.capabilities.resolver import resolve_capability

    discover_capabilities()
    contributions: list[EvidenceProfileContribution] = []
    for contribution_id in list_capabilities("evidence_profile_contribution") or []:
        resolution = resolve_capability("evidence_profile_contribution", contribution_id)
        if resolution is None:
            continue
        provider = resolution.provider
        if isinstance(provider, EvidenceProfileContribution):
            contributions.append(provider)
        elif hasattr(provider, "contribution"):
            contribution = provider.contribution
            if isinstance(contribution, EvidenceProfileContribution):
                contributions.append(contribution)
    return contributions
