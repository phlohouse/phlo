"""The sign-in choice in phlo.yaml decides in the API's container too."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
import yaml
from click.testing import CliRunner

from phlo.capabilities.authentication import _load_jwt_config, _load_static_config
from phlo.config.project import clear_config_cache, get_configured_authentication_provider_name
from phlo.infrastructure.sign_in import authentication_env
from phlo.security.mode import requires_http_authorization
from phlo.security.production_preflight import _service_environment, load_effective_environment

if TYPE_CHECKING:
    from pathlib import Path

_JWT = {
    "issuer": "https://identity.example.com",
    "audience": "phlo",
    "jwks_url": "https://identity.example.com/keys",
    "groups_claim": "roles",
    "leeway_seconds": 10,
    "jwks_cache_ttl_seconds": 20,
}


@pytest.fixture()
def lake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    _init()
    return tmp_path


def _init(*flags: str) -> None:
    from phlo.cli.commands.services.init import init_cmd

    result = CliRunner().invoke(init_cmd, ["--no-dev", *flags])
    assert result.exit_code == 0, result.output


def _change(root: Path, **blocks: object) -> None:
    """Change blocks of phlo.yaml as a person would, and generate the stack again."""
    document = yaml.safe_load((root / "phlo.yaml").read_text())
    document.update(blocks)
    (root / "phlo.yaml").write_text(yaml.safe_dump(document))
    clear_config_cache()
    _init("--force")


def _enter_api_container(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Give this process the environment that Compose gives the API's container."""
    compose = yaml.safe_load((root / ".phlo/docker-compose.yml").read_text())
    values = load_effective_environment(root / ".phlo", root)
    for name, value in _service_environment(compose["services"]["phlo-api"], values).items():
        if name.startswith("PHLO_"):
            monkeypatch.setenv(name, value)
    monkeypatch.setenv("PHLO_PROJECT_PATH", str(root))
    clear_config_cache()


def _mode() -> str:
    from phlo_api.api.authorization import get_authorization_mode

    return get_authorization_mode()


def test_changing_the_provider_in_phlo_yaml_is_all_it_takes(lake, monkeypatch) -> None:
    _change(lake, authentication={"provider": "jwt", "jwt": _JWT})
    _enter_api_container(lake, monkeypatch)

    assert get_configured_authentication_provider_name() == "jwt"
    assert _load_static_config()[1] is False
    config = _load_jwt_config()
    assert {
        "issuer": config["issuer"],
        "audience": config["audience"],
        "jwks_url": config["jwks_url"],
        "groups_claim": config["groups_claim"],
        "leeway_seconds": config["leeway_seconds"],
        "jwks_cache_ttl_seconds": config["cache_ttl_seconds"],
    } == _JWT


def test_a_fresh_stack_has_no_sign_in_from_one_setting(lake, monkeypatch) -> None:
    _enter_api_container(lake, monkeypatch)
    assert get_configured_authentication_provider_name() == "static"
    assert _load_static_config()[1] is True


def test_env_still_wins_over_the_sign_in_block(lake, monkeypatch) -> None:
    _change(
        lake,
        authentication={"provider": "jwt", "jwt": _JWT},
        env={"PHLO_AUTH_JWT_ISSUER": "https://other.example.com", "PHLO_AUTH_JWT_LEEWAY": "0"},
    )
    _enter_api_container(lake, monkeypatch)
    config = _load_jwt_config()
    assert config["issuer"] == "https://other.example.com"
    assert config["leeway_seconds"] == 0
    assert config["audience"] == "phlo"


def test_own_identity_provider_wins_over_the_bundled_one(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    _init("--auth")
    _enter_api_container(tmp_path, monkeypatch)
    assert _load_jwt_config()["issuer"] == "http://localhost:5556/dex"

    for name in ("PHLO_AUTHENTICATION_PROVIDER", "PHLO_AUTH_JWT_ISSUER"):
        monkeypatch.delenv(name)
    _change(tmp_path, authentication={"provider": "jwt", "jwt": _JWT})
    _enter_api_container(tmp_path, monkeypatch)
    assert _load_jwt_config()["issuer"] == _JWT["issuer"]


@pytest.mark.parametrize(
    ("api", "environment", "mode"),
    [
        ({"authorization": {"mode": "optional"}}, "development", "optional"),
        ({"authorization": {"mode": "optional"}}, "production", "optional"),
        ({"authorization": {"mode": "required"}}, "development", "required"),
        ({}, "development", "optional"),
        ({}, "production", "required"),
        ({}, "staging", "required"),
    ],
)
def test_the_api_follows_the_documented_authorization_mode(
    lake, monkeypatch, api, environment, mode
) -> None:
    _change(lake, api=api, env={"PHLO_ENVIRONMENT": environment})
    _enter_api_container(lake, monkeypatch)
    assert _mode() == mode


@pytest.mark.parametrize("name", ["PHLO_ENVIRONMENT", "PHLO_REGULATED"])
def test_production_set_only_in_the_shell_reaches_the_api(lake, monkeypatch, name) -> None:
    _change(lake, api={})
    monkeypatch.setenv(name, "production" if name == "PHLO_ENVIRONMENT" else "true")
    _enter_api_container(lake, monkeypatch)
    assert requires_http_authorization()
    assert _mode() == "required"


def test_authentication_env_names_the_user_who_needs_no_sign_in_only_when_used() -> None:
    static = {"static": {"dev_mode": True}}
    assert authentication_env({"authentication": {"provider": "static", **static}}) == {
        "PHLO_AUTHENTICATION_PROVIDER": "static",
        "PHLO_AUTH_DEV_MODE": "true",
    }
    assert authentication_env({"authentication": {"provider": "jwt", **static}}) == {
        "PHLO_AUTHENTICATION_PROVIDER": "jwt"
    }
    assert authentication_env({}) == {}
