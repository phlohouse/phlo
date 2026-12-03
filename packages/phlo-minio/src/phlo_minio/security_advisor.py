"""Provider-owned minio security advisor checks (read-only).

Reads only the project environment; reports object-store hardening left off.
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

_SOURCE = "minio"


def _enabled(value: str | None) -> bool:
    return (value or "").strip().lower() in {"on", "true", "1", "yes"}


class MinioSecurityAdvisor:
    """Reports MinIO audit logging and server-side encryption left off."""

    def advise(self, context: AdvisorContext) -> Sequence[AdvisorCheck]:
        if "minio" not in context.services:
            return [
                not_applicable(
                    "minio.audit_logging", "minio is not part of this stack.", source=_SOURCE
                )
            ]
        results: list[AdvisorCheck] = []
        if _enabled(context.env.get("MINIO_AUDIT_ENABLED")):
            results.append(ok("minio.audit_logging", "MinIO audit logging is on.", source=_SOURCE))
        else:
            results.append(
                finding(
                    "minio.audit_logging",
                    AdvisorState.INFO,
                    "MinIO audit logging is off.",
                    "Set MINIO_AUDIT_ENABLED: 'on' and MINIO_AUDIT_ENDPOINT under env: in phlo.yaml.",
                    source=_SOURCE,
                )
            )
        if _enabled(context.env.get("MINIO_AUTO_ENCRYPTION")):
            results.append(
                ok(
                    "minio.server_side_encryption",
                    "MinIO server-side encryption is on.",
                    source=_SOURCE,
                )
            )
        else:
            results.append(
                finding(
                    "minio.server_side_encryption",
                    AdvisorState.INFO,
                    "MinIO objects are not encrypted at rest by the server.",
                    "Set MINIO_AUTO_ENCRYPTION: 'on' under env: in phlo.yaml (MinIO also needs a KMS configured).",
                    source=_SOURCE,
                )
            )
        return results
