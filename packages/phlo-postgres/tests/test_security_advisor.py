"""Postgres advisor reports connections that do not require TLS."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from phlo.plugins.discovery.services import ServiceDiscovery
from phlo.security.advisor import AdvisorContext, AdvisorState
from phlo.security.backend_readiness import BackendReadinessResult, BackendReadinessState

from phlo_postgres import security_readiness
from phlo_postgres.plugin import PostgresResourceProvider
from phlo_postgres.security_advisor import PostgresSecurityAdvisor


def _context(services, env=None, ports=None) -> AdvisorContext:
    return AdvisorContext(
        project_root=Path(),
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


def _depending(monkeypatch: pytest.MonkeyPatch, tls: dict[str, object]) -> None:
    """Make the stack's ``api`` need PostgreSQL, with this ``tls`` block, and ``web`` not."""
    services = {
        "api": SimpleNamespace(depends_on=["postgres"], tls=tls),
        "web": SimpleNamespace(depends_on=["api"], tls={}),
    }
    monkeypatch.setattr(ServiceDiscovery, "get_service", lambda _self, name: services.get(name))


@pytest.mark.parametrize("setting", ["true", " ON "])
def test_a_stack_with_tls_names_the_services_that_do_not_verify_it(monkeypatch, setting) -> None:
    _depending(monkeypatch, tls={})
    context = _context({"postgres", "api", "web", "unknown"}, {"PHLO_TLS_ENABLED": setting})

    (check,) = PostgresSecurityAdvisor().advise(context)

    assert check.state is AdvisorState.INFO
    assert check.details == {"services": ["api"]}


def test_a_stack_whose_services_all_verify_tls_is_fine(monkeypatch) -> None:
    _depending(monkeypatch, tls={"ca": "/certs/ca.crt"})
    context = _context({"postgres", "api", "web"}, {"PHLO_TLS_ENABLED": "true"})

    (check,) = PostgresSecurityAdvisor().advise(context)

    assert check.state is AdvisorState.OK


def test_readiness_says_what_was_seen_or_that_there_is_nothing_to_compare(monkeypatch) -> None:
    drifted = BackendReadinessResult(
        backend="postgres",
        state=BackendReadinessState.FAILED,
        reason_code="policy_drift",
        message="A grant is missing",
        evidence_source="live grants",
    )
    seen = iter([drifted, None])
    monkeypatch.setattr(security_readiness, "observe_policy_convergence", lambda _name: next(seen))

    provider = security_readiness.PostgresReadinessProvider()

    assert provider.inspect().reason_code == "policy_drift"
    assert provider.inspect().state is BackendReadinessState.NOT_APPLICABLE
