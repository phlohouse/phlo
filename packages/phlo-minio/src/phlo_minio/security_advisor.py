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
        # ast-grep-ignore: no-tool-name-check, reason: the package asks about itself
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
                    context.severity_for_gap(),
                    "MinIO audit logging is off.",
                    "Set MINIO_AUDIT_ENABLED: 'on' and MINIO_AUDIT_ENDPOINT under env: in phlo.yaml.",
                    source=_SOURCE,
                )
            )
        encryption_on = _enabled(context.env.get("MINIO_AUTO_ENCRYPTION"))
        if encryption_on and context.env.get("MINIO_KMS_SECRET_KEY", "").strip():
            results.append(
                ok(
                    "minio.server_side_encryption",
                    "MinIO encrypts objects at rest with the project's MINIO_KMS_SECRET_KEY. "
                    "Keep that key with your backups: objects cannot be read without it.",
                    source=_SOURCE,
                )
            )
        elif encryption_on:
            results.append(
                finding(
                    "minio.server_side_encryption",
                    AdvisorState.WARN,
                    "MINIO_AUTO_ENCRYPTION is on but MinIO has no MINIO_KMS_SECRET_KEY to encrypt with.",
                    "Run phlo services init (or phlo services start) to generate MINIO_KMS_SECRET_KEY, "
                    "or set your own with phlo secrets set.",
                    source=_SOURCE,
                )
            )
        else:
            results.append(
                finding(
                    "minio.server_side_encryption",
                    context.severity_for_gap(),
                    "MinIO objects are not encrypted at rest by the server.",
                    "Set MINIO_AUTO_ENCRYPTION: 'on' under env: in phlo.yaml; MinIO then encrypts "
                    "new objects with the generated MINIO_KMS_SECRET_KEY.",
                    source=_SOURCE,
                )
            )
        return results
