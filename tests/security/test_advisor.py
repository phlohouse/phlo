"""Security advisor reports opt-in hardening left off, read-only, never blocking.

Each test builds a tiny project on disk and runs the advisor against it, so the
assertions follow what `phlo doctor --security` reads from generated files.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from phlo.cli.commands import security_advisor as advisor
from phlo.plugins.discovery.regulated_support import REGULATED_LABEL
from phlo.plugins.discovery.services import ServiceDiscovery
from phlo.security.advisor import AdvisorCheck, AdvisorState

_REAL_PROVIDER_CHECKS = advisor._provider_checks


@pytest.fixture(autouse=True)
def _clean_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in (
        "PHLO_REGULATED",
        "PHLO_REGULATED_MODE",
        "PHLO_AUTHORIZATION_MODE",
        "PHLO_AUTHORIZATION_BACKEND",
        "PHLO_AUTH_DEV_MODE",
        "PHLO_ENVIRONMENT",
        "POSTGRES_PASSWORD",
        "MINIO_ROOT_PASSWORD",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(advisor, "_provider_checks", lambda ctx: [])


def _project(
    root: Path,
    *,
    services: dict[str, list[str]] | None = None,
    phlo_yaml: dict | None = None,
    secrets: str | None = "POSTGRES_PASSWORD=generated-1\n",
    mode: int = 0o600,
) -> Path:
    phlo_dir = root / ".phlo"
    (phlo_dir / "secrets").mkdir(parents=True, exist_ok=True)
    containers = {}
    for name, ports in (services or {}).items():
        containers[name] = {"ports": ports}
        if (definition := ServiceDiscovery().get_service(name)) and definition.regulated:
            containers[name]["labels"] = {REGULATED_LABEL: definition.regulated.label}
    compose = {"services": containers}
    (phlo_dir / "docker-compose.yml").write_text(yaml.safe_dump(compose))
    (root / "phlo.yaml").write_text(yaml.safe_dump(phlo_yaml or {"name": "lake"}))
    if secrets is not None:
        secrets_file = phlo_dir / "secrets" / ".env"
        secrets_file.write_text(secrets)
        secrets_file.chmod(mode)
    return root


def _by_id(results: list[AdvisorCheck]) -> dict[str, AdvisorCheck]:
    return {check.id: check for check in results}


def test_loopback_ports_are_ok_and_all_interface_ports_warn(tmp_path: Path) -> None:
    _project(
        tmp_path,
        services={"postgres": ["127.0.0.1:10000:5432"], "trino": ["${TRINO_PORT:-10005}:8080"]},
    )

    check = _by_id(advisor.run_advisor(tmp_path))["network.published_on_all_interfaces"]

    assert check.state is AdvisorState.WARN
    assert check.details["services"] == {"trino": ["${TRINO_PORT:-10005}:8080"]}
    assert "--publish-all-interfaces" in (check.fix or "")

    _project(tmp_path, services={"postgres": ["127.0.0.1:10000:5432", "[::1]:10001:5432"]})
    ok_check = _by_id(advisor.run_advisor(tmp_path))["network.published_on_all_interfaces"]
    assert ok_check.state is AdvisorState.OK


def test_web_ui_without_gateway_is_info_on_loopback_and_warn_when_exposed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # What each service declares under ``sign_in``, as its package would.
    declared = {"pgweb": frozenset({8081}), "postgrest": frozenset({3000})}
    monkeypatch.setattr(advisor, "_sign_in_ports", lambda name: declared.get(name, frozenset()))

    _project(tmp_path, services={"pgweb": ["127.0.0.1:8081:8081"]})
    assert _by_id(advisor.run_advisor(tmp_path))["auth.web_ui_without_sign_in"].state is (
        AdvisorState.INFO
    )

    _project(tmp_path, services={"pgweb": ["8081:8081"], "postgrest": ["127.0.0.1:3002:3000"]})
    exposed = _by_id(advisor.run_advisor(tmp_path))["auth.web_ui_without_sign_in"]
    assert exposed.state is AdvisorState.WARN
    assert exposed.details["services"] == ["pgweb", "postgrest"]
    assert exposed.fix is not None and "phlo services add oauth2-proxy" in exposed.fix

    # The gateway took pgweb's port over; PostgREST still publishes its own.
    _project(
        tmp_path,
        services={"pgweb": [], "postgrest": ["3002:3000"], "gateway": ["8081:8081"]},
    )
    partial = _by_id(advisor.run_advisor(tmp_path))["auth.web_ui_without_sign_in"]
    assert partial.state is AdvisorState.WARN
    assert partial.details["services"] == ["postgrest"]

    _project(tmp_path, services={"pgweb": [], "postgrest": [], "gateway": ["8081:8081"]})
    assert _by_id(advisor.run_advisor(tmp_path))["auth.web_ui_without_sign_in"].state is (
        AdvisorState.OK
    )

    _project(tmp_path, services={"postgres": ["127.0.0.1:1:5432"]})
    assert _by_id(advisor.run_advisor(tmp_path))["auth.web_ui_without_sign_in"].state is (
        AdvisorState.NOT_APPLICABLE
    )


def test_sign_in_ports_come_from_the_service_definitions() -> None:
    assert 8081 in advisor._sign_in_ports("pgweb")
    assert 3000 in advisor._sign_in_ports("postgrest")
    assert 8080 in advisor._sign_in_ports("hasura")
    assert advisor._sign_in_ports("postgres") == frozenset()


@pytest.mark.parametrize(
    ("phlo_yaml", "state"),
    [
        ({}, AdvisorState.INFO),
        ({"api": {"authorization": {"mode": "optional", "backend": "default"}}}, AdvisorState.INFO),
        ({"api": {"authorization": {"mode": "required"}}}, AdvisorState.INFO),
        ({"api": {"authorization": {"mode": "required", "backend": "default"}}}, AdvisorState.OK),
        (
            {
                "api": {"authorization": {"mode": "optional"}},
                "services": {"phlo-api": {"authorization": {"mode": "required", "backend": "opa"}}},
            },
            AdvisorState.OK,
        ),
    ],
)
def test_http_authorization_needs_required_mode_and_a_backend(
    tmp_path: Path, phlo_yaml: dict, state: AdvisorState
) -> None:
    _project(tmp_path, services={"phlo-api": ["127.0.0.1:4000:4000"]}, phlo_yaml=phlo_yaml)

    assert _by_id(advisor.run_advisor(tmp_path))["auth.http_authorization_optional"].state is state


def test_http_authorization_reads_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path, services={"phlo-api": ["127.0.0.1:4000:4000"]})
    monkeypatch.setenv("PHLO_AUTHORIZATION_MODE", "required")
    monkeypatch.setenv("PHLO_AUTHORIZATION_BACKEND", "default")

    assert _by_id(advisor.run_advisor(tmp_path))["auth.http_authorization_optional"].state is (
        AdvisorState.OK
    )


def test_http_authorization_is_not_applicable_without_the_api(tmp_path: Path) -> None:
    _project(tmp_path, services={"postgres": ["127.0.0.1:1:5432"]})

    assert _by_id(advisor.run_advisor(tmp_path))["auth.http_authorization_optional"].state is (
        AdvisorState.NOT_APPLICABLE
    )


def test_plaintext_secrets_suggest_encrypt_only_when_the_command_exists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path, services={"postgres": ["127.0.0.1:1:5432"]})

    monkeypatch.setattr(advisor, "_secrets_encrypt_available", lambda: False)
    without = _by_id(advisor.run_advisor(tmp_path))["secrets.plaintext_at_rest"]
    assert without.state is AdvisorState.INFO
    assert without.fix is None

    monkeypatch.setattr(advisor, "_secrets_encrypt_available", lambda: True)
    with_command = _by_id(advisor.run_advisor(tmp_path))["secrets.plaintext_at_rest"]
    assert with_command.fix == "Encrypt them with `phlo secrets encrypt`."

    (tmp_path / ".phlo" / "secrets.sops.env").write_text("ENC[...]\n")
    both = _by_id(advisor.run_advisor(tmp_path))["secrets.plaintext_at_rest"]
    assert both.state is AdvisorState.WARN
    assert "both exist" in both.message

    (tmp_path / ".phlo" / "secrets" / ".env").unlink()
    assert _by_id(advisor.run_advisor(tmp_path))["secrets.plaintext_at_rest"].state is (
        AdvisorState.OK
    )


def test_secrets_encrypt_detection_follows_the_running_cli() -> None:
    import click

    @click.group()
    def fake_cli() -> None: ...

    assert advisor._secrets_encrypt_available() is False
    with click.Context(fake_cli):
        assert advisor._secrets_encrypt_available() is False

    @fake_cli.group("secrets")
    def secrets_group() -> None: ...

    with click.Context(fake_cli):
        assert advisor._secrets_encrypt_available() is False

    @secrets_group.command("encrypt")
    def encrypt() -> None: ...

    with click.Context(fake_cli):
        assert advisor._secrets_encrypt_available() is True


def test_loose_secrets_permissions_warn(tmp_path: Path) -> None:
    _project(tmp_path, services={"postgres": ["127.0.0.1:1:5432"]}, mode=0o640)

    check = _by_id(advisor.run_advisor(tmp_path))["secrets.file_permissions"]

    assert check.state is AdvisorState.WARN
    assert check.details == {"mode": "0640"}
    assert check.fix == "Run `chmod 600 .phlo/secrets/.env`."


def test_missing_secrets_file_is_not_applicable(tmp_path: Path) -> None:
    _project(tmp_path, services={"postgres": ["127.0.0.1:1:5432"]}, secrets=None)

    results = _by_id(advisor.run_advisor(tmp_path))

    assert results["secrets.file_permissions"].state is AdvisorState.NOT_APPLICABLE
    assert results["secrets.plaintext_at_rest"].state is AdvisorState.NOT_APPLICABLE


def test_regulated_mode_off_is_info_and_on_is_ok(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path, services={"postgres": ["127.0.0.1:1:5432"]})
    assert _by_id(advisor.run_advisor(tmp_path))["mode.regulated_off"].state is AdvisorState.INFO

    _project(tmp_path, services={"postgres": ["127.0.0.1:1:5432"]}, phlo_yaml={"regulated": True})
    assert _by_id(advisor.run_advisor(tmp_path))["mode.regulated_off"].state is AdvisorState.OK

    _project(tmp_path, services={"postgres": ["127.0.0.1:1:5432"]})
    monkeypatch.setenv("PHLO_REGULATED", "true")
    assert _by_id(advisor.run_advisor(tmp_path))["mode.regulated_off"].state is AdvisorState.OK


def test_local_dev_sign_in_is_detected_from_the_project_config(tmp_path: Path) -> None:
    dev = {"authentication": {"provider": "static", "static": {"enabled": True, "dev_mode": True}}}
    _project(tmp_path, services={"phlo-api": ["127.0.0.1:4000:4000"]}, phlo_yaml=dev)
    assert (
        _by_id(advisor.run_advisor(tmp_path))["auth.local_dev_sign_in"].state is AdvisorState.INFO
    )

    _project(tmp_path, services={"phlo-api": ["4000:4000"]}, phlo_yaml=dev)
    assert (
        _by_id(advisor.run_advisor(tmp_path))["auth.local_dev_sign_in"].state is AdvisorState.WARN
    )

    _project(
        tmp_path,
        services={"phlo-api": ["127.0.0.1:4000:4000"]},
        phlo_yaml={"services": {"phlo-api": {"environment": {"PHLO_AUTH_DEV_MODE": "true"}}}},
    )
    assert (
        _by_id(advisor.run_advisor(tmp_path))["auth.local_dev_sign_in"].state is AdvisorState.INFO
    )

    _project(tmp_path, services={"phlo-api": ["127.0.0.1:4000:4000"]})
    assert _by_id(advisor.run_advisor(tmp_path))["auth.local_dev_sign_in"].state is AdvisorState.OK


def test_bundled_default_passwords_warn_and_name_the_variables(tmp_path: Path) -> None:
    _project(
        tmp_path,
        services={"postgres": ["127.0.0.1:1:5432"]},
        secrets="POSTGRES_PASSWORD=phlo\nMINIO_ROOT_PASSWORD=generated-2\n",
    )

    check = _by_id(advisor.run_advisor(tmp_path))["secrets.bundled_default_passwords"]

    assert check.state is AdvisorState.WARN
    assert check.details == {"variables": ["POSTGRES_PASSWORD"]}


def test_bundled_defaults_match_the_ones_init_rejects_in_production() -> None:
    from phlo.cli.commands.services.init import _PRODUCTION_PASSWORD_DEFAULTS

    assert advisor.BUNDLED_DEFAULT_PASSWORDS == _PRODUCTION_PASSWORD_DEFAULTS


def test_services_blocked_in_regulated_mode_are_info_until_regulated_is_on(tmp_path: Path) -> None:
    _project(tmp_path, services={"pgweb": ["127.0.0.1:8081:8081"], "postgres": []})
    info = _by_id(advisor.run_advisor(tmp_path))["mode.services_unsupported_in_regulated"]
    assert info.state is AdvisorState.INFO
    assert info.details["services"] == ["pgweb"]
    assert "PostgreSQL" in info.details["reasons"]["pgweb"]

    _project(
        tmp_path,
        services={"pgweb": ["127.0.0.1:8081:8081"], "postgres": []},
        phlo_yaml={"regulated": True},
    )
    warn = _by_id(advisor.run_advisor(tmp_path))["mode.services_unsupported_in_regulated"]
    assert warn.state is AdvisorState.WARN


@pytest.mark.parametrize(
    ("regulated", "state"), [(True, AdvisorState.WARN), (False, AdvisorState.NOT_APPLICABLE)]
)
def test_regulated_mode_cannot_work_without_containers(
    tmp_path: Path, regulated: bool, state: AdvisorState
) -> None:
    _project(
        tmp_path,
        phlo_yaml={"regulated": regulated, "infrastructure": {"container_backend": "none"}},
    )
    check = _by_id(advisor.run_advisor(tmp_path))["mode.services_unsupported_in_regulated"]
    assert check.state is state
    assert "containers" in check.message


def test_a_project_without_generated_files_still_reports(tmp_path: Path) -> None:
    results = _by_id(advisor.run_advisor(tmp_path))

    assert results["network.published_on_all_interfaces"].state is AdvisorState.NOT_APPLICABLE
    assert results["mode.regulated_off"].state is AdvisorState.INFO


def test_running_the_advisor_changes_nothing(tmp_path: Path) -> None:
    _project(tmp_path, services={"trino": ["8080:8080"]}, mode=0o644)
    before = {p: (p.read_bytes(), p.stat().st_mode) for p in tmp_path.rglob("*") if p.is_file()}

    advisor.run_advisor(tmp_path)

    after = {p: (p.read_bytes(), p.stat().st_mode) for p in tmp_path.rglob("*") if p.is_file()}
    assert after == before


def test_a_failing_core_check_is_reported_and_the_rest_still_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path, services={"postgres": ["127.0.0.1:1:5432"]})

    def broken(ctx: object) -> AdvisorCheck:
        raise RuntimeError("boom")

    monkeypatch.setattr(advisor, "CORE_CHECKS", (broken, *advisor.CORE_CHECKS))

    results = advisor.run_advisor(tmp_path)

    failed = _by_id(results)["advisor.broken"]
    assert failed.state is AdvisorState.INFO
    assert "boom" in failed.message
    assert "mode.regulated_off" in _by_id(results)


def test_provider_checks_come_from_the_capability_family(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from phlo.capabilities.registry import CapabilityRegistry
    from phlo.capabilities.specs import SecurityAdvisorSpec

    class Provider:
        def advise(self, context: advisor.AdvisorContext) -> list[AdvisorCheck]:
            return [
                advisor.finding(
                    "demo.tls",
                    AdvisorState.INFO,
                    f"saw {sorted(context.services)}",
                    "Set DEMO_TLS: 'on' under env: in phlo.yaml.",
                    source="demo",
                )
            ]

    class Broken:
        def advise(self, context: advisor.AdvisorContext) -> list[AdvisorCheck]:
            raise RuntimeError("provider failed")

    registry = CapabilityRegistry()
    registry.register("security_advisor", SecurityAdvisorSpec(name="demo", provider=Provider()))
    registry.register("security_advisor", SecurityAdvisorSpec(name="broken", provider=Broken()))
    monkeypatch.setattr("phlo.application.discovery.discover_capabilities", lambda: None)
    monkeypatch.setattr("phlo.capabilities.registry.get_capability_registry", lambda: registry)
    monkeypatch.setattr(advisor, "_provider_checks", _REAL_PROVIDER_CHECKS)
    _project(tmp_path, services={"postgres": ["127.0.0.1:1:5432"]})

    results = _by_id(advisor.run_advisor(tmp_path))

    assert results["demo.tls"].source == "demo"
    assert results["demo.tls"].details == {}
    assert "postgres" in results["demo.tls"].message
    assert results["advisor.provider.broken"].state is AdvisorState.INFO
    assert "provider failed" in results["advisor.provider.broken"].message


def test_json_output_uses_the_shared_envelope(tmp_path: Path) -> None:
    _project(tmp_path, services={"trino": ["8080:8080"]})

    document = json.loads(advisor.render_json(advisor.run_advisor(tmp_path)))

    assert document["schema_version"] == 1
    assert document["status"] == "success"
    assert document["errors"] == []
    assert document["data"]["summary"]["warn"] == len(document["warnings"]) >= 1
    ids = [check["id"] for check in document["data"]["checks"]]
    assert "network.published_on_all_interfaces" in ids


def test_terminal_output_lists_every_check_with_its_fix(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _project(tmp_path, services={"trino": ["8080:8080"]})

    advisor.print_report(advisor.run_advisor(tmp_path))
    text = capsys.readouterr().out

    assert "  network.published_on_all_interfaces\n" in text
    assert "Fix: Regenerate without `--publish-all-interfaces`" in text
    assert "left out" in text


def test_has_warnings_only_counts_warn() -> None:
    info = advisor.finding("a", AdvisorState.INFO, "m")
    warn = advisor.finding("b", AdvisorState.WARN, "m")

    assert not advisor.has_warnings([info, advisor.ok("c", "m")])
    assert advisor.has_warnings([info, warn])


def test_a_finding_must_be_info_or_warn() -> None:
    with pytest.raises(ValueError, match="info or warn"):
        advisor.finding("a", AdvisorState.OK, "m")


def test_installed_provider_packages_contribute_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(advisor, "_provider_checks", _REAL_PROVIDER_CHECKS)
    _project(
        tmp_path,
        services={name: [] for name in ("minio", "nessie", "postgres", "trino")},
    )

    results = _by_id(advisor.run_advisor(tmp_path))

    for check_id, source in (
        ("minio.audit_logging", "minio"),
        ("nessie.authentication", "nessie"),
        ("postgres.tls", "postgres"),
        ("trino.authentication", "trino"),
    ):
        assert results[check_id].source == source
        assert results[check_id].state is AdvisorState.INFO


def test_plaintext_secrets_message_does_not_claim_a_file_mode(tmp_path: Path) -> None:
    _project(tmp_path, services={"postgres": ["127.0.0.1:1:5432"]}, mode=0o640)

    results = _by_id(advisor.run_advisor(tmp_path))

    assert "0600" not in results["secrets.plaintext_at_rest"].message
    assert results["secrets.file_permissions"].details == {"mode": "0640"}


def test_backup_remote_check_info_when_off_ok_when_on(tmp_path: Path) -> None:
    _project(tmp_path, services={"postgres": ["127.0.0.1:1:5432"]})
    assert (
        _by_id(advisor.run_advisor(tmp_path))["backup.remote_hardening"].state is AdvisorState.INFO
    )

    remote = {"endpoint": "https://s3.example.com", "bucket": "b"}
    _project(
        tmp_path,
        services={"postgres": ["127.0.0.1:1:5432"]},
        phlo_yaml={"backup": {"remote": remote}},
    )
    assert (
        _by_id(advisor.run_advisor(tmp_path))["backup.remote_hardening"].state is AdvisorState.INFO
    )

    hardened = {**remote, "encryption": "sse-s3", "object_lock": {"mode": "governance", "days": 7}}
    _project(
        tmp_path,
        services={"postgres": ["127.0.0.1:1:5432"]},
        phlo_yaml={"backup": {"remote": hardened}},
    )
    check = _by_id(advisor.run_advisor(tmp_path))["backup.remote_hardening"]
    assert check.state is AdvisorState.OK


def test_retention_check_info_when_off_ok_when_configured(tmp_path: Path) -> None:
    _project(tmp_path, services={"postgres": ["127.0.0.1:1:5432"]})
    check = _by_id(advisor.run_advisor(tmp_path))["data.retention"]
    assert check.state is AdvisorState.INFO
    assert "phlo retention run --dry-run" in (check.fix or "")

    _project(
        tmp_path,
        services={"postgres": ["127.0.0.1:1:5432"]},
        phlo_yaml={"retention": {"raw.events": {"column": "ts", "keep": "400d"}}},
    )
    assert _by_id(advisor.run_advisor(tmp_path))["data.retention"].state is AdvisorState.OK

    pipelines = tmp_path / "domains"
    pipelines.mkdir()
    (pipelines / "events.py").write_text(
        "@ingest(retention={'column': 'ts', 'keep': '1d'})\ndef f(): ...\n"
    )
    _project(tmp_path, services={"postgres": ["127.0.0.1:1:5432"]})
    assert _by_id(advisor.run_advisor(tmp_path))["data.retention"].state is AdvisorState.OK


def test_access_policies_check_info_when_off_ok_when_enforced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path, services={"postgres": ["127.0.0.1:1:5432"]})
    check = _by_id(advisor.run_advisor(tmp_path))["data.access_policies"]
    assert check.state is AdvisorState.INFO
    assert "phlo authz personal-data" in (check.fix or "")

    policy = {"table": "s.t", "users": ["a"], "row_filter": "x = 1"}
    _project(
        tmp_path,
        services={"postgres": ["127.0.0.1:1:5432"]},
        phlo_yaml={"access_policies": [policy]},
    )
    # The installed engine (phlo-trino in this workspace) declares the capability.
    assert _by_id(advisor.run_advisor(tmp_path))["data.access_policies"].state is AdvisorState.OK

    monkeypatch.setattr(
        "phlo.capabilities.registry.CapabilityRegistry.list", lambda self, family: []
    )
    check = _by_id(advisor.run_advisor(tmp_path))["data.access_policies"]
    assert check.state is AdvisorState.WARN
    assert "access_policy_enforcer" in check.message


def test_access_policies_check_warns_about_read_users_outside_allow_lists(
    tmp_path: Path,
) -> None:
    query_auth = {
        "enabled": True,
        "users": [
            {"user": "analyst_a", "access": "read"},
            {"user": "analyst_b", "access": "read"},
            {"user": "loader", "access": "write"},
        ],
    }
    allow_b = {"users": ["analyst_b"], "tables": ["sales.orders"]}
    _project(
        tmp_path,
        services={"postgres": ["127.0.0.1:1:5432"]},
        phlo_yaml={"query_auth": query_auth, "access_policies": [allow_b]},
    )
    check = _by_id(advisor.run_advisor(tmp_path))["data.access_policies"]
    assert check.state is AdvisorState.WARN
    assert "analyst_a" in check.message and "loader" not in check.message
    assert "tables: []" in (check.fix or "")

    _project(
        tmp_path,
        services={"postgres": ["127.0.0.1:1:5432"]},
        phlo_yaml={
            "query_auth": query_auth,
            "access_policies": [allow_b, {"users": ["analyst_a"], "tables": []}],
        },
    )
    assert _by_id(advisor.run_advisor(tmp_path))["data.access_policies"].state is AdvisorState.OK
