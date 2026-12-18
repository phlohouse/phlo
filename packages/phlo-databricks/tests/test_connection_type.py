"""``type: databricks`` connections: settings, Sling properties, SQLAlchemy engine and probe."""

from __future__ import annotations

from typing import Any

import pytest
import sqlalchemy as sa
from phlo.capabilities.connection_types import Connection, ConnectionUnavailable

import phlo_databricks.connection as module
from phlo_databricks.connection import DatabricksConnectionType
from phlo_databricks.plugin import DatabricksResourceProvider

BASE = {"host": "dbc-1.cloud.databricks.com", "http_path": "/sql/1.0/warehouses/abc"}


def connection(**settings: Any) -> Connection:
    return Connection(name="lakehouse", type="databricks", settings={**BASE, **settings})


def test_plugin_offers_the_type_and_no_resources() -> None:
    provider = DatabricksResourceProvider()
    (spec,) = provider.get_connection_types()
    assert spec.name == "databricks"
    assert provider.get_resources() == []


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({}, "set one of token or client_id"),
        ({"token": "t", "client_id": "c", "client_secret": "s"}, "set only one of"),
        ({"client_id": "c"}, "client_id and client_secret go together"),
        ({"token": "t", "client_secret": "s"}, "client_id and client_secret go together"),
        ({"token": "t", "host": "https://dbc-1.cloud.databricks.com"}, "host is the workspace"),
        ({"token": "t", "http_path": "sql/1.0"}, "http_path starts with /"),
    ],
)
def test_check_refuses_bad_settings(settings: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError) as caught:
        DatabricksConnectionType().check(connection(**settings))
    assert str(caught.value).startswith(message)


def test_sling_properties_with_a_token() -> None:
    props = DatabricksConnectionType().sling_connection(
        connection(token="t", catalog="main", schema="raw")
    )
    assert props == {"type": "databricks", **BASE, "catalog": "main", "schema": "raw", "token": "t"}


def test_sling_gets_a_service_principal_token(monkeypatch: pytest.MonkeyPatch) -> None:
    def principal(_connection: Connection) -> Any:
        return lambda: lambda: {"Authorization": "Bearer minted"}

    monkeypatch.setattr(module, "_service_principal", principal)
    props = DatabricksConnectionType().sling_connection(
        connection(client_id="c", client_secret="s")
    )
    assert props["token"] == "minted"
    assert "client_secret" not in props and "client_id" not in props


def test_no_token_from_the_workspace_is_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "_service_principal", lambda _c: lambda: lambda: {})
    with pytest.raises(ConnectionUnavailable, match="no OAuth token"):
        DatabricksConnectionType().sling_connection(connection(client_id="c", client_secret="s"))


def test_engine_url_and_sign_in(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[Any, dict[str, Any]]] = []
    monkeypatch.setattr(sa, "create_engine", lambda url, **kw: calls.append((url, kw)) or "e")
    sentinel = object()
    monkeypatch.setattr(module, "_service_principal", lambda _c: sentinel)
    kind = DatabricksConnectionType()
    kind.sqlalchemy_engine(connection(token="t", catalog="main", schema="raw"))
    kind.sqlalchemy_engine(connection(client_id="c", client_secret="s"))
    (url, token_kw), (_, principal_kw) = calls
    assert (url.drivername, url.username, url.host) == ("databricks", "token", BASE["host"])
    assert dict(url.query) == {
        "http_path": BASE["http_path"],
        "catalog": "main",
        "schema": "raw",
    }
    assert token_kw["connect_args"] == {"enable_telemetry": False, "access_token": "t"}
    assert principal_kw["connect_args"] == {
        "enable_telemetry": False,
        "credentials_provider": sentinel,
    }


def test_service_principal_provider_builds_sdk_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    import databricks.sdk.core as core

    seen: dict[str, Any] = {}

    class FakeConfig:
        def __init__(self, **kwargs: Any) -> None:
            seen.update(kwargs)

    monkeypatch.setattr(core, "Config", FakeConfig)
    monkeypatch.setattr(core, "oauth_service_principal", lambda config: ("provider", config))
    provider = module._service_principal(connection(client_id="c", client_secret="s"))
    kind, config = provider()
    assert kind == "provider" and isinstance(config, FakeConfig)
    assert seen == {"host": f"https://{BASE['host']}", "client_id": "c", "client_secret": "s"}


def test_probe_reports_catalog_and_schema(monkeypatch: pytest.MonkeyPatch) -> None:
    class Engine:
        def connect(self) -> Any:
            class Session:
                def __enter__(self) -> Any:
                    return self

                def __exit__(self, *exc: object) -> None:
                    return None

                def execute(self, statement: Any) -> Any:
                    return type("R", (), {"one": lambda self: ("main", "raw")})()

            return Session()

        def dispose(self) -> None:
            return None

    kind = DatabricksConnectionType()
    monkeypatch.setattr(kind, "sqlalchemy_engine", lambda _c: Engine())
    assert kind.probe(connection(token="t")) == (
        f"Databricks {BASE['host']} (catalog main, schema raw)"
    )
