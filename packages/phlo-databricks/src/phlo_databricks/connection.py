"""Databricks as a ``connections:`` type: a SQL warehouse pipelines read from and write to.

Settings (credentials as ``${NAME}`` references to project secrets)::

    connections:
      lakehouse:
        type: databricks
        host: dbc-1234abcd-5678.cloud.databricks.com   # workspace host name
        http_path: /sql/1.0/warehouses/abc123          # the SQL warehouse's HTTP path
        catalog: main                                  # optional default catalog
        schema: raw                                    # optional default schema
        token: ${DATABRICKS_TOKEN}                     # personal access token, or
        # client_id: ...                               # a service principal (OAuth M2M)
        # client_secret: ${DATABRICKS_CLIENT_SECRET}

Exactly one way to sign in must be set: ``token``, or ``client_id`` with
``client_secret``. Sling signs in with tokens only, so for a service principal
phlo asks the workspace for an OAuth token (valid for an hour) when a Sling run
starts.
"""

from __future__ import annotations

from typing import Any

from phlo.capabilities.connection_types import (
    Connection,
    ConnectionUnavailable,
    check_settings,
)


class DatabricksConnectionType:
    """Turns a ``type: databricks`` connection into Sling and SQLAlchemy connections."""

    def check(self, connection: Connection) -> None:
        """Refuse unknown settings and anything but exactly one way to sign in."""
        check_settings(
            connection,
            required=("host", "http_path"),
            optional=("catalog", "schema", "client_secret"),
            one_of=(("token", "client_id"),),
        )
        if (connection.get("client_id") is None) != (connection.get("client_secret") is None):
            raise ValueError("client_id and client_secret go together")
        host = str(connection.get("host"))
        if "://" in host or "/" in host:
            raise ValueError("host is the workspace host name alone, without https:// or a path")
        if not str(connection.get("http_path")).startswith("/"):
            raise ValueError("http_path starts with /, such as /sql/1.0/warehouses/<id>")

    def sling_connection(self, connection: Connection) -> dict[str, Any]:
        """Sling ``databricks`` properties."""
        properties: dict[str, Any] = {
            "type": "databricks",
            "host": connection.require("host"),
            "http_path": connection.require("http_path"),
        }
        for key in ("catalog", "schema", "token"):
            if connection.get(key) is not None:
                properties[key] = connection.get(key)
        if connection.get("token") is None:
            # Sling signs in with a token only, so a service principal's
            # OAuth token (valid for an hour) stands in for one.
            properties["token"] = _service_principal_token(connection)
        return properties

    def sqlalchemy_engine(self, connection: Connection) -> Any:
        """A ``databricks-sqlalchemy`` engine signed in the same way."""
        import sqlalchemy as sa

        try:
            import databricks.sqlalchemy  # noqa: F401  # reason: registers the dialect
        except ImportError as exc:  # pragma: no cover  # reason: a dependency of this package
            raise ConnectionUnavailable("databricks-sqlalchemy is not installed") from exc
        query = {"http_path": str(connection.require("http_path"))}
        for key in ("catalog", "schema"):
            if connection.get(key) is not None:
                query[key] = str(connection.get(key))
        url = sa.engine.URL.create(
            "databricks", username="token", host=connection.require("host"), query=query
        )
        connect_args: dict[str, Any] = {"enable_telemetry": False}
        if connection.get("token") is not None:
            connect_args["access_token"] = connection.get("token")
        else:
            connect_args["credentials_provider"] = _service_principal(connection)
        return sa.create_engine(url, connect_args=connect_args)

    def probe(self, connection: Connection) -> str:
        """Sign in and ask the warehouse for its current catalog and schema."""
        import sqlalchemy as sa

        engine = self.sqlalchemy_engine(connection)
        try:
            with engine.connect() as session:
                catalog, schema = session.execute(
                    sa.text("SELECT current_catalog(), current_schema()")
                ).one()
        finally:
            engine.dispose()
        return f"Databricks {connection.require('host')} (catalog {catalog}, schema {schema})"


def _service_principal_token(connection: Connection) -> str:
    """An OAuth access token for the service principal, minted now."""
    headers = _service_principal(connection)()()
    scheme, _, token = str(headers.get("Authorization", "")).partition(" ")
    if scheme != "Bearer" or not token:
        raise ConnectionUnavailable("the workspace issued no OAuth token for client_id")
    return token


def _service_principal(connection: Connection) -> Any:
    """An OAuth machine-to-machine credentials provider for a service principal."""
    from databricks.sdk.core import Config, oauth_service_principal

    config = Config(
        host=f"https://{connection.require('host')}",
        client_id=connection.require("client_id"),
        client_secret=connection.require("client_secret"),
    )

    def provider() -> Any:
        return oauth_service_principal(config)

    return provider
