"""Provider-owned postgres security readiness (read-only).

Runs when the project has an RBAC policy (managed grants are opt-in). Compares
the managed grants on the live backend with the canonical RBAC model through
the postgres governance backend. A backend phlo has never synced to, or one
with no managed-policy path, is ``not_applicable``; drift is ``failed`` and an
unreachable backend is ``unavailable``, and both block production readiness.
"""

from __future__ import annotations

from phlo.security.backend_readiness import (
    BackendReadinessResult,
    BackendReadinessState,
    observe_policy_convergence,
    stamp,
)


class PostgresReadinessProvider:
    """Read-only readiness inspector for postgres."""

    backend_name = "postgres"

    def inspect(self) -> BackendReadinessResult:
        observed = observe_policy_convergence("postgres")
        if observed is not None:
            return stamp(observed)
        return BackendReadinessResult(
            backend="postgres",
            state=BackendReadinessState.NOT_APPLICABLE,
            reason_code="no_managed_policy_path",
            message="phlo has no managed-policy path for postgres, so there are no grants to compare",
            evidence_source="declared configuration",
        )

    def plan(self) -> list[dict] | None:
        return None
