"""Contract tests for the local sign-in stack: Dex, the gateway, and oauth2-proxy.

The three services ship in this package and only work together: Dex renders
its config from Compose secrets, oauth2-proxy shares the client secret with
Dex, and the gateway publishes web UIs only after oauth2-proxy. These tests
load them through service discovery, the path ``phlo services`` uses.
"""

from __future__ import annotations

import re
from importlib import resources

import pytest

from phlo.plugins.discovery.services import ServiceDiscovery

_SIGN_IN_SERVICES = ("oauth2-proxy", "dex", "gateway")


@pytest.fixture(scope="module")
def services():
    return ServiceDiscovery().discover(refresh=True)


def _dex_template() -> str:
    return resources.files("phlo_oauth2_proxy").joinpath("dex-config.yaml.tpl").read_text("utf-8")


def test_sign_in_is_opt_in_and_outside_every_profile(services) -> None:
    """Sign-in stays off for a plain phlo init, and other profiles can depend on it."""
    for name in _SIGN_IN_SERVICES:
        service = services[name]
        assert service.default is False, name
        assert service.profile is None, name
        assert service.category == "auth", name


def test_dex_template_reads_only_secrets_that_compose_mounts(services) -> None:
    dex = services["dex"]
    mounted = {entry["source"] for entry in dex.compose["secrets"]}
    read = set(re.findall(r'file\.Read "/run/secrets/([a-z0-9_]+)"', _dex_template()))

    assert read == {"oauth2_proxy_client_secret", "phlo_sign_in_password"}
    assert read == mounted
    assert set(dex.secrets) == mounted
    for entry in dex.compose["secrets"]:
        assert entry["mode"] == 0o400


def test_dex_template_environment_is_set_by_compose(services) -> None:
    environment = services["dex"].compose["environment"]
    used = set(re.findall(r'getenv "([A-Z0-9_]+)"', _dex_template()))

    assert used
    assert used <= set(environment)


def test_dex_shares_the_oauth2_proxy_client(services) -> None:
    """Dex issues tokens to the client oauth2-proxy presents, with the same secret."""
    dex_environment = services["dex"].compose["environment"]
    proxy = services["oauth2-proxy"]

    assert dex_environment["PHLO_SIGN_IN_CLIENT_ID"] == "${OAUTH2_PROXY_CLIENT_ID:-phlo}"
    assert services["dex"].secrets["oauth2_proxy_client_secret"] == {
        "environment": "OAUTH2_PROXY_CLIENT_SECRET"
    }
    assert "OAUTH2_PROXY_CLIENT_SECRET" in proxy.env_vars


def test_dex_refuses_to_start_without_an_issuer(services) -> None:
    """Fail closed: no silent default issuer inside the container."""
    issuer = services["dex"].compose["environment"]["PHLO_SIGN_IN_ISSUER"]

    assert issuer.startswith("${PHLO_SIGN_IN_ISSUER:?")


def test_dex_never_stores_the_plain_password(services) -> None:
    template = _dex_template()

    assert 'phlo_sign_in_password" | strings.TrimSpace | crypto.Bcrypt' in template
    password = services["dex"].env_vars["PHLO_SIGN_IN_PASSWORD"]
    assert password["secret"] is True
    assert "default" not in password
    assert password["rotate"]["impact"]


def test_dex_keeps_signing_keys_across_restarts(services) -> None:
    dex = services["dex"]

    assert "dex-data:/var/dex" in dex.compose["volumes"]
    assert "file: /var/dex/dex.db" in _dex_template()
    assert dex.files == [{"source": "dex-config.yaml.tpl", "dest": "dex/config.yaml.tpl"}]


def test_gateway_routes_only_through_oauth2_proxy_without_docker_access(services) -> None:
    gateway = services["gateway"]
    compose = gateway.compose

    assert gateway.depends_on == ["oauth2-proxy"]
    assert "--providers.file.filename=/etc/phlo-gateway/routes.yaml" in compose["command"]
    assert not any("providers.docker" in option for option in compose["command"])
    assert not any("docker.sock" in str(volume) for volume in compose.get("volumes", []))
    assert compose["user"] == "65532:65532"
    assert compose["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in compose["security_opt"]


def test_sign_in_images_are_pinned_by_digest(services) -> None:
    for name in _SIGN_IN_SERVICES:
        assert re.search(r"@sha256:[0-9a-f]{64}$", services[name].image), name
