"""Tests for the production readiness preflight module.

Covers the closed check vocabulary, per-check pass/fail/unavailable behaviour,
deterministic serialization, secret sanitization, and the read-only contract.
"""

from __future__ import annotations

import json
import os
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest

from phlo.security.production_preflight import (
    ProductionReadinessCheckId,
    ProductionReadinessReasonCode,
    ProductionReadinessState,
    load_effective_environment,
    run_production_readiness,
)

if TYPE_CHECKING:
    from pathlib import Path


def _write(tmp_path: Path, *files: tuple[str, str]) -> None:
    """Write relative files under a temp project root."""
    for relative, content in files:
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)


def _plan(tmp_path: Path, service_names: list[str] | None = None) -> SimpleNamespace:
    phlo_dir = tmp_path / ".phlo"
    return SimpleNamespace(
        phlo_dir=phlo_dir,
        compose_file=phlo_dir / "docker-compose.yml",
        service_names=service_names or [],
    )


# A generated production stack: a protected backend and an HTTP API service
# whose environment declares the authorization mode (which makes it enforce
# sign-in).
_COMPOSE = (
    "# Dev mode: false\n"
    "services:\n"
    "  postgres:\n"
    "    image: x\n"
    "  phlo-api:\n"
    "    image: x\n"
    "    environment:\n"
    "      PHLO_AUTHORIZATION_MODE: ${PHLO_AUTHORIZATION_MODE:-required}\n"
)

# Backends that register readiness adapters in these tests.
_READINESS_BACKENDS = ("postgres", "trino", "minio", "nessie")


@pytest.fixture()
def project(tmp_path: Path) -> Path:
    """A minimal generated project with production posture."""
    _write(
        tmp_path,
        (
            ".phlo/.env",
            "PHLO_ENVIRONMENT=production\n"
            "POSTGRES_USER=lakehouse\n"
            "MINIO_ROOT_USER=object-admin\n"
            # Distinct per-workload credential references (reference-level facts).
            "PHLO_SERVICE_CREDENTIALS_FILE=/run/secrets/workload-credentials.json\n"
            "DAGSTER_MINIO_ACCESS_KEY=dagster-minio-access\n"
            "DAGSTER_MINIO_SECRET_KEY=dagster-minio-secret\n"
            "DAGSTER_TRINO_USER=dagster-trino-user\n"
            "DAGSTER_POSTGRES_USER=dagster-pg-user\n"
            "DAGSTER_POSTGRES_PASSWORD=dagster-pg-password\n"
            "TRINO_QUERY_ACCESS_KEY=query-access\n"
            "TRINO_QUERY_SECRET_KEY=query-secret\n"
            "TRINO_USER=query-user\n"
            "TRINO_ROLE=query_role\n"
            "NESSIE_CATALOG_ACCESS_KEY=catalog-access\n"
            "NESSIE_CATALOG_SECRET_KEY=catalog-secret\n"
            "QUARKUS_DATASOURCE_USERNAME=catalog-pg-user\n"
            "QUARKUS_DATASOURCE_PASSWORD=catalog-pg-password\n"
            "MAINTENANCE_TRINO_USER=maintenance-user\n"
            "MAINTENANCE_TRINO_ROLE=maintenance_role\n"
            "MAINTENANCE_ACCESS_KEY=maintenance-access\n"
            "MAINTENANCE_SECRET_KEY=maintenance-secret\n",
        ),
        (
            ".phlo/.env.local",
            "POSTGRES_PASSWORD=postgres-independent-secret\n"
            "MINIO_ROOT_PASSWORD=minio-independent-secret\n"
            "PHLO_AUTHENTICATION_PROVIDER=jwt\n"
            "PHLO_AUTH_JWT_ISSUER=https://issuer.example\n"
            "PHLO_AUTH_JWT_AUDIENCE=phlo-api\n"
            "PHLO_AUTH_JWT_JWKS_URL=https://issuer.example/.well-known/jwks.json\n"
            "PHLO_AUDIT_HMAC_KEY=audit-key-value\n"
            "PHLO_SIGNATURE_HMAC_KEY=signature-key-value\n",
        ),
        (".phlo/docker-compose.yml", _COMPOSE),
    )
    (tmp_path / ".phlo" / ".env.local").chmod(0o600)
    return tmp_path


@pytest.fixture()
def isolated_preflight(monkeypatch: pytest.MonkeyPatch, project: Path):
    """Isolate ambient config and env so checks are deterministic."""
    for key in (
        "PHLO_ENVIRONMENT",
        "PHLO_AUTH_DEV_MODE",
        "PHLO_AUTH_JWT_SECRET",
        "PHLO_AUTH_JWT_ISSUER",
        "PHLO_AUTH_JWT_AUDIENCE",
        "PHLO_AUTH_JWT_JWKS_URL",
        "PHLO_AUDIT_HMAC_KEY",
        "PHLO_SIGNATURE_HMAC_KEY",
        "POSTGRES_USER",
        "POSTGRES_PASSWORD",
        "MINIO_ROOT_USER",
        "MINIO_ROOT_PASSWORD",
        "PHLO_SERVICE_CREDENTIALS_FILE",
        "DAGSTER_MINIO_ACCESS_KEY",
        "DAGSTER_MINIO_SECRET_KEY",
        "DAGSTER_TRINO_USER",
        "DAGSTER_POSTGRES_USER",
        "DAGSTER_POSTGRES_PASSWORD",
        "TRINO_QUERY_ACCESS_KEY",
        "TRINO_QUERY_SECRET_KEY",
        "TRINO_USER",
        "TRINO_ROLE",
        "NESSIE_CATALOG_ACCESS_KEY",
        "NESSIE_CATALOG_SECRET_KEY",
        "QUARKUS_DATASOURCE_USERNAME",
        "QUARKUS_DATASOURCE_PASSWORD",
        "MAINTENANCE_TRINO_USER",
        "MAINTENANCE_TRINO_ROLE",
        "MAINTENANCE_ACCESS_KEY",
        "MAINTENANCE_SECRET_KEY",
    ):
        monkeypatch.delenv(key, raising=False)

    monkeypatch.setattr(
        "phlo.config.project.get_configured_authorization_backend_name",
        lambda: "canonical",
    )
    monkeypatch.setattr(
        "phlo.capabilities.resolver.resolve_capability",
        lambda capability, backend: (
            object() if capability == "authorization_policy_backend" else None
        ),
    )

    # Register passing backend-readiness inspectors for the blessed backends.
    from phlo.security.backend_readiness import (
        BackendReadinessResult,
        BackendReadinessState,
    )

    def _passing_readiness(capability, backend):
        if capability == "authorization_policy_backend":
            return object()
        if capability == "backend_readiness" and backend in _READINESS_BACKENDS:
            provider = SimpleNamespace(
                backend_name=backend,
                inspect=lambda b=backend: BackendReadinessResult(
                    backend=b,
                    state=BackendReadinessState.PASSED,
                    reason_code="ok",
                    message=f"{b} readiness evidence present",
                ),
            )
            return SimpleNamespace(name=backend, provider=provider, metadata={})
        return None

    monkeypatch.setattr("phlo.capabilities.resolver.resolve_capability", _passing_readiness)
    monkeypatch.setattr(
        "phlo.capabilities.resolver.list_capabilities",
        lambda capability: list(_READINESS_BACKENDS) if capability == "backend_readiness" else [],
    )

    from phlo.rbac.models import CanonicalRBAC, PoliciesConfig, RolesConfig

    subject_names = [
        "dagster-minio-access",
        "dagster-trino-user",
        "dagster-pg-user",
        "query-access",
        "query-user",
        "catalog-access",
        "catalog-pg-user",
        "maintenance-user",
        "maintenance-access",
    ]
    rbac_model = CanonicalRBAC.from_configs(
        RolesConfig.from_dict(
            {
                "version": 1,
                "roles": {"workload": {"inherits": []}},
                "subjects": {
                    "services": {name: ["workload"] for name in subject_names},
                    "users": {},
                },
            }
        ),
        PoliciesConfig.from_dict({"version": 1, "policies": []}),
    )

    class _FakeRbacLoader:
        def load(self) -> CanonicalRBAC:
            return rbac_model

    monkeypatch.setattr(
        "phlo.security.validation._project_rbac_loader",
        lambda: _FakeRbacLoader(),
    )
    return project


def _run(project: Path) -> object:
    return run_production_readiness(
        plan=_plan(project, service_names=["postgres", "phlo-api"]),
        project_root=project,
        environment="production",
    )


def test_report_has_closed_vocabulary_and_deterministic_ordering(
    isolated_preflight: Path,
) -> None:
    report = _run(isolated_preflight)
    assert len(report.checks) == len(ProductionReadinessCheckId)
    ids = [check.id for check in report.checks]
    assert set(ids) == set(ProductionReadinessCheckId)
    # Deterministic ordering and output across runs.
    assert ids == [check.id for check in _run(isolated_preflight).checks]
    assert report.to_json() == report.to_json()


def test_report_serializes_stably(isolated_preflight: Path) -> None:
    report = _run(isolated_preflight)
    payload = json.loads(report.to_json())
    assert payload["schema_version"] == "1"
    assert payload["stage"] == "static_preflight"
    assert isinstance(payload["report_id"], str) and payload["report_id"]
    assert payload["environment"] == "production"
    assert isinstance(payload["generated_at"], str)
    assert isinstance(payload["passed"], bool)
    assert payload["services"] == ["phlo-api", "postgres"]
    assert set(payload["digests"]) == {"release", "config", "compose", "policy", "services"}
    assert len(payload["checks"]) == len(ProductionReadinessCheckId)
    for check in payload["checks"]:
        assert set(check) == {
            "id",
            "state",
            "message",
            "remediation",
            "source",
            "reason_code",
            "observation_time",
            "details",
        }
        assert check["reason_code"] in {code.value for code in ProductionReadinessReasonCode}
        assert check["observation_time"]


def test_failed_check_reason_codes_are_from_the_closed_set(isolated_preflight: Path) -> None:
    report = _run(isolated_preflight)
    for check in report.checks:
        assert check.reason_code in {code.value for code in ProductionReadinessReasonCode}
    env_failed = next(c for c in report.checks if c.id is ProductionReadinessCheckId.ENV_PRODUCTION)
    # A deliberately non-production run yields the not_production reason code.
    non_prod = run_production_readiness(
        plan=_plan(isolated_preflight, service_names=["postgres"]),
        project_root=isolated_preflight,
        environment="dev",
    )
    non_prod_env = next(
        c for c in non_prod.checks if c.id is ProductionReadinessCheckId.ENV_PRODUCTION
    )
    assert non_prod_env.reason_code == ProductionReadinessReasonCode.NOT_PRODUCTION.value
    assert env_failed.reason_code == ProductionReadinessReasonCode.OK.value


def test_report_never_contains_secret_values(isolated_preflight: Path) -> None:
    report = _run(isolated_preflight)
    serialized = report.to_json()
    for secret in (
        "jwt-secret-value",
        "audit-key-value",
        "signature-key-value",
        "postgres-independent-secret",
        "minio-independent-secret",
    ):
        assert secret not in serialized


def test_evaluation_never_mutates_files(project: Path, isolated_preflight: Path) -> None:
    before = {
        path: (path.read_bytes(), path.stat().st_mode & 0o7777)
        for path in (project / ".phlo" / ".env", project / ".phlo" / ".env.local")
    }
    _run(project)
    after = {
        path: (path.read_bytes(), path.stat().st_mode & 0o7777)
        for path in (project / ".phlo" / ".env", project / ".phlo" / ".env.local")
    }
    assert before == after


def test_full_production_posture_passes(isolated_preflight: Path) -> None:
    report = _run(isolated_preflight)
    failing = [c.id.value for c in report.checks if c.state in (ProductionReadinessState.FAILED,)]
    assert failing == []
    # Workload identity checks are now reference-level evaluations.
    for check in report.checks:
        if str(check.id).startswith("identity.workload"):
            assert check.state is ProductionReadinessState.PASSED


def _workload_report(tmp_path: Path, extra_env: str = "") -> list:
    _write(
        tmp_path,
        (
            ".phlo/.env",
            "PHLO_ENVIRONMENT=production\nPOSTGRES_USER=lakehouse\nMINIO_ROOT_USER=object-admin\n"
            + extra_env,
        ),
        (".phlo/.env.local", "POSTGRES_PASSWORD=pg-secret-1\nMINIO_ROOT_PASSWORD=minio-secret-1\n"),
    )
    (tmp_path / ".phlo" / ".env.local").chmod(0o600)
    (tmp_path / ".phlo" / "docker-compose.yml").write_text(
        "# Dev mode: false\nservices:\n  postgres:\n    image: x\n"
    )
    report = run_production_readiness(
        plan=_plan(tmp_path, service_names=["postgres"]),
        project_root=tmp_path,
        environment="production",
    )
    return [c for c in report.checks if str(c.id).startswith("identity.workload")]


def test_workload_identities_are_off_until_the_project_sets_one(
    monkeypatch, tmp_path: Path
) -> None:
    for key in ("DAGSTER_MINIO_ACCESS_KEY", "PHLO_SERVICE_CREDENTIALS_FILE"):
        monkeypatch.delenv(key, raising=False)
    identity_checks = _workload_report(tmp_path)
    assert len(identity_checks) == 5
    assert all(c.state is ProductionReadinessState.NOT_ENABLED for c in identity_checks)
    assert all(
        c.reason_code == ProductionReadinessReasonCode.NOT_ENABLED.value for c in identity_checks
    )


def test_a_partly_configured_workload_identity_fails(monkeypatch, tmp_path: Path) -> None:
    for key in ("DAGSTER_MINIO_ACCESS_KEY", "PHLO_SERVICE_CREDENTIALS_FILE"):
        monkeypatch.delenv(key, raising=False)
    checks = {
        c.id: c for c in _workload_report(tmp_path, "DAGSTER_MINIO_ACCESS_KEY=dagster-minio\n")
    }
    orchestration = checks[ProductionReadinessCheckId.IDENTITY_WORKLOAD_ORCHESTRATION]
    assert orchestration.state is ProductionReadinessState.FAILED
    assert orchestration.reason_code == (
        ProductionReadinessReasonCode.CREDENTIALS_BUNDLED_OR_SHARED.value
    )
    assert "DAGSTER_MINIO_SECRET_KEY" in orchestration.message
    query = checks[ProductionReadinessCheckId.IDENTITY_WORKLOAD_QUERY]
    assert query.state is ProductionReadinessState.NOT_ENABLED


def test_non_production_environment_fails_env_check(monkeypatch, tmp_path: Path) -> None:
    _write(tmp_path, (".phlo/.env", "PHLO_ENVIRONMENT=dev\n"))
    report = run_production_readiness(
        plan=_plan(tmp_path, service_names=[]),
        project_root=tmp_path,
        environment="dev",
    )
    env_check = next(c for c in report.checks if c.id is ProductionReadinessCheckId.ENV_PRODUCTION)
    assert env_check.state is ProductionReadinessState.FAILED
    assert report.passed is False


def test_dev_mode_compose_fails(monkeypatch, tmp_path: Path) -> None:
    _write(
        tmp_path,
        (".phlo/.env", "PHLO_ENVIRONMENT=production\n"),
        (".phlo/docker-compose.yml", "# Dev mode: true\nservices: {}\n"),
    )
    report = run_production_readiness(
        plan=_plan(tmp_path, service_names=["postgres"]),
        project_root=tmp_path,
        environment="production",
    )
    check = next(c for c in report.checks if c.id is ProductionReadinessCheckId.COMPOSE_NON_DEV)
    assert check.state is ProductionReadinessState.FAILED


def _auth_checks(
    tmp_path: Path, extra_env: str = "", phlo_yaml: str | None = None, compose: str = _COMPOSE
) -> dict:
    _write(
        tmp_path,
        (".phlo/.env", f"PHLO_ENVIRONMENT=production\n{extra_env}"),
        (".phlo/docker-compose.yml", compose),
    )
    if phlo_yaml is not None:
        (tmp_path / "phlo.yaml").write_text(phlo_yaml)
    report = run_production_readiness(
        plan=_plan(tmp_path, service_names=[]),
        project_root=tmp_path,
        environment="production",
    )
    return {c.id: c for c in report.checks}


_AUTH_CHECKS = (
    ProductionReadinessCheckId.HTTP_AUTHORIZATION_REQUIRED,
    ProductionReadinessCheckId.AUTHN_PROVIDER,
    ProductionReadinessCheckId.OIDC_ISSUER_AUDIENCE_JWKS,
)


def test_unconfigured_production_auth_still_fails_by_default(monkeypatch, tmp_path: Path) -> None:
    """The API requires sign-in in production unless turned off, so it must work."""
    monkeypatch.delenv("PHLO_AUTH_DEV_MODE", raising=False)
    monkeypatch.delenv("PHLO_AUTHORIZATION_MODE", raising=False)
    checks = _auth_checks(tmp_path)
    assert (
        checks[ProductionReadinessCheckId.HTTP_AUTHORIZATION_REQUIRED].state
        is ProductionReadinessState.FAILED
    )
    assert "--no-auth" in checks[ProductionReadinessCheckId.HTTP_AUTHORIZATION_REQUIRED].remediation
    assert (
        checks[ProductionReadinessCheckId.AUTHN_PROVIDER].state is ProductionReadinessState.FAILED
    )
    assert (
        checks[ProductionReadinessCheckId.OIDC_ISSUER_AUDIENCE_JWKS].state
        is ProductionReadinessState.FAILED
    )


def test_dev_auth_mode_in_production_turns_sign_in_off_with_a_warning(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("PHLO_AUTHORIZATION_MODE", raising=False)
    monkeypatch.setenv("PHLO_AUTH_DEV_MODE", "1")
    checks = _auth_checks(tmp_path)
    for check_id in _AUTH_CHECKS:
        check = checks[check_id]
        assert check.state is ProductionReadinessState.NOT_ENABLED
        assert check.message.startswith("WARNING:")
        assert "PHLO_AUTH_DEV_MODE is enabled" in check.message


def test_no_auth_recorded_on_the_api_service_turns_sign_in_off(monkeypatch, tmp_path: Path) -> None:
    """`--no-auth` puts the development bypass in the generated service environment."""
    monkeypatch.delenv("PHLO_AUTHORIZATION_MODE", raising=False)
    monkeypatch.delenv("PHLO_AUTH_DEV_MODE", raising=False)
    compose = _COMPOSE + "      PHLO_AUTH_DEV_MODE: ${PHLO_AUTH_DEV_MODE:-true}\n"
    checks = _auth_checks(tmp_path, compose=compose)
    for check_id in _AUTH_CHECKS:
        assert checks[check_id].state is ProductionReadinessState.NOT_ENABLED
        assert "phlo-api" in checks[check_id].message


def test_a_set_variable_wins_over_the_compose_default(monkeypatch, tmp_path: Path) -> None:
    """Compose interpolates the project's environment, so its value decides, not the default."""
    monkeypatch.delenv("PHLO_AUTHORIZATION_MODE", raising=False)
    monkeypatch.delenv("PHLO_AUTH_DEV_MODE", raising=False)
    compose = _COMPOSE + "      PHLO_AUTH_DEV_MODE: ${PHLO_AUTH_DEV_MODE:-true}\n"
    checks = _auth_checks(tmp_path, "PHLO_AUTH_DEV_MODE=false\n", compose=compose)
    # Sign-in stays on and is checked: no provider is configured here.
    assert checks[ProductionReadinessCheckId.AUTHN_PROVIDER].state is (
        ProductionReadinessState.FAILED
    )


def test_sign_in_checks_do_not_apply_without_an_http_api_service(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("PHLO_AUTHORIZATION_MODE", raising=False)
    monkeypatch.delenv("PHLO_AUTH_DEV_MODE", raising=False)
    checks = _auth_checks(
        tmp_path, compose="# Dev mode: false\nservices:\n  postgres:\n    image: x\n"
    )
    for check_id in (*_AUTH_CHECKS, ProductionReadinessCheckId.AUTHZ_BACKEND):
        assert checks[check_id].state is ProductionReadinessState.NOT_APPLICABLE


@pytest.mark.parametrize("where", ["env", "phlo.yaml"])
def test_explicit_optional_authorization_opts_out_of_oidc_with_warning(
    monkeypatch, tmp_path: Path, where: str
) -> None:
    monkeypatch.delenv("PHLO_AUTH_DEV_MODE", raising=False)
    monkeypatch.delenv("PHLO_AUTHORIZATION_MODE", raising=False)
    if where == "env":
        checks = _auth_checks(tmp_path, "PHLO_AUTHORIZATION_MODE=optional\n")
    else:
        checks = _auth_checks(tmp_path, phlo_yaml="api:\n  authorization:\n    mode: optional\n")
    for check_id in _AUTH_CHECKS:
        assert checks[check_id].state is ProductionReadinessState.NOT_ENABLED
        assert "'optional'" in checks[check_id].message
        assert checks[check_id].message.startswith("WARNING:")


def test_opt_out_does_not_hide_partial_oidc_configuration(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv("PHLO_AUTH_DEV_MODE", raising=False)
    checks = _auth_checks(
        tmp_path, "PHLO_AUTHORIZATION_MODE=optional\nPHLO_AUTH_JWT_ISSUER=https://issuer.example\n"
    )
    assert (
        checks[ProductionReadinessCheckId.AUTHN_PROVIDER].state is ProductionReadinessState.FAILED
    )


@pytest.mark.parametrize(
    "extra_env",
    ["", "PHLO_AUTH_JWT_ISSUER=https://issuer.example\n"],
    ids=["missing", "partial"],
)
def test_missing_or_partial_jwt_provider_fails_authn(
    monkeypatch, tmp_path: Path, extra_env: str
) -> None:
    monkeypatch.delenv("PHLO_AUTH_DEV_MODE", raising=False)
    monkeypatch.delenv("PHLO_AUTHORIZATION_MODE", raising=False)
    _write(
        tmp_path,
        (".phlo/.env", f"PHLO_ENVIRONMENT=production\n{extra_env}"),
        (".phlo/docker-compose.yml", _COMPOSE),
    )
    report = run_production_readiness(
        plan=_plan(tmp_path, service_names=[]),
        project_root=tmp_path,
        environment="production",
    )
    check = next(c for c in report.checks if c.id is ProductionReadinessCheckId.AUTHN_PROVIDER)
    assert check.state is ProductionReadinessState.FAILED


@pytest.mark.parametrize(
    ("tokens", "expected"),
    [
        ('{"tok": {"subject": "svc:etl"}}', ProductionReadinessState.PASSED),
        ("{}", ProductionReadinessState.PASSED),
        ('{"tok": {}}', ProductionReadinessState.FAILED),
        ("not-json", ProductionReadinessState.FAILED),
        ("", ProductionReadinessState.FAILED),
    ],
    ids=["listed", "none-listed", "no-subject", "bad-json", "unset"],
)
def test_service_token_sign_in_is_a_verified_provider(
    monkeypatch, tmp_path: Path, tokens: str, expected
) -> None:
    for key in (
        "PHLO_AUTH_DEV_MODE",
        "PHLO_AUTHORIZATION_MODE",
        "PHLO_AUTHENTICATION_PROVIDER",
        "PHLO_AUTH_SERVICE_TOKENS",
    ):
        monkeypatch.delenv(key, raising=False)
    line = f"PHLO_AUTH_SERVICE_TOKENS={tokens}\n" if tokens else ""
    _write(
        tmp_path,
        (
            ".phlo/.env",
            f"PHLO_ENVIRONMENT=production\nPHLO_AUTHENTICATION_PROVIDER=service_token\n{line}",
        ),
        (".phlo/docker-compose.yml", _COMPOSE),
    )
    report = run_production_readiness(
        plan=_plan(tmp_path, service_names=["phlo-api"]),
        project_root=tmp_path,
        environment="production",
    )
    checks = {c.id: c for c in report.checks}
    assert checks[ProductionReadinessCheckId.AUTHN_PROVIDER].state is expected
    http_state = checks[ProductionReadinessCheckId.HTTP_AUTHORIZATION_REQUIRED].state
    assert http_state is expected
    # Service tokens need no OIDC provider.
    oidc = checks[ProductionReadinessCheckId.OIDC_ISSUER_AUDIENCE_JWKS]
    assert oidc.state is ProductionReadinessState.NOT_ENABLED


@pytest.mark.parametrize(
    ("mode", "expected"),
    [(0o644, ProductionReadinessState.FAILED), (0o600, ProductionReadinessState.PASSED)],
    ids=["permissive", "owner-only"],
)
def test_env_local_permissions(project: Path, isolated_preflight: Path, mode, expected) -> None:
    (project / ".phlo" / ".env.local").chmod(mode)
    report = _run(project)
    check = next(
        c for c in report.checks if c.id is ProductionReadinessCheckId.SECRETS_ENV_LOCAL_0600
    )
    assert check.state is expected


def _credentials_check(project: Path, env: str):
    (project / ".phlo" / ".env").write_text(f"PHLO_ENVIRONMENT=production\n{env}")
    local = project / ".phlo" / ".env.local"
    if local.exists():
        # The generated secrets file would otherwise win over the values under test.
        local.write_text(
            "".join(
                line + "\n"
                for line in local.read_text().splitlines()
                if not line.startswith(("POSTGRES_PASSWORD", "MINIO_ROOT_PASSWORD"))
            )
        )
    report = _run(project)
    return next(
        c for c in report.checks if c.id is ProductionReadinessCheckId.SECRETS_NO_BUNDLED_SHARED
    )


def test_bundled_credentials_fail(project: Path, isolated_preflight: Path) -> None:
    check = _credentials_check(project, "POSTGRES_PASSWORD=phlo\nMINIO_ROOT_PASSWORD=minio123\n")
    assert check.state is ProductionReadinessState.FAILED


def test_default_user_names_are_not_bundled_credentials(
    project: Path, isolated_preflight: Path
) -> None:
    check = _credentials_check(project, "POSTGRES_USER=phlo\nMINIO_ROOT_USER=minio\n")
    assert check.state is ProductionReadinessState.PASSED


def test_bundled_credentials_opt_out_warns_instead_of_failing(
    project: Path, isolated_preflight: Path
) -> None:
    check = _credentials_check(
        project,
        "POSTGRES_PASSWORD=phlo\nMINIO_ROOT_PASSWORD=minio123\nPHLO_ALLOW_DEFAULT_CREDENTIALS=true\n",
    )
    assert check.state is ProductionReadinessState.PASSED
    assert check.message.startswith("WARNING:")


@pytest.mark.parametrize(
    ("services", "expected"),
    [
        (
            "  postgres:\n    image: x\n    ports:\n      - '5432:5432'\n",
            ProductionReadinessState.FAILED,
        ),
        (
            "  postgres:\n    image: x\n    ports:\n      - '0.0.0.0:5432:5432'\n",
            ProductionReadinessState.FAILED,
        ),
        (
            "  postgres:\n    image: x\n    ports:\n"
            "      - '127.0.0.1:${POSTGRES_PORT:-10000}:5432'\n"
            "      - '127.0.0.1:5433:5433'\n",
            ProductionReadinessState.PASSED,
        ),
        (
            "  postgres:\n    image: x\n    ports:\n"
            "      - target: 5432\n        host_ip: 127.0.0.1\n        published: '5432'\n",
            ProductionReadinessState.PASSED,
        ),
        (
            "  postgres:\n    image: x\n    ports:\n"
            "      - '127.0.0.1:5432:5432'\n      - '5433:5433'\n",
            ProductionReadinessState.FAILED,
        ),
        ("  traefik:\n    image: x\n", ProductionReadinessState.NOT_APPLICABLE),
    ],
    ids=[
        "protected-port",
        "all-interfaces",
        "loopback",
        "loopback-long-syntax",
        "one-port-not-loopback",
        "no-protected-backend",
    ],
)
def test_network_protected_ports(
    project: Path, isolated_preflight: Path, services, expected
) -> None:
    (project / ".phlo" / "docker-compose.yml").write_text(
        f"# Dev mode: false\nservices:\n{services}"
    )
    report = _run(project)
    check = next(
        c for c in report.checks if c.id is ProductionReadinessCheckId.NETWORK_PROTECTED_PORTS
    )
    assert check.state is expected
    if expected is ProductionReadinessState.PASSED:
        assert check.message.startswith("WARNING:")


def test_load_effective_environment_precedence(monkeypatch, tmp_path: Path) -> None:
    _write(
        tmp_path,
        (".phlo/.env", "A=from-env\n"),
        (".phlo/.env.local", "B=from-local\nA=from-local-wins\n"),
        ("phlo.yaml", "env:\n  C: from-config\n"),
    )
    monkeypatch.setenv("D", "from-process")
    env = load_effective_environment(tmp_path / ".phlo", tmp_path)
    assert env["A"] == "from-local-wins"
    assert env["B"] == "from-local"
    assert env["C"] == "from-config"
    assert env["D"] == "from-process"


def _backend_project(monkeypatch, tmp_path: Path, *, rbac: bool, state=None, live=False):
    from phlo.rbac.models import CanonicalRBAC, PoliciesConfig, RolesConfig
    from phlo.security.backend_readiness import BackendReadinessResult

    _write(
        tmp_path,
        (
            ".phlo/.env",
            "PHLO_ENVIRONMENT=production\nPOSTGRES_USER=lakehouse\nMINIO_ROOT_USER=object-admin\n",
        ),
        (".phlo/.env.local", "POSTGRES_PASSWORD=pg-secret-1\nMINIO_ROOT_PASSWORD=minio-secret-1\n"),
        (".phlo/docker-compose.yml", "# Dev mode: false\nservices:\n  postgres:\n    image: x\n"),
    )
    (tmp_path / ".phlo" / ".env.local").chmod(0o600)
    model = CanonicalRBAC.from_configs(
        RolesConfig.from_dict({"version": 1, "roles": {"analyst": {"inherits": []}}}),
        PoliciesConfig.from_dict({"version": 1, "policies": []}),
    )

    class _Loader:
        def load(self):
            if not rbac:
                raise FileNotFoundError("Roles config not found")
            return model

    monkeypatch.setattr("phlo.security.validation._project_rbac_loader", lambda: _Loader())
    seen_env: dict[str, str] = {}

    def _inspect():
        seen_env["POSTGRES_PASSWORD"] = os.environ.get("POSTGRES_PASSWORD", "")
        return BackendReadinessResult(
            backend="postgres", state=state, reason_code="x", message="postgres observed"
        )

    def _resolve(capability, backend):
        if capability != "backend_readiness":
            return None
        return SimpleNamespace(
            name=backend, provider=SimpleNamespace(inspect=_inspect), metadata={}
        )

    monkeypatch.setattr("phlo.capabilities.resolver.resolve_capability", _resolve)
    # A backend that is registered but not selected is out of scope.
    monkeypatch.setattr(
        "phlo.capabilities.resolver.list_capabilities",
        lambda capability: ["postgres", "trino"] if capability == "backend_readiness" else [],
    )
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)
    report = run_production_readiness(
        plan=_plan(tmp_path, service_names=["postgres"]),
        project_root=tmp_path,
        environment="production",
        live=live,
    )
    check = next(c for c in report.checks if c.id is ProductionReadinessCheckId.BACKEND_READINESS)
    return report, check, seen_env


def test_backend_readiness_is_off_without_an_rbac_policy(monkeypatch, tmp_path: Path) -> None:
    _, check, _ = _backend_project(monkeypatch, tmp_path, rbac=False)
    assert check.state is ProductionReadinessState.NOT_ENABLED


def test_backend_readiness_static_stage_requires_only_adapters(monkeypatch, tmp_path: Path) -> None:
    from phlo.security.backend_readiness import BackendReadinessState

    report, check, seen = _backend_project(
        monkeypatch, tmp_path, rbac=True, state=BackendReadinessState.UNAVAILABLE
    )
    assert report.stage == "static_preflight"
    assert check.state is ProductionReadinessState.PASSED
    assert check.details["backends"] == ["postgres"]
    assert seen == {}, "the static stage must not run the live adapters"


@pytest.mark.parametrize(
    ("observed", "expected"),
    [
        ("passed", ProductionReadinessState.PASSED),
        ("not_applicable", ProductionReadinessState.PASSED),
        ("unavailable", ProductionReadinessState.UNAVAILABLE),
        ("failed", ProductionReadinessState.FAILED),
    ],
)
def test_backend_readiness_live_stage_fails_closed(
    monkeypatch, tmp_path: Path, observed: str, expected
) -> None:
    from phlo.security.backend_readiness import BackendReadinessState

    report, check, seen = _backend_project(
        monkeypatch, tmp_path, rbac=True, state=BackendReadinessState(observed), live=True
    )
    assert report.stage == "runtime_attestation"
    assert check.state is expected
    assert report.passed is (expected is ProductionReadinessState.PASSED)
    # Adapters see the project's effective environment, then it is removed again.
    assert seen["POSTGRES_PASSWORD"] == "pg-secret-1"
    assert "POSTGRES_PASSWORD" not in os.environ


def test_jwks_only_verification_material_passes_authorization(monkeypatch, tmp_path: Path) -> None:
    """A JWKS URL (plus issuer/audience) is valid verification material.

    The HTTP authorization readiness check must accept a JWKS-backed path even
    when no shared JWT secret is configured, mirroring the OIDC check.
    """
    for key in (
        "PHLO_ENVIRONMENT",
        "PHLO_AUTH_DEV_MODE",
        "PHLO_AUTH_JWT_SECRET",
        "PHLO_AUTH_JWT_ISSUER",
        "PHLO_AUTH_JWT_AUDIENCE",
        "PHLO_AUTH_JWT_JWKS_URL",
        "POSTGRES_USER",
        "POSTGRES_PASSWORD",
        "MINIO_ROOT_USER",
        "MINIO_ROOT_PASSWORD",
    ):
        monkeypatch.delenv(key, raising=False)
    _write(
        tmp_path,
        (
            ".phlo/.env",
            "PHLO_ENVIRONMENT=production\nPOSTGRES_USER=lakehouse\nMINIO_ROOT_USER=object-admin\n",
        ),
        (
            ".phlo/.env.local",
            "POSTGRES_PASSWORD=pg-secret-1\nMINIO_ROOT_PASSWORD=minio-secret-1\n"
            "PHLO_AUTH_JWT_ISSUER=https://issuer.example\n"
            "PHLO_AUTH_JWT_AUDIENCE=phlo-api\n"
            "PHLO_AUTH_JWT_JWKS_URL=https://issuer.example/.well-known/jwks.json\n",
        ),
        (".phlo/docker-compose.yml", _COMPOSE),
    )
    (tmp_path / ".phlo" / ".env.local").chmod(0o600)

    report = run_production_readiness(
        plan=_plan(tmp_path, service_names=["postgres", "phlo-api"]),
        project_root=tmp_path,
        environment="production",
    )
    check = next(
        c for c in report.checks if c.id is ProductionReadinessCheckId.HTTP_AUTHORIZATION_REQUIRED
    )
    assert check.state is ProductionReadinessState.PASSED
    oidc = next(
        c for c in report.checks if c.id is ProductionReadinessCheckId.OIDC_ISSUER_AUDIENCE_JWKS
    )
    assert oidc.state is ProductionReadinessState.PASSED


def _fresh_stack(tmp_path: Path, extra_env: str = "", phlo_yaml: str = "") -> Path:
    """A production stack as `phlo services init --production` renders it, nothing opted in."""
    _write(
        tmp_path,
        (".phlo/.env", f"PHLO_ENVIRONMENT=production\nPOSTGRES_USER=phlo\n{extra_env}"),
        (".phlo/.env.local", "POSTGRES_PASSWORD=pg-secret-1\nMINIO_ROOT_PASSWORD=minio-secret-1\n"),
        (
            ".phlo/docker-compose.yml",
            "# Dev mode: false\nservices:\n  postgres:\n    image: x\n  trino:\n    image: x\n",
        ),
        ("phlo.yaml", phlo_yaml or "name: demo\n"),
    )
    (tmp_path / ".phlo" / ".env.local").chmod(0o600)
    return tmp_path


def _checks(tmp_path: Path, *, live: bool = False) -> tuple[object, dict]:
    report = run_production_readiness(
        plan=_plan(tmp_path, service_names=["postgres", "trino"]),
        project_root=tmp_path,
        environment="production",
        live=live,
    )
    return report, {c.id: c for c in report.checks}


@pytest.fixture()
def no_ambient_hardening(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (
        "PHLO_AUTH_DEV_MODE",
        "PHLO_AUTHORIZATION_MODE",
        "PHLO_AUTH_JWT_ISSUER",
        "PHLO_AUTH_JWT_AUDIENCE",
        "PHLO_AUTH_JWT_JWKS_URL",
        "PHLO_AUDIT_HMAC_KEY",
        "PHLO_SIGNATURE_HMAC_KEY",
        "PHLO_REGULATED",
        "PHLO_TLS_ENABLED",
        "POSTGRES_PASSWORD",
        "MINIO_ROOT_PASSWORD",
    ):
        monkeypatch.delenv(key, raising=False)

    class _NoPolicy:
        def load(self):
            raise FileNotFoundError("Roles config not found")

    monkeypatch.setattr("phlo.security.validation._project_rbac_loader", lambda: _NoPolicy())
    monkeypatch.setattr(
        "phlo.config.project.get_configured_authorization_backend_name", lambda: None
    )


def test_a_fresh_production_stack_passes_with_hardening_off(
    no_ambient_hardening, tmp_path: Path
) -> None:
    report, checks = _checks(_fresh_stack(tmp_path))
    assert report.passed, [c.to_dict() for c in report.checks if c.state.value == "failed"]
    off = {c.id for c in checks.values() if c.state is ProductionReadinessState.NOT_ENABLED}
    assert {
        ProductionReadinessCheckId.TLS_EXTERNAL_ENDPOINT,
        ProductionReadinessCheckId.AUDIT_KEY_BACKEND,
        ProductionReadinessCheckId.POLICY_COMPILED_VERIFICATION,
        ProductionReadinessCheckId.BACKEND_READINESS,
        ProductionReadinessCheckId.IDENTITY_WORKLOAD_QUERY,
    } <= off
    assert checks[ProductionReadinessCheckId.TLS_EXTERNAL_ENDPOINT].message.startswith("WARNING:")


@pytest.mark.parametrize(
    ("extra_env", "phlo_yaml", "expected"),
    [
        ("", "", ProductionReadinessState.NOT_ENABLED),
        # phlo-api generates its own signature key; that alone is not signed audit.
        ("PHLO_SIGNATURE_HMAC_KEY=sig\n", "", ProductionReadinessState.NOT_ENABLED),
        # init generates both keys for every project; keys alone are not audit.
        (
            "PHLO_AUDIT_HMAC_KEY=audit\nPHLO_SIGNATURE_HMAC_KEY=sig\n",
            "",
            ProductionReadinessState.NOT_ENABLED,
        ),
        ("", "name: demo\nregulated: true\n", ProductionReadinessState.FAILED),
        ("PHLO_REGULATED=true\n", "", ProductionReadinessState.FAILED),
        (
            "PHLO_SIGNATURE_HMAC_KEY=sig\n",
            "name: demo\napi:\n  audit: true\n",
            ProductionReadinessState.FAILED,
        ),
        (
            "PHLO_AUDIT_HMAC_KEY=audit\nPHLO_SIGNATURE_HMAC_KEY=sig\n",
            "name: demo\napi:\n  audit: true\n",
            ProductionReadinessState.PASSED,
        ),
    ],
    ids=[
        "off",
        "signature-only",
        "keys-without-opt-in",
        "regulated-yaml",
        "regulated-env",
        "audit-yaml-missing-key",
        "on",
    ],
)
def test_signed_audit_is_checked_once_turned_on(
    no_ambient_hardening, tmp_path: Path, extra_env: str, phlo_yaml: str, expected
) -> None:
    _, checks = _checks(_fresh_stack(tmp_path, extra_env, phlo_yaml))
    assert checks[ProductionReadinessCheckId.AUDIT_KEY_BACKEND].state is expected


def test_internal_tls_with_valid_certificates_passes(no_ambient_hardening, tmp_path: Path) -> None:
    from phlo.cli.infrastructure.tls_certs import ensure_certificates

    root = _fresh_stack(tmp_path, phlo_yaml="name: demo\ntls:\n  enabled: true\n")
    ensure_certificates(root / ".phlo" / "certs", ["postgres", "trino"])
    _, checks = _checks(root)
    tls = checks[ProductionReadinessCheckId.TLS_EXTERNAL_ENDPOINT]
    assert tls.state is ProductionReadinessState.PASSED, tls.message
    assert tls.details["services"] == ["postgres", "trino"]


def test_internal_tls_without_certificates_fails(no_ambient_hardening, tmp_path: Path) -> None:
    _, checks = _checks(_fresh_stack(tmp_path, "PHLO_TLS_ENABLED=true\n"))
    tls = checks[ProductionReadinessCheckId.TLS_EXTERNAL_ENDPOINT]
    assert tls.state is ProductionReadinessState.FAILED
    assert "ca.crt" in tls.message


def test_internal_tls_fails_when_a_serving_service_has_no_certificate(
    no_ambient_hardening, tmp_path: Path
) -> None:
    from phlo.cli.infrastructure.tls_certs import ensure_certificates

    root = _fresh_stack(tmp_path, phlo_yaml="name: demo\ntls:\n  enabled: true\n")
    (root / ".phlo" / "docker-compose.yml").write_text(
        "# Dev mode: false\nservices:\n"
        + "".join(
            f"  {name}:\n    image: x\n    volumes:\n"
            "      - type: volume\n        source: phlo-tls\n"
            f"        target: /etc/phlo/tls\n        volume:\n          subpath: {name}\n"
            for name in ("postgres", "trino")
        )
    )
    ensure_certificates(root / ".phlo" / "certs", ["postgres"])
    _, checks = _checks(root)
    tls = checks[ProductionReadinessCheckId.TLS_EXTERNAL_ENDPOINT]
    assert tls.state is ProductionReadinessState.FAILED
    assert "missing" in tls.message and "trino" in tls.message

    ensure_certificates(root / ".phlo" / "certs", ["postgres", "trino"])
    _, checks = _checks(root)
    tls = checks[ProductionReadinessCheckId.TLS_EXTERNAL_ENDPOINT]
    assert tls.state is ProductionReadinessState.PASSED, tls.message


def test_internal_tls_with_a_certificate_from_another_ca_fails(
    no_ambient_hardening, tmp_path: Path
) -> None:
    from phlo.cli.infrastructure.tls_certs import ensure_certificates

    root = _fresh_stack(tmp_path, phlo_yaml="name: demo\ntls:\n  enabled: true\n")
    certs = root / ".phlo" / "certs"
    ensure_certificates(certs, ["postgres"])
    other = tmp_path / "other-ca"
    ensure_certificates(other, ["trino"])
    (certs / "trino").mkdir(exist_ok=True)
    (certs / "trino" / "server.crt").write_bytes((other / "trino" / "server.crt").read_bytes())
    _, checks = _checks(root)
    tls = checks[ProductionReadinessCheckId.TLS_EXTERNAL_ENDPOINT]
    assert tls.state is ProductionReadinessState.FAILED
    assert "trino" in tls.message


class _JwksResponse:
    def __init__(self, payload: object, status: int = 200) -> None:
        self._payload = payload
        self.status_code = status

    def raise_for_status(self) -> None:
        import httpx

        if self.status_code >= 400:
            request = httpx.Request("GET", "https://issuer.example/jwks")
            response = httpx.Response(self.status_code, request=request)
            raise httpx.HTTPStatusError("boom", request=request, response=response)

    def json(self) -> object:
        return self._payload


_OIDC_ENV = (
    "PHLO_AUTH_JWT_ISSUER=https://issuer.example\n"
    "PHLO_AUTH_JWT_AUDIENCE=phlo-api\n"
    "PHLO_AUTH_JWT_JWKS_URL=https://issuer.example/jwks\n"
)


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (_JwksResponse({"keys": [{"kid": "a"}]}), ProductionReadinessState.PASSED),
        (_JwksResponse({"keys": []}), ProductionReadinessState.FAILED),
        (_JwksResponse({}, status=503), ProductionReadinessState.UNAVAILABLE),
    ],
    ids=["keys", "empty", "unreachable"],
)
def test_live_stage_fetches_the_identity_provider_keys(
    no_ambient_hardening, monkeypatch, tmp_path: Path, response, expected
) -> None:
    import httpx

    fetched: list[str] = []

    def _get(url, **_kwargs):
        fetched.append(url)
        return response

    monkeypatch.setattr(httpx, "get", _get)
    root = _fresh_stack(tmp_path, _OIDC_ENV)
    _, static = _checks(root)
    assert fetched == [], "the static stage never contacts the identity provider"
    assert (
        static[ProductionReadinessCheckId.OIDC_ISSUER_AUDIENCE_JWKS].state
        is ProductionReadinessState.PASSED
    )
    _, live = _checks(root, live=True)
    assert fetched == ["https://issuer.example/jwks"]
    assert live[ProductionReadinessCheckId.OIDC_ISSUER_AUDIENCE_JWKS].state is expected


def test_sign_in_chosen_in_phlo_yaml_counts_in_production(monkeypatch, tmp_path: Path) -> None:
    for name in ("PHLO_AUTH_DEV_MODE", "PHLO_AUTHORIZATION_MODE", "PHLO_AUTHENTICATION_PROVIDER"):
        monkeypatch.delenv(name, raising=False)
    no_sign_in = "authentication:\n  provider: static\n  static:\n    dev_mode: true\n"
    check = _auth_checks(tmp_path, phlo_yaml=no_sign_in)[ProductionReadinessCheckId.AUTHN_PROVIDER]
    assert check.state is ProductionReadinessState.NOT_ENABLED

    own = (
        "authentication:\n  provider: jwt\n  jwt:\n    issuer: https://id.example.com\n"
        "    audience: phlo\n    jwks_url: https://id.example.com/keys\n"
    )
    # The generated defaults file names every variable, empty when nobody set it.
    checks = _auth_checks(tmp_path, "PHLO_AUTH_JWT_ISSUER=\n", phlo_yaml=own)
    assert (
        checks[ProductionReadinessCheckId.AUTHN_PROVIDER].state is ProductionReadinessState.PASSED
    )
