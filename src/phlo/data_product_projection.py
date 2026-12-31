"""Canonical data product projection runtime shared by CLI, Governance, and API.

Every non-UI surface returns the same data product facts by consuming one projection built here, over
the neutral :mod:`phlo.data_product` core. The module binds a project to its
capabilities -- the durable state store, the governance-surface declarations,
and every registered ``data_product_evidence`` provider -- and exposes one
:class:`DataProductAuthority` whose ``projection`` read model and CAS transitions
are the only facts CLI, Governance, and phlo-api return.

No surface re-derives identity, controls, readiness, or publication state:
surfaces call :meth:`DataProductAuthority.projection` and render. Provider
evidence crosses only the neutral ``data_product_evidence`` capability interface;
the blessed run-evidence profile (``"blessed"``) is the named first
contributor, and any other profile maps through its provider's declared
compatibility mapping before it is served here.
"""

from __future__ import annotations

import hashlib
from collections.abc import Collection, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

from phlo.capabilities.authentication import NO_AUTH_EMAIL, NO_AUTH_USER
from phlo.capabilities.registry import get_capability_registry
from phlo.capabilities.runtime import configured_project_id
from phlo.config.env import resolve_project_root
from phlo.config.project import load_project_model
from phlo.data_product.evidence import EvidenceRecord
from phlo.data_product.models import (
    REVIEW_STATE_OPEN,
    DataProductStateRecord,
    TransitionOutcome,
    TransitionRequest,
    TransitionStatus,
    candidate_product_id,
    data_product_table_id,
    is_candidate_product_id,
)
from phlo.data_product.policy import (
    DataProductPolicy,
    EvidenceCondition,
    PolicyRule,
    PolicyVerdict,
    TransitionPolicy,
)
from phlo.data_product.service import DataProductService, StaticPolicySource
from phlo.data_product.store import DataProductStateStore
from phlo.data_product_state import resolve_data_product_state_store
from phlo.governance.surface import GovernanceSurface, GovernedTable, build_governance_surface
from phlo.logging import get_bound_correlation_context, get_logger
from phlo.run_evidence.emit import emit_observation
from phlo.run_evidence.report import RunReportNotFound, RunReportStore, build_run_report
from phlo.run_evidence.store import shared_run_evidence_store

logger = get_logger(__name__)

BLESSED_EVIDENCE_PROFILE = "blessed"
"""Named first contributor for run-evidence profiles."""

DEFAULT_POLICY_VERSION = "governance-surface-v1"
"""Policy version stamped on records transitioned under the default policy."""

EVIDENCE_KIND_DECLARATIONS = "governance_surface"
EVIDENCE_KIND_OWNERSHIP = "ownership"
EVIDENCE_KIND_CLASSIFICATION = "classification"
EVIDENCE_KIND_QUALITY = "quality_checks"

DECLARATION_EVIDENCE_KINDS = (
    EVIDENCE_KIND_CLASSIFICATION,
    EVIDENCE_KIND_DECLARATIONS,
    EVIDENCE_KIND_OWNERSHIP,
)

CONTROL_DECLARATIONS = "governance_declarations_present"
CONTROL_OWNER = "owner_recorded"
CONTROL_CLASSIFICATION = "classification_declared"
CONTROL_QUALITY = "quality_checks_passed"

_TRANSITION_BLOCKING_ACTIONS = frozenset({"promote", "publish"})


def default_project_policy() -> DataProductPolicy:
    """Return the default project policy derived from phlo declarations.

    The controls require declarations present
    (``@phlo.contract``/``@phlo.publish``/``@phlo.access``), a recorded owner,
    a declared classification, and passing quality checks -- as blocker rules
    over the evidence kinds the governance surface and ``data_product_evidence``
    providers serve. ``claim``/``review``/``retire`` carry no controls, so a
    data product can always be retired.
    """
    return DataProductPolicy(
        policy_version=DEFAULT_POLICY_VERSION,
        rules=(
            PolicyRule(
                control=CONTROL_DECLARATIONS,
                evidence_kind=EVIDENCE_KIND_DECLARATIONS,
                condition=EvidenceCondition(field="declared", operator="true"),
                severity="blocker",
                message="It needs @phlo.contract, @phlo.publish and @phlo.access in the project.",
                applies_to=_TRANSITION_BLOCKING_ACTIONS,
            ),
            PolicyRule(
                control=CONTROL_OWNER,
                evidence_kind=EVIDENCE_KIND_OWNERSHIP,
                condition=EvidenceCondition(field="owner", operator="ne", value=None),
                severity="blocker",
                message="It has no owner.",
                applies_to=_TRANSITION_BLOCKING_ACTIONS,
            ),
            PolicyRule(
                control=CONTROL_CLASSIFICATION,
                evidence_kind=EVIDENCE_KIND_CLASSIFICATION,
                condition=EvidenceCondition(field="declared", operator="true"),
                severity="blocker",
                message="Nothing says how sensitive its data is.",
                applies_to=_TRANSITION_BLOCKING_ACTIONS,
            ),
            PolicyRule(
                control=CONTROL_QUALITY,
                evidence_kind=EVIDENCE_KIND_QUALITY,
                condition=EvidenceCondition(field="passed", operator="true"),
                severity="blocker",
                message="Every check that can stop a load has to pass first.",
                applies_to=_TRANSITION_BLOCKING_ACTIONS,
            ),
        ),
        transitions=(
            TransitionPolicy(
                action="promote",
                required_evidence=(*DECLARATION_EVIDENCE_KINDS, EVIDENCE_KIND_QUALITY),
            ),
            TransitionPolicy(
                action="publish",
                required_evidence=(*DECLARATION_EVIDENCE_KINDS, EVIDENCE_KIND_QUALITY),
            ),
        ),
    )


class GovernanceSurfaceEvidenceSource:
    """Evidence source over the governance surface (core, provider-free).

    Serves declaration, ownership, and classification evidence for one table.
    Ownership and classification records are always present (carrying their
    value) so a missing owner or classification is a *failed* control rather
    than missing evidence; quality evidence is left to executors and never
    invented here.
    """

    def __init__(self, surface: GovernanceSurface) -> None:
        self._surface = surface

    def table(self, table_id: str) -> GovernedTable | None:
        """Return the governed row of one table, by its name or its asset's, or None."""
        return self._surface.find(table_id)

    def evidence(self, subject: str, kinds: Collection[str]) -> tuple[EvidenceRecord, ...]:
        if EVIDENCE_KIND_QUALITY in kinds:
            # Quality results are executor-produced; the surface never claims them.
            kinds = [kind for kind in kinds if kind != EVIDENCE_KIND_QUALITY]
        table = self.table(subject)
        if table is None or not kinds:
            return ()
        records: list[EvidenceRecord] = []
        for kind in kinds:
            if kind == EVIDENCE_KIND_DECLARATIONS:
                records.append(
                    EvidenceRecord(
                        kind=kind,
                        subject=subject,
                        payload={"declared": True, "published": table.published},
                        source="governance surface",
                    )
                )
            elif kind == EVIDENCE_KIND_OWNERSHIP:
                records.append(
                    EvidenceRecord(
                        kind=kind,
                        subject=subject,
                        payload={"owner": table.owner},
                        source="governance surface",
                    )
                )
            elif kind == EVIDENCE_KIND_CLASSIFICATION:
                records.append(
                    EvidenceRecord(
                        kind=kind,
                        subject=subject,
                        payload={
                            "declared": bool(table.classifications) or table.pii,
                            "classifications": list(table.classifications),
                        },
                        source="governance surface",
                    )
                )
        return tuple(records)


class CapabilityEvidenceSource:
    """Evidence source merging every registered ``data_product_evidence`` provider.

    Providers cross the neutral interface only: each registered spec's
    provider must expose ``evidence(subject, kinds)``. A provider that
    returns nothing for a kind is treated the same as missing evidence.
    """

    def evidence(self, subject: str, kinds: Collection[str]) -> tuple[EvidenceRecord, ...]:
        from phlo.capabilities.registry import get_capability_registry

        records: list[EvidenceRecord] = []
        for spec in get_capability_registry().list("data_product_evidence"):
            provider = spec.provider
            evidence = provider.evidence(subject, kinds)
            records.extend(evidence)
        return tuple(records)


class RunReportQualityEvidenceSource:
    """Read declared checks from exactly one durable project/run/attempt.

    Callers bind each table to its required (asset, check) identities. There
    is no latest-run fallback or inference from a materialized table. Missing
    checks block readiness, including a run that only completed some checks.
    This source can be injected into the authority or registered through the
    existing ``data_product_evidence`` capability.
    """

    def __init__(
        self,
        store: RunReportStore,
        *,
        project_id: str,
        run_id: str,
        attempt: int,
        checks_by_table: Mapping[str, Collection[tuple[str, str]]],
    ) -> None:
        self._store = store
        self._project_id = project_id
        self._run_id = run_id
        self._attempt = attempt
        self._checks_by_table = checks_by_table

    def evidence(self, subject: str, kinds: Collection[str]) -> tuple[EvidenceRecord, ...]:
        expected = set(self._checks_by_table.get(subject, ()))
        if EVIDENCE_KIND_QUALITY not in kinds or not expected:
            return ()
        try:
            report = build_run_report(self._store, self._project_id, self._run_id, self._attempt)
        except RunReportNotFound:
            return ()
        results = {
            (item.asset, item.check_id): item.passed
            for item in report.quality
            if (item.asset, item.check_id) in expected
        }
        return (
            EvidenceRecord(
                kind=EVIDENCE_KIND_QUALITY,
                subject=subject,
                status="present" if expected == results.keys() else "missing",
                payload={
                    "passed": expected == results.keys() and all(results.values()),
                    "project_id": self._project_id,
                    "run_id": self._run_id,
                    "attempt": self._attempt,
                },
                source="durable run report",
            ),
        )


def latest_quality_evidence(
    store: Any, project_id: str, subject: str, *, source: str
) -> tuple[EvidenceRecord, ...]:
    """Say whether the checks of a table's latest run passed.

    ``store`` is a run evidence store, and ``subject`` a table or the key of the
    asset that writes it. A check that only warns does not count against the
    table. A latest run without checks gives no evidence, so a load that failed
    before its checks cannot lean on an older run's result. A table that several
    assets write needs checks from the latest run of each.
    """
    records = [
        _latest_quality(store, project_id, subject, names, source=source)
        for names in get_capability_registry().table_writers().filed_under(subject)
    ]
    found = tuple(record for record in records if record is not None)
    return found if len(found) == len(records) else ()


def _latest_quality(
    store: Any, project_id: str, subject: str, names: tuple[str, ...], *, source: str
) -> EvidenceRecord | None:
    latest = store.latest_run_of_table(project_id, names)
    if latest is None:
        return None
    run_id, attempt = latest
    results = [
        item
        for item in store.list_quality_results(project_id, run_id, attempt=attempt)
        if item["asset"] in names
    ]
    if not results:
        return None
    return EvidenceRecord(
        kind=EVIDENCE_KIND_QUALITY,
        subject=subject,
        payload={
            "passed": all(item["passed"] or not _can_stop_a_load(item) for item in results),
            "checks": len(results),
            "project_id": project_id,
            "run_id": run_id,
            "attempt": attempt,
        },
        source=source,
    )


def _can_stop_a_load(result: Mapping[str, Any]) -> bool:
    if result["severity"]:
        return bool(result["blocking"])
    # A check that names no severity says in its details whether it only warns.
    return bool((result["metadata"] or {}).get("blocking", True))


class LatestRunQualityEvidenceSource:
    """The checks of each table's latest run, from the project's run evidence."""

    def evidence(self, subject: str, kinds: Collection[str]) -> tuple[EvidenceRecord, ...]:
        project_id = configured_project_id()
        if EVIDENCE_KIND_QUALITY not in kinds or not project_id:
            return ()
        try:
            store = shared_run_evidence_store()
        except RuntimeError as exc:
            # No evidence blocks the step, so the reason has to be in the log.
            logger.warning(
                "data_product_quality_evidence_unavailable", table=subject, error=str(exc)
            )
            return ()
        return latest_quality_evidence(store, project_id, subject, source="run evidence")


class CompositeEvidenceSource:
    """Evidence source concatenating several sources in fixed order."""

    def __init__(self, *sources: Any) -> None:
        self._sources = sources

    def evidence(self, subject: str, kinds: Collection[str]) -> tuple[EvidenceRecord, ...]:
        records: list[EvidenceRecord] = []
        for source in self._sources:
            records.extend(source.evidence(subject, kinds))
        return tuple(records)


class DataProductAuthority:
    """One authority per project: canonical projection, readiness, transitions.

    Wraps the neutral :class:`phlo.data_product.service.DataProductService` bound to
    the project's durable store, governance-surface evidence, and project
    policy. All surfaces share one instance shape; nothing here is
    surface-specific.
    """

    def __init__(
        self,
        *,
        service: DataProductService,
        surface: GovernanceSurface,
    ) -> None:
        self._service = service
        self._surface = surface

    @property
    def service(self) -> DataProductService:
        """The neutral core transition service."""
        return self._service

    @property
    def surface(self) -> GovernanceSurface:
        """The project governance surface feeding declaration evidence."""
        return self._surface

    def governed_table(self, table_id: str) -> GovernedTable | None:
        """Return the governed row of one table, by its name or its asset's, or None."""
        return self._surface.find(table_id)

    def canonical_id(self, product_id: str) -> str:
        """Return the ID under the name that the project's code declares the table with.

        The code may name the table or the asset that writes it, and so may whoever
        asks. Both have to reach the same record.
        """
        table = self.governed_table(data_product_table_id(product_id))
        if table is None:
            return product_id
        return (
            candidate_product_id(table.table)
            if is_candidate_product_id(product_id)
            else table.table
        )

    def record(self, product_id: str) -> DataProductStateRecord | None:
        """Return the durable record for one canonical product ID."""
        return self._service.record(self.canonical_id(product_id))

    def readiness(self, product_id: str, action: str | None = None) -> PolicyVerdict:
        """Evaluate the project policy for one data product's transition."""
        return self._service.readiness(self.canonical_id(product_id), action)

    def needs_someone_else(self, actor: str | None) -> bool:
        """Whether somebody else has to approve what this person puts up for review."""
        return self._service.needs_someone_else(actor)

    def why_not_approve(self, product_id: str, actor: str | None) -> str | None:
        """Return why this person may not approve a table that is up for review, or None."""
        return self._service.why_not_approve(self.canonical_id(product_id), actor)

    def allowed_transitions(self, product_id: str) -> tuple[str, ...]:
        """Return the state-machine actions available from the current state."""
        return self._service.allowed_transitions(self.canonical_id(product_id))

    def transition(self, request: TransitionRequest) -> TransitionOutcome:
        """Apply one authorized compare-and-set transition through core."""
        request = replace(request, resource_id=self.canonical_id(request.resource_id))
        outcome = self._service.transition(request)
        if request.action in {"publish", "retire"} and outcome.status is TransitionStatus.COMMITTED:
            correlation = get_bound_correlation_context()
            if correlation.project_id and correlation.run_id:
                emit_observation(
                    project_id=correlation.project_id,
                    run_id=correlation.run_id,
                    attempt=correlation.attempt,
                    observation_type="data_product_publication",
                    status="success",
                    producer="phlo.data_product",
                    asset_key=request.resource_id,
                    stage_id=hashlib.sha256(
                        f"{request.resource_id}:{request.action_id}".encode()
                    ).hexdigest()[:32],
                    metrics={
                        "product_id": request.resource_id,
                        "action": request.action,
                        "publication_state": outcome.after_state,
                    },
                    identity_parts=(request.resource_id, request.action_id),
                )
        return outcome

    def review_config(self) -> dict[str, Any]:
        """Return the review configuration held by the durable store."""
        getter = getattr(self._service.store, "review_config", None)
        if not callable(getter):
            return {}
        return dict(getter())

    def write_review_config(
        self,
        config: dict[str, Any],
        *,
        actor: str | None = None,
        scope: str | None = None,
    ) -> None:
        """Persist the review configuration through the durable store."""
        writer = getattr(self._service.store, "write_review_config", None)
        if not callable(writer):
            raise RuntimeError(
                "The resolved data product state store does not support review configuration writes."
            )
        writer(config=config, actor=actor, scope=scope)

    def projection(self, product_id: str, action: str | None = None) -> dict[str, Any]:
        """Return the canonical data product projection.

        This dict is the single source every surface serializes: CLI
        ``phlo products inspect --json`` emits it verbatim, the Observatory
        data product Profile embeds it as ``canonical``, and Governance rows
        render its controls and readiness. Field order is stable and the
        readiness reasons keep the evaluator's deterministic order.
        """
        product_id = self.canonical_id(product_id)
        is_candidate = is_candidate_product_id(product_id)
        table_id = data_product_table_id(product_id)
        record = self._service.record(product_id)
        verdict = self._service.readiness(product_id, action)
        table = self.governed_table(table_id)
        evidence = self._service_evidence(product_id, verdict)
        owner = _first_non_none(
            record.owner if record else None,
            table.owner if table else None,
        )
        review_state = record.current_state if record else None
        if is_candidate and review_state is None:
            review_state = REVIEW_STATE_OPEN
        return {
            "product_id": product_id,
            "table_id": table_id,
            "candidate": is_candidate,
            "owner": owner,
            "classifications": list(table.classifications) if table else [],
            "review_state": review_state,
            "publication_state": (
                record.publication_state if record is not None and not is_candidate else None
            ),
            "approval_state": record.approval_state if record else None,
            "policy_version": record.policy_version if record else None,
            "last_action_id": record.last_action_id if record else None,
            "declared": table is not None,
            "controls": [dict(control) for control in verdict.controls],
            "evidence": [
                {
                    "kind": item.kind,
                    "subject": item.subject,
                    "status": item.status,
                    "source": item.source,
                }
                for item in evidence
            ],
            "readiness": {
                "action": verdict.action,
                "ready": verdict.ready,
                "policy_version": verdict.policy_version,
                "reasons": list(verdict.reasons),
                "blockers": [finding.to_read_model() for finding in verdict.blockers],
                "warnings": [finding.to_read_model() for finding in verdict.warnings],
                "missing_evidence": [
                    missing.to_read_model() for missing in verdict.missing_evidence
                ],
            },
            "allowed_transitions": list(self._service.allowed_transitions(product_id)),
            "record": record.to_read_model() if record else None,
        }

    def _service_evidence(
        self, product_id: str, verdict: PolicyVerdict
    ) -> tuple[EvidenceRecord, ...]:
        # Re-serve the evidence the verdict consumed so projections can show
        # controls next to the evidence behind them.
        service = self._service
        kinds = service.required_evidence_kinds(product_id, verdict.action)
        return service.evidence(product_id, kinds)


def build_data_product_authority(
    project_root: str | None = None,
    *,
    store: DataProductStateStore | None = None,
    store_mode: str | None = None,
    evidence_source: Any | None = None,
    policy: DataProductPolicy | None = None,
    surface: GovernanceSurface | None = None,
) -> DataProductAuthority:
    """Bind one project to its canonical data product authority.

    Resolves the durable state store (durable by default, ``memory`` under
    ``PHLO_DATA_PRODUCT_STATE_STORE=memory`` or an explicit ``store_mode``), the
    governance surface, and the evidence source -- governance-surface
    declarations, the checks of each table's latest run, and every registered
    ``data_product_evidence`` provider -- unless the caller supplies one.
    """
    root = project_root or str(resolve_project_root())
    resolved_surface = surface if surface is not None else build_governance_surface()
    if store is None:
        store = resolve_data_product_state_store(root, mode=store_mode)
    if evidence_source is None:
        evidence_source = CompositeEvidenceSource(
            GovernanceSurfaceEvidenceSource(resolved_surface),
            LatestRunQualityEvidenceSource(),
            CapabilityEvidenceSource(),
        )
    policy_source = StaticPolicySource(policy or default_project_policy())
    service = DataProductService(
        store=store,
        evidence_source=evidence_source,
        policy_source=policy_source,
        may_approve=_someone_else if review_required(root) else None,
    )
    return DataProductAuthority(service=service, surface=resolved_surface)


# Who someone is without sign-in, in the API and on the command line.
_NOBODY = frozenset({None, NO_AUTH_USER, NO_AUTH_EMAIL, "anonymous", "local:root"})


def review_required(project_root: str | Path) -> bool:
    """Whether the project wants a second person before anything goes live."""
    return load_project_model(Path(project_root)).changes.review == "required"


def _someone_else(asked_by: str | None, actor: str | None) -> str | None:
    """Why this person may not approve what ``asked_by`` put up for review, or None."""
    if asked_by in _NOBODY:
        # Without sign-in everyone is the same person, so there is nobody else to wait for.
        return None
    if actor in _NOBODY:
        return f"{asked_by} asked for it, and phlo cannot tell that you are someone else. Sign in to approve it."
    if actor == asked_by:
        return "Someone else has to approve it, because you asked for it."
    return None


def _first_non_none(*values: Any) -> Any:
    for value in values:
        if value is not None:
            return value
    return None


__all__ = [
    "BLESSED_EVIDENCE_PROFILE",
    "CONTROL_CLASSIFICATION",
    "CONTROL_DECLARATIONS",
    "CONTROL_OWNER",
    "CONTROL_QUALITY",
    "DEFAULT_POLICY_VERSION",
    "EVIDENCE_KIND_CLASSIFICATION",
    "EVIDENCE_KIND_DECLARATIONS",
    "EVIDENCE_KIND_OWNERSHIP",
    "EVIDENCE_KIND_QUALITY",
    "CapabilityEvidenceSource",
    "CompositeEvidenceSource",
    "DataProductAuthority",
    "GovernanceSurfaceEvidenceSource",
    "LatestRunQualityEvidenceSource",
    "RunReportQualityEvidenceSource",
    "build_data_product_authority",
    "default_project_policy",
    "latest_quality_evidence",
    "review_required",
]
