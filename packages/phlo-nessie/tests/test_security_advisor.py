"""Nessie advisor reports catalog sign-in left off."""

from __future__ import annotations

from pathlib import Path

from phlo.security.advisor import AdvisorContext, AdvisorState

from phlo_nessie.resource_provider import NessieResourceProvider
from phlo_nessie.security_advisor import NessieSecurityAdvisor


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


def test_oidc_off_is_info_and_warn_when_exposed() -> None:
    (quiet,) = NessieSecurityAdvisor().advise(
        _context({"nessie"}, {"NESSIE_OIDC_ENABLED": "false"})
    )
    (exposed,) = NessieSecurityAdvisor().advise(
        _context({"nessie"}, {}, ports={"nessie": ("19120:19120",)})
    )

    assert quiet.state is AdvisorState.INFO
    assert "NESSIE_OIDC_ENABLED" in (quiet.fix or "")
    assert exposed.state is AdvisorState.WARN


def test_oidc_on_is_ok() -> None:
    (check,) = NessieSecurityAdvisor().advise(_context({"nessie"}, {"NESSIE_OIDC_ENABLED": "true"}))

    assert check.state is AdvisorState.OK


def test_not_applicable_without_nessie() -> None:
    (check,) = NessieSecurityAdvisor().advise(_context({"minio"}))

    assert check.state is AdvisorState.NOT_APPLICABLE


def test_provider_exposes_the_advisor_capability() -> None:
    (spec,) = NessieResourceProvider().get_security_advisor_checks()

    assert spec.name == "nessie"
    assert isinstance(spec.provider, NessieSecurityAdvisor)
