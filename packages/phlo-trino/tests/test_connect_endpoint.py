"""Trino as a phlo connect endpoint: what a tool signs in with follows the project."""

from __future__ import annotations

from pathlib import Path

from phlo.connect import ConnectContext

from phlo_trino.connect import TrinoConnectEndpoint
from phlo_trino.plugin import TrinoResourceProvider

SERVICES = {"trino": {"ports": ["127.0.0.1:${TRINO_PORT:-10005}:8080"]}}


def _describe(config: dict, services: dict = SERVICES):
    context = ConnectContext(
        project_root=Path("/p"), config=config, services=services, display_root=Path("/p")
    )
    return TrinoConnectEndpoint().describe(context)


def test_without_sign_in_tools_get_no_password_and_a_warning() -> None:
    endpoint = _describe({})
    assert endpoint is not None
    assert endpoint.url == "http://localhost:10005"
    assert endpoint.credential.sign_in == "none"
    assert endpoint.credential.access == "write"
    assert "no sign-in" in endpoint.warnings[0]


def test_with_the_reader_tools_get_the_read_only_identity() -> None:
    endpoint = _describe(
        {"tls": {"enabled": True}, "query_auth": {"enabled": True}, "connect": {"reader": True}}
    )
    assert endpoint is not None
    assert endpoint.url == "https://localhost:10005"
    assert endpoint.ca_file == "/p/.phlo/certs/ca.crt"
    assert (endpoint.credential.user, endpoint.credential.access) == ("phlo-reader", "read")
    assert endpoint.credential.secret == "TRINO_READER_PASSWORD"
    assert endpoint.warnings == ()


def test_sign_in_without_the_reader_offers_admin_with_a_warning() -> None:
    endpoint = _describe({"tls": {"enabled": True}, "query_auth": {"enabled": True}})
    assert endpoint is not None
    assert endpoint.credential.user == "admin"
    assert "admin identity" in endpoint.warnings[0]
    assert "phlo connect --reader on" in endpoint.hints[0]


def test_no_endpoint_without_trino_or_a_published_port() -> None:
    assert _describe({}, {}) is None
    assert _describe({}, {"trino": {}}) is None


def test_trino_registers_the_endpoint() -> None:
    (spec,) = TrinoResourceProvider().get_connect_endpoints()
    assert spec.name == "trino"
    assert isinstance(spec.provider, TrinoConnectEndpoint)
