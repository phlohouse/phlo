"""Provider-owned postgres security advisor checks (read-only).

Reads only the project environment; reports Postgres hardening left off.
"""

from __future__ import annotations

from collections.abc import Sequence

from phlo.security.advisor import (
    AdvisorCheck,
    AdvisorContext,
    AdvisorState,
    finding,
    not_applicable,
    ok,
)

_SOURCE = "postgres"
_STRICT_SSL_MODES = frozenset({"require", "verify-ca", "verify-full"})


class PostgresSecurityAdvisor:
    """Reports Postgres connections that do not require TLS."""

    def advise(self, context: AdvisorContext) -> Sequence[AdvisorCheck]:
        if "postgres" not in context.services:
            return [
                not_applicable(
                    "postgres.tls", "postgres is not part of this stack.", source=_SOURCE
                )
            ]
        if (context.env.get("PHLO_TLS_ENABLED") or "").strip().lower() in {
            "true",
            "1",
            "yes",
            "on",
        }:
            return [
                ok(
                    "postgres.tls",
                    "Postgres serves TLS and the stack's clients connect with sslmode=verify-full "
                    "(plain connections from other clients are still accepted).",
                    source=_SOURCE,
                )
            ]
        mode = (context.env.get("POSTGRES_SSL_MODE") or "prefer").strip().lower()
        if mode in _STRICT_SSL_MODES:
            return [
                ok(
                    "postgres.tls",
                    f"Postgres clients must use TLS (sslmode={mode}).",
                    source=_SOURCE,
                )
            ]
        return [
            finding(
                "postgres.tls",
                AdvisorState.INFO,
                f"Postgres clients may connect without TLS (sslmode={mode}).",
                "Run `phlo services init --tls` (records `tls: {enabled: true}` in phlo.yaml), or set "
                "POSTGRES_SSL_MODE: require (or verify-full) under env: in phlo.yaml.",
                source=_SOURCE,
            )
        ]
