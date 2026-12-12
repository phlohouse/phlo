"""Opt-in query sign-in: Trino accepts only the stack's identities (query_auth)."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from phlo.config.query_auth import project_query_auth_enabled, query_auth_enabled
from phlo.plugins.compose.generator import ComposeGenerator
from phlo.plugins.compose.query_auth import (
    IDENTITIES_CONFIG,
    apply_query_auth,
    parse_query_identity,
    query_identities,
)
from phlo.plugins.compose.tls import apply_tls
from phlo.plugins.discovery import ServiceDiscovery

STACK = ("postgres", "minio", "nessie", "trino", "dagster", "phlo-api", "superset")


def _services(*names: str):
    discovery = ServiceDiscovery()
    return discovery, [discovery.get_service(name) for name in names]


def _render(services, tmp_path: Path, discovery, **env: str) -> dict:
    phlo_dir = tmp_path / ".phlo"
    phlo_dir.mkdir(exist_ok=True)
    text = ComposeGenerator(discovery, host_identity=(1000, 1000)).generate_compose(
        services,
        phlo_dir,
        env_values={"POSTGRES_PASSWORD": "pw", "MINIO_ROOT_PASSWORD": "pw", **env},
    )
    return yaml.safe_load(text)


def test_the_switch_reads_phlo_yaml_and_the_environment() -> None:
    assert not project_query_auth_enabled({})
    assert not project_query_auth_enabled({"query_auth": {"enabled": False}})
    assert project_query_auth_enabled({"query_auth": {"enabled": True}})
    # phlo.yaml takes only the block form, so a bare true is not the switch.
    assert not project_query_auth_enabled({"query_auth": True})
    assert query_auth_enabled({"PHLO_QUERY_AUTH": "true"})
    assert not query_auth_enabled({})


def test_off_leaves_every_service_untouched() -> None:
    _, services = _services(*STACK)
    assert apply_query_auth(services, False) is services


def test_each_stack_client_declares_its_own_identity_and_access() -> None:
    _, services = _services(*STACK)
    identities = {identity.user: identity for identity in query_identities(services)}
    assert {user: identity.access for user, identity in identities.items()} == {
        "admin": "write",
        "${DAGSTER_TRINO_USER:-phlo-dagster}": "write",
        "${PHLO_API_TRINO_USER:-phlo-api}": "write",
        "superset": "read",
    }
    assert identities["superset"].password == "SUPERSET_TRINO_PASSWORD"


def test_trino_gets_every_identity_as_a_root_only_file_never_its_environment(tmp_path) -> None:
    discovery, services = _services(*STACK)
    overlaid = apply_query_auth(apply_tls(services, True), True)
    rendered = _render(overlaid, tmp_path, discovery, PHLO_QUERY_AUTH="true")
    trino = rendered["services"]["trino"]

    assert trino["environment"]["PHLO_QUERY_AUTH"] == "true"
    mount = next(item for item in trino["configs"] if item["source"] == IDENTITIES_CONFIG)
    assert mount == {
        "source": IDENTITIES_CONFIG,
        "target": "/run/secrets/phlo-query-identities",
        "uid": "0",
        "gid": "0",
        "mode": 0o400,
    }
    lines = rendered["configs"][IDENTITIES_CONFIG]["content"].splitlines()
    assert "superset\tread\t${SUPERSET_TRINO_PASSWORD:?" in "\n".join(lines)
    assert len(lines) == 4
    # Passwords stay Compose references; no client receives another's password.
    assert "TRINO_PASSWORD" not in json.dumps(trino["environment"])
    for name in ("dagster", "phlo-api", "superset"):
        assert IDENTITIES_CONFIG not in json.dumps(rendered["services"][name])


def test_clients_receive_their_password_only_when_sign_in_is_on(tmp_path) -> None:
    discovery, services = _services(*STACK)
    on = _render(
        apply_query_auth(apply_tls(services, True), True),
        tmp_path,
        discovery,
        PHLO_QUERY_AUTH="true",
    )
    dagster = on["configs"]["dagster-secret-env"]["content"]
    assert "TRINO_PASSWORD=${DAGSTER_TRINO_PASSWORD:?" in dagster
    assert (
        "TRINO_PASSWORD=${PHLO_API_TRINO_PASSWORD:?"
        in on["configs"]["phlo-api-secret-env"]["content"]
    )

    off = _render(apply_tls(services, True), tmp_path, discovery)
    assert "TRINO_PASSWORD" not in off["configs"]["dagster-secret-env"]["content"]
    assert IDENTITIES_CONFIG not in off.get("configs", {})


def test_sign_in_with_no_engine_that_checks_passwords_is_refused() -> None:
    _, services = _services("postgres", "dagster")
    with pytest.raises(ValueError, match="no enabled service checks query passwords"):
        apply_query_auth(services, True)


@pytest.mark.parametrize(
    ("declared", "message"),
    (
        ({"user": "x", "access": "admin", "password": "DAGSTER_TRINO_PASSWORD"}, "read or write"),
        ({"user": "Bad User", "access": "read", "password": "DAGSTER_TRINO_PASSWORD"}, "user"),
        ({"user": "x", "access": "read", "password": "DAGSTER_PORT"}, "secret"),
        ({"user": "x", "access": "read"}, "takes user, access, password"),
        (
            {"user": "x", "access": "read", "password": "DAGSTER_TRINO_PASSWORD", "when": "on"},
            "phlo.yaml setting",
        ),
    ),
)
def test_a_malformed_identity_is_refused(declared, message) -> None:
    _, (dagster,) = _services("dagster")
    with pytest.raises(ValueError, match=message):
        parse_query_identity(replace(dagster, query_identity=declared))


def test_two_services_cannot_claim_one_user() -> None:
    _, (dagster, api) = _services("dagster", "phlo-api")
    clash = replace(api, query_identity={**api.query_identity, "user": "admin"})
    admin = replace(dagster, query_identity={**dagster.query_identity, "user": "admin"})
    with pytest.raises(ValueError, match="declared by both"):
        query_identities([admin, clash])


def test_init_records_query_auth_and_the_tls_it_needs(tmp_path) -> None:
    from phlo.cli.commands.services.init import _record_query_auth

    config_file = tmp_path / "phlo.yaml"
    config_file.write_text("name: demo\ntls:\n  ca_days: 30\n", encoding="utf-8")

    _record_query_auth(config_file, requested=True)
    _record_query_auth(config_file, requested=True)

    config = yaml.safe_load(config_file.read_text(encoding="utf-8"))
    assert config["query_auth"] == {"enabled": True}
    assert config["tls"] == {"ca_days": 30, "enabled": True}


def test_init_without_the_flag_records_nothing(tmp_path) -> None:
    from phlo.cli.commands.services.init import _record_query_auth

    config_file = tmp_path / "phlo.yaml"
    config_file.write_text("name: demo\n", encoding="utf-8")

    _record_query_auth(config_file, requested=False)

    assert config_file.read_text(encoding="utf-8") == "name: demo\n"


def test_the_reader_identity_exists_only_when_phlo_yaml_asks_for_it() -> None:
    _, services = _services(*STACK)
    users = {identity.user: identity.access for identity in query_identities(services)}
    assert "phlo-reader" not in users
    config = {"connect": {"reader": True}}
    users = {identity.user: identity.access for identity in query_identities(services, config)}
    assert users["phlo-reader"] == "read"
    assert users["admin"] == "write"


def test_the_engine_gets_the_reader_only_with_connect_reader(tmp_path) -> None:
    discovery, services = _services(*STACK)
    tls = apply_tls(services, True)

    def identities(config):
        overlaid = apply_query_auth(tls, True, config)
        compose = _render(overlaid, tmp_path, discovery)
        return compose["configs"][IDENTITIES_CONFIG]["content"]

    assert "phlo-reader" not in identities({})
    content = identities({"connect": {"reader": True}})
    assert "phlo-reader\tread\t${TRINO_READER_PASSWORD:?" in content
