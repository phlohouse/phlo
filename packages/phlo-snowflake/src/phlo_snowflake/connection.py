"""Snowflake as a ``connections:`` type: a warehouse pipelines read from and write to.

Settings (credentials as ``${NAME}`` references to project secrets)::

    connections:
      warehouse:
        type: snowflake
        account: myorg-myaccount      # account identifier
        user: PHLO
        warehouse: LOAD_WH            # optional: the user's default otherwise
        database: ANALYTICS           # optional default database
        schema: RAW                   # optional default schema
        role: LOADER                  # optional: the user's default otherwise
        token: ${SNOWFLAKE_TOKEN}     # one of token, private_key or password

``token`` is a programmatic access token, ``private_key`` an unencrypted
PKCS#8 PEM key registered on the user (key-pair authentication). ``host``
overrides ``<account>.snowflakecomputing.com``, for a private link.
"""

from __future__ import annotations

import importlib
from typing import Any

from phlo.capabilities.connection_types import (
    Connection,
    ConnectionUnavailable,
    check_settings,
)

CREDENTIALS = ("token", "private_key", "password")


class SnowflakeConnectionType:
    """Turns a ``type: snowflake`` connection into Sling and SQLAlchemy connections."""

    def check(self, connection: Connection) -> None:
        """Refuse unknown settings, a schema without its database, and anything but one credential."""
        check_settings(
            connection,
            required=("account", "user"),
            optional=("warehouse", "database", "schema", "role", "host"),
            one_of=(CREDENTIALS,),
        )
        if connection.get("schema") is not None and connection.get("database") is None:
            # A Snowflake schema lives in a database; without one, readers
            # would silently fall back to the user's default schema.
            raise ValueError("schema needs database (the database the schema is in)")

    def sling_connection(self, connection: Connection) -> dict[str, Any]:
        """Sling ``snowflake`` properties."""
        properties: dict[str, Any] = {
            "type": "snowflake",
            "account": connection.require("account"),
            "user": connection.require("user"),
        }
        for key in ("warehouse", "database", "schema", "role", "host"):
            if connection.get(key) is not None:
                properties[key] = connection.get(key)
        if connection.get("token") is not None:
            properties["authenticator"] = "programmatic_access_token"
            properties["token"] = connection.get("token")
        elif connection.get("private_key") is not None:
            properties["authenticator"] = "snowflake_jwt"
            properties["private_key"] = connection.get("private_key")
        else:
            properties["password"] = connection.get("password")
        return properties

    def sqlalchemy_engine(self, connection: Connection) -> Any:
        """A ``snowflake-sqlalchemy`` engine signed in the same way."""
        import sqlalchemy as sa

        importlib.import_module("snowflake.sqlalchemy")  # registers the dialect
        database = connection.get("database")
        schema = connection.get("schema")
        path = f"{database}/{schema}" if database and schema else database
        query = {
            key: str(connection.get(key))
            for key in ("warehouse", "role")
            if connection.get(key) is not None
        }
        url = sa.engine.URL.create(
            "snowflake",
            username=connection.require("user"),
            host=connection.require("account"),
            database=path,
            query=query,
        )
        connect_args: dict[str, Any] = {}
        if connection.get("host") is not None:
            connect_args["host"] = connection.get("host")
        if connection.get("token") is not None:
            connect_args["authenticator"] = "PROGRAMMATIC_ACCESS_TOKEN"
            connect_args["token"] = connection.get("token")
        elif connection.get("private_key") is not None:
            connect_args["private_key"] = _private_key_der(connection.get("private_key"))
        else:
            connect_args["password"] = connection.get("password")
        return sa.create_engine(url, connect_args=connect_args)

    def probe(self, connection: Connection) -> str:
        """Sign in and ask which database and schema the session starts in."""
        import sqlalchemy as sa

        engine = self.sqlalchemy_engine(connection)
        try:
            with engine.connect() as session:
                row = session.execute(sa.text("SELECT CURRENT_DATABASE(), CURRENT_SCHEMA()")).one()
        finally:
            engine.dispose()
        database, schema = (value or "-" for value in row)
        account = connection.require("account")
        return f"Snowflake account {account} (database {database}, schema {schema})"


def _private_key_der(pem: str) -> bytes:
    """The PEM key as the DER bytes the Python connector takes; no passphrase."""
    from cryptography.hazmat.primitives import serialization

    try:
        key = serialization.load_pem_private_key(pem.encode(), password=None)
    except (ValueError, TypeError) as exc:
        raise ConnectionUnavailable("private_key is not an unencrypted PKCS#8 PEM key") from exc
    return key.private_bytes(
        serialization.Encoding.DER,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
