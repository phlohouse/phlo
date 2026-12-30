"""Neutral backend security readiness contract (ADR 0047 §5, §7.2).

A backend that can enforce managed policy registers a provider-owned,
read-only ``inspect()`` through the ``backend_readiness`` family. Production
readiness runs the adapters of the selected services when the project has an
RBAC policy; ``failed`` or ``unavailable`` then blocks it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from phlo.security.readiness import (
    BackendReadinessProvider,
    BackendReadinessResult,
    BackendReadinessState,
)

if TYPE_CHECKING:
    from collections.abc import Mapping


@dataclass(frozen=True, slots=True)
class BackendReadinessSpec:
    """Capability spec binding a backend name to its read-only inspector."""

    name: str
    provider: BackendReadinessProvider
    metadata: Mapping[str, Any] = field(default_factory=dict)


def observe_policy_convergence(backend_name: str) -> BackendReadinessResult | None:
    """Verify a live backend's managed grant/policy state against the
    canonical RBAC model via its governance backend and compiler.

    Returns ``None`` when the evidence path is not wired — no governance
    backend registered or no canonical policy resolvable — so callers keep
    their reference-level result. A reachable backend that fails to list
    state yields ``unavailable``; a backend with no phlo-managed state yields
    ``not_applicable`` (managed grants are opt-in); drift yields ``failed``;
    a verified match yields ``passed``.
    """
    from phlo.capabilities.resolver import resolve_capability
    from phlo.rbac.compiler import project_context
    from phlo.rbac.registry import get_compiler
    from phlo.security.validation import _project_rbac_loader

    resolution = resolve_capability("governance_backend", backend_name)
    if resolution is None:
        return None
    try:
        rbac = _project_rbac_loader().load()
    except Exception:
        return None
    if not rbac:
        return None
    compiler = get_compiler(backend_name, backend=resolution.provider)
    if compiler is None:
        return None
    probe = getattr(resolution.provider, "probe", None)
    if callable(probe):
        try:
            reachable = bool(probe())
        except Exception:
            reachable = False
        if not reachable:
            reason = getattr(resolution.provider, "probe_reason", None)
            detail = reason() if callable(reason) else ""
            return BackendReadinessResult(
                backend=backend_name,
                state=BackendReadinessState.UNAVAILABLE,
                reason_code=detail or "backend_unreachable",
                message=(
                    f"{backend_name} could not be observed for policy evidence"
                    + (f" ({detail.replace('_', ' ')})" if detail else "")
                ),
                evidence_source="governance backend",
            )

    def _unobservable(exc: Exception) -> BackendReadinessResult:
        return BackendReadinessResult(
            backend=backend_name,
            state=BackendReadinessState.UNAVAILABLE,
            reason_code="inspection_failed",
            message=f"{backend_name} policy state could not be observed: {exc}",
            evidence_source="governance backend",
        )

    try:
        context = project_context(backend_name)
        current = compiler.read_current_state(context)
    except Exception as exc:
        return _unobservable(exc)
    observed_digest = _sha256_hex("\n".join(sorted(a.name for a in current)).encode("utf-8"))
    if not current:
        # Managed grants are opt-in: a backend phlo has never synced to has
        # nothing to drift from (and may not be able to express the policy).
        return BackendReadinessResult(
            backend=backend_name,
            state=BackendReadinessState.NOT_APPLICABLE,
            reason_code="no_managed_policy",
            message=(
                f"phlo manages no grants on {backend_name}; "
                f"`phlo authz sync --backend {backend_name}` turns it on"
            ),
            observed_policy_digest=observed_digest,
            evidence_source="governance backend",
        )
    try:
        desired = compiler.compile(rbac, context)
        verified = compiler.verify(rbac, context)
    except Exception as exc:
        return _unobservable(exc)
    desired_digest = _sha256_hex("\n".join(sorted(a.name for a in desired)).encode("utf-8"))
    if not verified.in_sync:
        drift = tuple(
            {"direction": direction, "artifact": artifact.name}
            for direction, artifacts in (
                ("missing", verified.missing),
                ("extra", verified.extra),
                ("mismatched", verified.mismatched),
            )
            for artifact in artifacts
        )
        return BackendReadinessResult(
            backend=backend_name,
            state=BackendReadinessState.FAILED,
            reason_code="policy_drift",
            message=(
                f"{backend_name} managed policy state differs from the canonical "
                f"model: {len(verified.missing)} missing, {len(verified.extra)} extra, "
                f"{len(verified.mismatched)} mismatched"
            ),
            desired_policy_digest=desired_digest,
            observed_policy_digest=observed_digest,
            drift=drift,
            evidence_source="governance backend",
        )
    return BackendReadinessResult(
        backend=backend_name,
        state=BackendReadinessState.PASSED,
        reason_code="policy_converged",
        message=f"{backend_name} managed policy state matches the canonical model",
        desired_policy_digest=desired_digest,
        observed_policy_digest=observed_digest,
        evidence_source="governance backend",
    )


def _sha256_hex(payload: bytes) -> str:
    """Return the hex sha256 of payload for deterministic evidence digests."""
    import hashlib

    return hashlib.sha256(payload).hexdigest()


def stamp(result: BackendReadinessResult) -> BackendReadinessResult:
    """Attach the observation time to a result for deterministic evidence."""
    if result.observation_time:
        return result
    return BackendReadinessResult(
        backend=result.backend,
        state=result.state,
        reason_code=result.reason_code,
        message=result.message,
        desired_policy_digest=result.desired_policy_digest,
        observed_policy_digest=result.observed_policy_digest,
        drift=result.drift,
        evidence_source=result.evidence_source,
        observation_time=datetime.now(UTC).isoformat(),
    )
