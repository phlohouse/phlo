"""``type: snowflake`` connections: settings, Sling properties, SQLAlchemy engine and probe."""

from __future__ import annotations

from typing import Any

import pytest
import sqlalchemy as sa
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from phlo.capabilities.connection_types import Connection, ConnectionUnavailable

from phlo_snowflake.connection import SnowflakeConnectionType
from phlo_snowflake.plugin import SnowflakeResourceProvider

BASE = {"account": "acme-prod", "user": "PHLO"}


def connection(**settings: Any) -> Connection:
    return Connection(name="warehouse", type="snowflake", settings={**BASE, **settings})


def pem_key() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


def test_plugin_offers_the_type() -> None:
    (spec,) = SnowflakeResourceProvider().get_connection_types()
    assert spec.name == "snowflake"
    assert isinstance(spec.provider, SnowflakeConnectionType)


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"token": "t", "password": "p"}, "set only one of token or private_key or password"),
        ({}, "set one of token or private_key or password"),
        ({"token": "t", "region": "eu"}, "unknown setting(s) region"),
    ],
)
def test_check_refuses_bad_settings(settings: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError) as caught:
        SnowflakeConnectionType().check(connection(**settings))
    assert str(caught.value).startswith(message)


def test_check_refuses_a_schema_without_its_database() -> None:
    settings = {key: value for key, value in BASE.items() if key != "database"}
    with pytest.raises(ValueError, match="^schema needs database"):
        SnowflakeConnectionType().check(
            Connection(
                name="w", type="snowflake", settings={**settings, "schema": "RAW", "token": "t"}
            )
        )


def test_check_needs_account_and_user() -> None:
    with pytest.raises(ValueError, match="missing setting"):
        SnowflakeConnectionType().check(
            Connection(name="w", type="snowflake", settings={"token": "t"})
        )


def test_sling_properties_for_each_way_to_sign_in() -> None:
    kind = SnowflakeConnectionType()
    token = kind.sling_connection(connection(token="t", warehouse="LOAD", role="R", host="h"))
    assert token == {
        "type": "snowflake",
        "account": "acme-prod",
        "user": "PHLO",
        "warehouse": "LOAD",
        "role": "R",
        "host": "h",
        "authenticator": "programmatic_access_token",
        "token": "t",
    }
    key = kind.sling_connection(connection(private_key="PEM"))
    assert (key["authenticator"], key["private_key"]) == ("snowflake_jwt", "PEM")
    password = kind.sling_connection(connection(password="p"))
    assert password["password"] == "p" and "authenticator" not in password


def capture_engine(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    captured: dict[str, Any] = {}

    def fake_create_engine(url: Any, **kwargs: Any) -> str:
        captured.update(url=url, **kwargs)
        return "engine"

    monkeypatch.setattr(sa, "create_engine", fake_create_engine)
    return captured


def test_engine_url_and_token_sign_in(monkeypatch: pytest.MonkeyPatch) -> None:
    captured = capture_engine(monkeypatch)
    engine = SnowflakeConnectionType().sqlalchemy_engine(
        connection(token="t", database="ANALYTICS", schema="RAW", warehouse="LOAD", host="h")
    )
    assert engine == "engine"
    url = captured["url"]
    assert (url.drivername, url.username, url.host, url.database) == (
        "snowflake",
        "PHLO",
        "acme-prod",
        "ANALYTICS/RAW",
    )
    assert dict(url.query) == {"warehouse": "LOAD"}
    assert captured["connect_args"] == {
        "host": "h",
        "authenticator": "PROGRAMMATIC_ACCESS_TOKEN",
        "token": "t",
    }


def test_engine_signs_in_with_a_key_or_password(monkeypatch: pytest.MonkeyPatch) -> None:
    captured = capture_engine(monkeypatch)
    SnowflakeConnectionType().sqlalchemy_engine(connection(private_key=pem_key(), database="DB"))
    assert captured["url"].database == "DB"
    assert isinstance(captured["connect_args"]["private_key"], bytes)
    SnowflakeConnectionType().sqlalchemy_engine(connection(password="p"))
    assert captured["connect_args"] == {"password": "p"}


def test_engine_refuses_an_unreadable_key() -> None:
    with pytest.raises(ConnectionUnavailable, match="private_key is not an unencrypted"):
        SnowflakeConnectionType().sqlalchemy_engine(connection(private_key="not a key"))


class FakeEngine:
    def __init__(self, row: tuple[Any, ...]) -> None:
        self.row = row
        self.disposed = False

    def connect(self) -> Any:
        engine = self

        class Session:
            def __enter__(self) -> Any:
                return self

            def __exit__(self, *exc: object) -> None:
                return None

            def execute(self, statement: Any) -> Any:
                class Result:
                    def one(self) -> tuple[Any, ...]:
                        return engine.row

                return Result()

        return Session()

    def dispose(self) -> None:
        self.disposed = True


def test_probe_reports_the_session_database_and_schema(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = FakeEngine(("ANALYTICS", None))
    kind = SnowflakeConnectionType()
    monkeypatch.setattr(kind, "sqlalchemy_engine", lambda _connection: engine)
    assert kind.probe(connection(token="t")) == (
        "Snowflake account acme-prod (database ANALYTICS, schema -)"
    )
    assert engine.disposed
