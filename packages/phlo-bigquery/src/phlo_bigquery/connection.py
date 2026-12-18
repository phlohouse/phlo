"""BigQuery as a ``connections:`` type: a warehouse pipelines read from and write to.

Settings (credentials as ``${NAME}`` references to project secrets)::

    connections:
      analytics:
        type: bigquery
        project: acme-analytics          # project that runs jobs
        dataset: raw                     # optional default dataset
        location: EU                     # optional job location
        bucket: acme-sling-staging       # optional GCS bucket Sling stages bulk loads in
        key: ${BIGQUERY_KEY}             # one of key, key_file or application_default

``key`` is a service account key (the JSON itself), ``key_file`` a path to one
inside the pipeline containers, and ``application_default: true`` signs in
with the environment's own Google credentials (workload identity, say). One
of them must be chosen; nothing falls back to ambient credentials unasked.
"""

from __future__ import annotations

import json
from typing import Any

from phlo.capabilities.connection_types import (
    Connection,
    ConnectionUnavailable,
    check_settings,
)

CREDENTIALS = ("key", "key_file", "application_default")


class BigQueryConnectionType:
    """Turns a ``type: bigquery`` connection into Sling and SQLAlchemy connections."""

    def check(self, connection: Connection) -> None:
        """Refuse unknown settings, a malformed key and anything but one credential."""
        check_settings(
            connection,
            required=("project",),
            optional=("dataset", "location", "bucket"),
            one_of=(CREDENTIALS,),
        )
        if connection.get("application_default") not in (None, True):
            raise ValueError("application_default must be true, or left out")
        if connection.get("key") is not None:
            _key_info(connection)

    def sling_connection(self, connection: Connection) -> dict[str, Any]:
        """Sling ``bigquery`` properties."""
        properties: dict[str, Any] = {"type": "bigquery", "project": connection.require("project")}
        for key in ("dataset", "location"):
            if connection.get(key) is not None:
                properties[key] = connection.get(key)
        if connection.get("bucket") is not None:
            properties["gc_bucket"] = connection.get("bucket")
        if connection.get("key") is not None:
            properties["gc_key_body"] = json.dumps(_key_info(connection))
        elif connection.get("key_file") is not None:
            properties["gc_key_file"] = connection.get("key_file")
        return properties

    def sqlalchemy_engine(self, connection: Connection) -> Any:
        """A ``sqlalchemy-bigquery`` engine signed in the same way."""
        import sqlalchemy as sa

        try:
            import sqlalchemy_bigquery  # noqa: F401  # reason: registers the dialect
        except ImportError as exc:  # pragma: no cover  # reason: a dependency of this package
            raise ConnectionUnavailable("sqlalchemy-bigquery is not installed") from exc
        dataset = connection.get("dataset")
        url = f"bigquery://{connection.require('project')}" + (f"/{dataset}" if dataset else "")
        options: dict[str, Any] = {}
        if connection.get("location") is not None:
            options["location"] = connection.get("location")
        if connection.get("key") is not None:
            options["credentials_info"] = _key_info(connection)
        elif connection.get("key_file") is not None:
            options["credentials_path"] = connection.get("key_file")
        return sa.create_engine(url, **options)

    def probe(self, connection: Connection) -> str:
        """Sign in and run ``SELECT 1`` as a query job."""
        import sqlalchemy as sa

        engine = self.sqlalchemy_engine(connection)
        try:
            with engine.connect() as session:
                session.execute(sa.text("SELECT 1")).one()
        finally:
            engine.dispose()
        where = connection.get("location") or "default location"
        return f"BigQuery project {connection.require('project')} ({where})"


def _key_info(connection: Connection) -> dict[str, Any]:
    """The service account key as a mapping; ValueError (without the key) when malformed."""
    raw = connection.get("key")
    try:
        info = json.loads(raw) if isinstance(raw, str) else dict(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("key is not a service account key (JSON)") from exc
    if info.get("type") != "service_account" or not info.get("private_key"):
        raise ValueError("key is not a service account key (JSON)")
    return info
