"""Provider-owned nessie security advisor checks (read-only).

Reads only the project environment; reports Nessie hardening left off.
"""

from __future__ import annotations

from collections.abc import Sequence

from phlo.security.advisor import (
    AdvisorCheck,
    AdvisorContext,
    finding,
    not_applicable,
    ok,
)

_SOURCE = "nessie"


def _enabled(value: str | None) -> bool:
    return (value or "").strip().lower() in {"true", "1", "yes", "on"}


class NessieSecurityAdvisor:
    """Reports Nessie catalogue sign-in left off."""

    def advise(self, context: AdvisorContext) -> Sequence[AdvisorCheck]:
        # ast-grep-ignore: no-tool-name-check, reason: the package asks about itself
        if "nessie" not in context.services:
            return [
                not_applicable(
                    "nessie.authentication", "nessie is not part of this stack.", source=_SOURCE
                )
            ]
        if _enabled(context.env.get("NESSIE_OIDC_ENABLED")):
            return [ok("nessie.authentication", "Nessie requires OIDC sign-in.", source=_SOURCE)]
        return [
            finding(
                "nessie.authentication",
                context.severity_for_gap(),
                "The Nessie catalogue accepts requests without sign-in.",
                "Set NESSIE_OIDC_ENABLED: 'true', NESSIE_OIDC_SERVER_URL and NESSIE_OIDC_CLIENT_ID "
                "under env: in phlo.yaml.",
                source=_SOURCE,
            )
        ]
