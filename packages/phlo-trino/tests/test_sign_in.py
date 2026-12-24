"""Tests for the Trino side of the opt-in query sign-in (``query_auth``).

Covers the generated Trino files, the access rules for signed-in identities,
the TLS base the generated coordinator properties start from, and how a client
process picks its credentials.
"""

from __future__ import annotations

import json

import pytest

from phlo_trino.access_control import (
    ACCESS_CONTROL_JSON,
    ACCESS_CONTROL_PROPERTIES,
    PEOPLE,
    READ_GROUP,
    WRITE_GROUP,
    generate_service_files,
)
from phlo_trino.guardrails import CONFIG_PROPERTIES, bundled_config_properties
from phlo_trino.settings import TrinoSettings
from phlo_trino.sign_in import GROUP_PROVIDER, PASSWORD_AUTHENTICATOR, with_query_auth

SIGNED_IN = {"tls": {"enabled": True}, "query_auth": {"enabled": True}}


def test_off_removes_stale_sign_in_files_and_keeps_the_rest() -> None:
    generated = with_query_auth({}, {CONFIG_PROPERTIES: "x=1\n"})

    assert generated == {
        CONFIG_PROPERTIES: "x=1\n",
        PASSWORD_AUTHENTICATOR: None,
        GROUP_PROVIDER: None,
    }


def test_on_takes_passwords_over_the_https_config() -> None:
    generated = with_query_auth(SIGNED_IN, {})

    config = generated[CONFIG_PROPERTIES]
    assert config is not None
    assert "http-server.https.enabled=true" in config
    assert config.rstrip().endswith("http-server.authentication.type=PASSWORD")
    assert "file.password-file=/run/phlo-query-auth/password.db" in str(
        generated[PASSWORD_AUTHENTICATOR]
    )
    assert "file.group-file=/run/phlo-query-auth/groups.txt" in str(generated[GROUP_PROVIDER])


def test_on_keeps_guardrail_limits_already_rendered() -> None:
    generated = with_query_auth(SIGNED_IN, {CONFIG_PROPERTIES: "query.max-memory=2GB\n"})

    assert generated[CONFIG_PROPERTIES] is not None
    assert generated[CONFIG_PROPERTIES].startswith("query.max-memory=2GB\n")


def test_tls_projects_start_from_the_https_coordinator_properties() -> None:
    assert "http-server.https.enabled=true" in bundled_config_properties({"tls": {"enabled": True}})
    assert "http-server.https.enabled" not in bundled_config_properties({})


def test_signed_in_rules_limit_each_identity_to_its_access() -> None:
    files = generate_service_files(SIGNED_IN)

    assert "access-control.name=file" in str(files[ACCESS_CONTROL_PROPERTIES])
    rules = json.loads(str(files[ACCESS_CONTROL_JSON]))
    assert rules["catalogs"] == [
        {"group": WRITE_GROUP, "allow": "owner"},
        {"group": READ_GROUP, "allow": "read-only"},
        {"user": PEOPLE, "allow": "all"},
        {"allow": "none"},
    ]
    assert {"group": READ_GROUP, "privileges": ["SELECT"]} in rules["tables"]
    # Only the API acts for people. Others act as themselves, whatever they are called.
    assert rules["impersonation"] == [
        {"original_user": r"phlo\-api", "new_user": PEOPLE, "allow": True},
        {"original_user": ".*", "new_user": PEOPLE, "allow": False},
        {"original_user": "(.*)", "new_user": "$1", "allow": True},
    ]
    # Trino matches system_information rules by user or role only.
    assert all("group" not in rule for rule in rules["system_information"])


def test_access_policies_come_before_the_signed_in_table_rules() -> None:
    config = {
        **SIGNED_IN,
        "access_policies": [
            {"table": "gold.patients", "users": ["superset"], "column_masks": {"email": "'***'"}}
        ],
    }
    rules = json.loads(str(generate_service_files(config)[ACCESS_CONTROL_JSON]))

    assert rules["tables"][0].get("user") == "superset"
    assert rules["tables"][-2] == {"group": READ_GROUP, "privileges": ["SELECT"]}
    # What is hidden from a person comes before the rule that lets them change tables.
    people = [rule for rule in rules["tables"] if rule.get("user") == PEOPLE]
    assert [rule["privileges"] for rule in people[:2]] == [[], ["SELECT"]]
    assert "INSERT" in people[-1]["privileges"]


def test_the_api_acts_for_people_under_the_name_it_was_given() -> None:
    config = {**SIGNED_IN, "env": {"PHLO_API_TRINO_USER": "front-desk"}}
    rules = json.loads(str(generate_service_files(config)[ACCESS_CONTROL_JSON]))

    assert rules["impersonation"][0]["original_user"] == r"front\-desk"


def test_without_either_block_only_stale_files_are_removed() -> None:
    assert generate_service_files({}) == {
        ACCESS_CONTROL_PROPERTIES: None,
        ACCESS_CONTROL_JSON: None,
    }


def _settings(monkeypatch: pytest.MonkeyPatch, **env: str) -> TrinoSettings:
    for name in ("PHLO_QUERY_AUTH", "TRINO_USER", "TRINO_PASSWORD", "TRINO_ADMIN_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    return TrinoSettings()


def test_no_sign_in_needs_no_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _settings(monkeypatch)

    assert settings.trino_credentials() is None
    assert settings.trino_signed_in_user("phlo") == "phlo"


def test_a_service_signs_in_as_its_own_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _settings(
        monkeypatch, PHLO_QUERY_AUTH="true", TRINO_USER="phlo-dagster", TRINO_PASSWORD="s" * 24
    )

    assert settings.trino_credentials() == ("phlo-dagster", "s" * 24)
    assert settings.trino_signed_in_user("phlo") == "phlo-dagster"


def test_the_cli_falls_back_to_the_admin_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _settings(monkeypatch, PHLO_QUERY_AUTH="true", TRINO_ADMIN_PASSWORD="a" * 24)

    assert settings.trino_credentials() == ("admin", "a" * 24)


def test_sign_in_without_a_password_names_the_fix(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _settings(monkeypatch, PHLO_QUERY_AUTH="true")

    with pytest.raises(RuntimeError, match="TRINO_PASSWORD"):
        settings.trino_credentials()


def test_a_password_is_never_sent_over_http(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _settings(monkeypatch, PHLO_QUERY_AUTH="true", TRINO_ADMIN_PASSWORD="a" * 24)
    object.__setattr__(settings, "_scheme", "http")

    with pytest.raises(RuntimeError, match="HTTPS"):
        settings.trino_connect_args()


def test_https_connections_carry_basic_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    from trino.auth import BasicAuthentication

    settings = _settings(
        monkeypatch, PHLO_QUERY_AUTH="true", TRINO_USER="phlo-api", TRINO_PASSWORD="p" * 24
    )
    object.__setattr__(settings, "_scheme", "https")

    args = settings.trino_connect_args()

    assert args["http_scheme"] == "https"
    assert isinstance(args["auth"], BasicAuthentication)


PEOPLE_SIGN_IN = {
    "tls": {"enabled": True},
    "query_auth": {
        "enabled": True,
        "identity_provider": {
            "enabled": True,
            "people": [{"user": "ana@example.com", "access": "read"}],
        },
    },
}


def test_people_sign_in_adds_oauth2_and_jwt_next_to_passwords() -> None:
    config = with_query_auth(PEOPLE_SIGN_IN, {})[CONFIG_PROPERTIES]

    assert config is not None
    assert "http-server.authentication.type=PASSWORD,OAUTH2,JWT" in config
    assert "web-ui.authentication.type=oauth2" in config
    assert "oauth2.principal-field=email" in config
    assert "jwt.principal-field=email" in config
    assert "oauth2.oidc.discovery=false" in config
    assert "oauth2.token-url=${ENV:PHLO_QUERY_OIDC_TOKEN_URL}" in config
    assert "jwt.key-file=${ENV:PHLO_QUERY_OIDC_JWKS_URL}" in config
    assert "jwt.required-audience=${ENV:PHLO_QUERY_OIDC_CLIENT_ID}" in config
    assert "client-secret=${ENV:PHLO_QUERY_OIDC_CLIENT_SECRET}" in config


def test_people_sign_in_can_use_discovery_and_another_claim() -> None:
    project = json.loads(json.dumps(PEOPLE_SIGN_IN))
    project["query_auth"]["identity_provider"] |= {"discovery": True, "principal": "sub"}

    config = with_query_auth(project, {})[CONFIG_PROPERTIES]

    assert config is not None
    assert "oauth2.oidc.discovery=true" in config
    assert "oauth2.auth-url" not in config
    assert "oauth2.principal-field=sub" in config


def test_identity_provider_off_keeps_password_only_sign_in() -> None:
    project = json.loads(json.dumps(PEOPLE_SIGN_IN))
    project["query_auth"]["identity_provider"]["enabled"] = False

    config = with_query_auth(project, {})[CONFIG_PROPERTIES]

    assert config is not None
    assert config.rstrip().endswith("http-server.authentication.type=PASSWORD")
    assert "OAUTH2" not in config
