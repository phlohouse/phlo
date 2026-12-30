"""Provider-owned postgres security advisor checks (read-only).

Reads only the project environment; reports Postgres hardening left off.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from phlo.security.advisor import (
    AdvisorCheck,
    AdvisorContext,
    finding,
    not_applicable,
    ok,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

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
            unverified = _clients_without_tls(context.services)
            if unverified:
                return [
                    finding(
                        "postgres.tls",
                        context.severity_for_gap(),
                        "Postgres serves TLS, but these services reach it without verifying "
                        "the stack's CA: " + ", ".join(unverified) + ".",
                        "Their packages do not declare a `tls` block yet; keep their traffic "
                        "on the stack's private network, or remove them from the stack.",
                        source=_SOURCE,
                        details={"services": unverified},
                    )
                ]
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
                context.severity_for_gap(),
                f"Postgres clients may connect without TLS (sslmode={mode}).",
                "Run `phlo services init --tls` (records `tls: {enabled: true}` in phlo.yaml), or set "
                "POSTGRES_SSL_MODE: require (or verify-full) under env: in phlo.yaml.",
                source=_SOURCE,
            )
        ]


def _clients_without_tls(services: frozenset[str]) -> list[str]:
    """Services in the stack that depend on Postgres but declare no ``tls`` block."""
    from phlo.plugins.discovery.services import ServiceDiscovery

    discovery = ServiceDiscovery()
    missing = []
    for name in sorted(services - {"postgres"}):
        definition = discovery.get_service(name)
        if definition is not None and "postgres" in definition.depends_on and not definition.tls:
            missing.append(name)
    return missing
