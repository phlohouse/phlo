"""Postgres advisor reports connections that do not require TLS."""

from __future__ import annotations

from pathlib import Path

from phlo.security.advisor import AdvisorContext, AdvisorState

import pytest

from phlo_postgres.plugin import PostgresResourceProvider
from phlo_postgres.security_advisor import PostgresSecurityAdvisor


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


@pytest.mark.parametrize(
    ("env", "state"),
    [
        ({}, AdvisorState.INFO),
        ({"POSTGRES_SSL_MODE": "prefer"}, AdvisorState.INFO),
        ({"POSTGRES_SSL_MODE": "disable"}, AdvisorState.INFO),
        ({"POSTGRES_SSL_MODE": "require"}, AdvisorState.OK),
        ({"POSTGRES_SSL_MODE": "verify-full"}, AdvisorState.OK),
    ],
)
def test_tls_state_follows_ssl_mode(env, state) -> None:
    (check,) = PostgresSecurityAdvisor().advise(_context({"postgres"}, env))

    assert check.state is state
    if state is AdvisorState.INFO:
        assert "POSTGRES_SSL_MODE" in (check.fix or "")


def test_not_applicable_without_postgres() -> None:
    (check,) = PostgresSecurityAdvisor().advise(_context({"minio"}))

    assert check.state is AdvisorState.NOT_APPLICABLE


def test_provider_exposes_the_advisor_capability() -> None:
    (spec,) = PostgresResourceProvider().get_security_advisor_checks()

    assert spec.name == "postgres"
    assert isinstance(spec.provider, PostgresSecurityAdvisor)
