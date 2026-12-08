"""Provider-owned Polaris security readiness (read-only).

Runs when the project has an RBAC policy (managed grants are opt-in). Checks
that the credential references are present, then compares the managed grants
on the live backend with the canonical RBAC model through the polaris governance
backend. A backend phlo has never synced to, or one with no managed-policy
path, is ``not_applicable``; drift is ``failed`` and an unreachable backend is
``unavailable``, and both block production readiness.
"""

from __future__ import annotations

import os

from phlo.security.backend_readiness import (
    BackendReadinessResult,
    BackendReadinessState,
    observe_policy_convergence,
    stamp,
)

REQUIRED_REFERENCES = ["POLARIS_ROOT_CREDENTIALS", "POLARIS_WRITER_CLIENT_SECRET"]


class PolarisReadinessProvider:
    """Read-only readiness inspector for polaris."""

    backend_name = "polaris"

    def inspect(self) -> BackendReadinessResult:
        missing = [ref for ref in REQUIRED_REFERENCES if not os.environ.get(ref, "").strip()]
        if missing:
            return BackendReadinessResult(
                backend="polaris",
                state=BackendReadinessState.FAILED,
                reason_code="config_missing",
                message="polaris readiness: required credential references missing: "
                + ", ".join(sorted(missing)),
                evidence_source="declared configuration",
            )
        observed = observe_policy_convergence("polaris")
        if observed is not None:
            return stamp(observed)
        return BackendReadinessResult(
            backend="polaris",
            state=BackendReadinessState.NOT_APPLICABLE,
            reason_code="no_managed_policy_path",
            message="phlo has no managed-policy path for polaris, so there are no grants to compare",
            evidence_source="declared configuration",
        )

    def plan(self) -> list[dict] | None:
        return None
