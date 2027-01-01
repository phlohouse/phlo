"""Tests for Traefik service plugin.

Validates service-definition defaults (name, proxy profile) and plugin
metadata tags.
"""

import pytest
from phlo.plugins.compose.gateway import INGRESS_ROLE

from phlo_traefik.plugin import TraefikServicePlugin


def test_traefik_service_definition():
    """Validate Traefik service definition defaults."""
    plugin = TraefikServicePlugin()
    defn = plugin.service_definition

    assert defn["name"] == "traefik"
    assert defn["profile"] == "proxy"


def test_traefik_declares_the_role_that_sign_in_and_ports_look_for() -> None:
    """Without the role, sign-in protects no route and no service gets a named address."""
    assert INGRESS_ROLE in TraefikServicePlugin().service_definition["provides"]


def test_traefik_plugin_metadata():
    """Validate Traefik plugin metadata."""
    plugin = TraefikServicePlugin()
    meta = plugin.metadata

    assert meta.name == "traefik"
    assert "networking" in meta.tags


def test_traefik_trusted_forwarded_headers_are_configurable():
    """A TLS-terminating proxy's X-Forwarded-Proto survives only from trusted IPs."""
    defn = TraefikServicePlugin().service_definition

    assert (
        "--entrypoints.web.forwardedHeaders.trustedIPs=${TRAEFIK_TRUSTED_IPS:-}"
        in defn["compose"]["command"]
    )
    assert defn["env_vars"]["TRAEFIK_TRUSTED_IPS"]["default"] == ""


def test_every_public_name_of_the_package_still_resolves() -> None:
    """Read all exported names through the package root, not only its submodules."""
    import phlo_traefik

    assert set(phlo_traefik.__all__) == set(phlo_traefik._EXPORTS)
    for name in phlo_traefik.__all__:
        assert getattr(phlo_traefik, name) is not None
        assert name in dir(phlo_traefik)
    with pytest.raises(AttributeError):
        _ = phlo_traefik.not_a_name  # type: ignore[attr-defined]  # reason: checks the miss
