"""MinIO advisor reports audit logging and server-side encryption left off."""

from __future__ import annotations

from pathlib import Path

from phlo.security.advisor import AdvisorContext, AdvisorState

from phlo_minio.plugin import MinioResourceProvider
from phlo_minio.security_advisor import MinioSecurityAdvisor


def _context(services, env=None, ports=None) -> AdvisorContext:
    return AdvisorContext(
        project_root=Path("."),
        phlo_dir=Path(".phlo"),
        services=frozenset(services),
        compose={},
        env=env or {},
        exposed_ports=ports or {},
        regulated=False,
        project={},
        secrets_path=Path(".phlo/secrets/.env"),
    )


def _states(env):
    checks = MinioSecurityAdvisor().advise(_context({"minio"}, env))
    return {c.id: c for c in checks}


def test_defaults_leave_audit_and_encryption_off() -> None:
    checks = _states({"MINIO_AUDIT_ENABLED": "off", "MINIO_AUTO_ENCRYPTION": "off"})

    assert checks["minio.audit_logging"].state is AdvisorState.INFO
    assert "MINIO_AUDIT_ENABLED" in (checks["minio.audit_logging"].fix or "")
    assert checks["minio.server_side_encryption"].state is AdvisorState.INFO
    assert "MINIO_AUTO_ENCRYPTION" in (checks["minio.server_side_encryption"].fix or "")


def test_turned_on_options_are_ok() -> None:
    checks = _states(
        {
            "MINIO_AUDIT_ENABLED": "on",
            "MINIO_AUTO_ENCRYPTION": "ON",
            "MINIO_KMS_SECRET_KEY": "phlo-minio-key:a2V5",
        }
    )

    assert {c.state for c in checks.values()} == {AdvisorState.OK}


def test_encryption_without_a_key_is_not_ok() -> None:
    checks = _states({"MINIO_AUTO_ENCRYPTION": "on"})

    check = checks["minio.server_side_encryption"]
    assert check.state is AdvisorState.WARN
    assert "MINIO_KMS_SECRET_KEY" in check.message


def test_not_applicable_without_minio() -> None:
    (check,) = MinioSecurityAdvisor().advise(_context({"postgres"}))

    assert check.state is AdvisorState.NOT_APPLICABLE


def test_provider_exposes_the_advisor_capability() -> None:
    (spec,) = MinioResourceProvider().get_security_advisor_checks()

    assert spec.name == "minio"
    assert isinstance(spec.provider, MinioSecurityAdvisor)
