"""Trino advisor reports missing authentication and plain HTTP."""

from __future__ import annotations

from pathlib import Path

from phlo.security.advisor import AdvisorContext, AdvisorState

from phlo_trino.plugin import TrinoResourceProvider
from phlo_trino.security_advisor import TrinoSecurityAdvisor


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


def _states(env, ports=None):
    checks = TrinoSecurityAdvisor().advise(_context({"trino"}, env, ports))
    return {c.id: c for c in checks}


def test_default_trino_has_no_authentication_and_plain_http() -> None:
    checks = _states({})

    assert checks["trino.authentication"].state is AdvisorState.INFO
    # The fix names what phlo supports, not a setting it never applied.
    assert "TRINO_AUTH_TYPE" not in (checks["trino.authentication"].fix or "")
    assert checks["trino.https"].state is AdvisorState.INFO
    assert "--tls" in (checks["trino.https"].fix or "")


def test_missing_authentication_warns_when_ports_are_exposed() -> None:
    checks = _states({}, ports={"trino": ("8080:8080",)})

    assert checks["trino.authentication"].state is AdvisorState.WARN


def test_dead_trino_settings_no_longer_count_as_hardening() -> None:
    checks = _states({"TRINO_AUTH_TYPE": "OAUTH2", "TRINO_HTTPS_ENABLED": "true"})

    assert checks["trino.authentication"].state is AdvisorState.INFO
    assert checks["trino.https"].state is AdvisorState.INFO


def test_query_sign_in_is_authentication() -> None:
    checks = _states({"PHLO_QUERY_AUTH": "true"}, ports={"trino": ("8080:8080",)})

    assert checks["trino.authentication"].state is AdvisorState.OK


def test_missing_authentication_points_to_query_sign_in() -> None:
    assert "--query-auth" in (_states({})["trino.authentication"].fix or "")


def test_internal_tls_is_https() -> None:
    assert _states({"PHLO_TLS_ENABLED": "true"})["trino.https"].state is AdvisorState.OK


def test_not_applicable_without_trino() -> None:
    (check,) = TrinoSecurityAdvisor().advise(_context({"minio"}))

    assert check.state is AdvisorState.NOT_APPLICABLE


def test_provider_exposes_the_advisor_capability() -> None:
    (spec,) = TrinoResourceProvider().get_security_advisor_checks()

    assert spec.name == "trino"
    assert isinstance(spec.provider, TrinoSecurityAdvisor)


def _guardrails(project):
    context = _context({"trino"})
    context = AdvisorContext(**{**context.__dict__, "project": project})
    return {c.id: c for c in TrinoSecurityAdvisor().advise(context)}["trino.query_guardrails"]


def test_missing_query_guardrails_is_info_pointing_at_the_key() -> None:
    check = _guardrails({})

    assert check.state is AdvisorState.INFO
    assert "trino.guardrails" in (check.fix or "")


def test_configured_query_guardrails_are_ok() -> None:
    assert _guardrails({"trino": {"guardrails": {"query_max_run_time": "30m"}}}).state is (
        AdvisorState.OK
    )


def test_invalid_query_guardrails_warn() -> None:
    check = _guardrails({"trino": {"guardrails": {"query_max_run_time": "soon"}}})

    assert check.state is AdvisorState.WARN
    assert "query_max_run_time" in check.message


def _audit(project):
    context = AdvisorContext(**{**_context({"trino"}).__dict__, "project": project})
    return {c.id: c for c in TrinoSecurityAdvisor().advise(context)}["trino.query_audit_log"]


def test_missing_query_audit_log_is_info_pointing_at_the_key() -> None:
    check = _audit({})

    assert check.state is AdvisorState.INFO
    assert "trino.audit_log" in (check.fix or "")


def test_configured_query_audit_log_is_ok() -> None:
    assert _audit({"trino": {"audit_log": True}}).state is AdvisorState.OK
    assert _audit({"trino": {"audit_log": {"retention_days": 30}}}).state is AdvisorState.OK


def test_invalid_query_audit_log_warns() -> None:
    check = _audit({"trino": {"audit_log": {"retention_days": 0}}})

    assert check.state is AdvisorState.WARN
    assert "retention_days" in check.message


def test_preview_only_guardrails_do_not_count_for_the_main_trino() -> None:
    check = _guardrails({"trino": {"guardrails": {"preview": {"query_max_run_time": "60s"}}}})

    assert check.state is AdvisorState.INFO
    assert "trino.guardrails" in (check.fix or "")
