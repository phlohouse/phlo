"""Provider-owned trino security advisor checks (read-only).

Reads only the project environment; reports Trino hardening left off.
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

_SOURCE = "trino"


class TrinoSecurityAdvisor:
    """Reports Trino sign-in and HTTPS left off."""

    def advise(self, context: AdvisorContext) -> Sequence[AdvisorCheck]:
        if "trino" not in context.services:
            return [
                not_applicable(
                    "trino.authentication", "trino is not part of this stack.", source=_SOURCE
                )
            ]
        results: list[AdvisorCheck] = []
        auth_type = (context.env.get("TRINO_AUTH_TYPE") or "").strip()
        if auth_type:
            results.append(
                ok("trino.authentication", f"Trino authentication is {auth_type}.", source=_SOURCE)
            )
        else:
            results.append(
                finding(
                    "trino.authentication",
                    context.severity_by_exposure(),
                    "Trino accepts queries without authentication.",
                    "Set TRINO_AUTH_TYPE (PASSWORD, OAUTH2, JWT, CERTIFICATE or KERBEROS) and its "
                    "matching TRINO_* settings under env: in phlo.yaml.",
                    source=_SOURCE,
                )
            )
        on = {"true", "1", "yes", "on"}
        if (context.env.get("TRINO_HTTPS_ENABLED") or "").strip().lower() in on or (
            context.env.get("PHLO_TLS_ENABLED") or ""
        ).strip().lower() in on:
            results.append(ok("trino.https", "Trino serves HTTPS.", source=_SOURCE))
        else:
            results.append(
                finding(
                    "trino.https",
                    AdvisorState.INFO,
                    "Trino serves plain HTTP.",
                    "Run `phlo services init --tls` (records `tls: {enabled: true}` in phlo.yaml), or set "
                    "TRINO_HTTPS_ENABLED: 'true' and TRINO_HTTPS_KEYSTORE_PATH under env: in phlo.yaml.",
                    source=_SOURCE,
                )
            )
        return results
