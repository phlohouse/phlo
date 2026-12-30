"""Named connections to databases outside the stack, from ``connections:`` in ``phlo.yaml``.

A project names each warehouse (or other database) it reads from or writes to
once, with its ``type`` and settings; credentials are ``${NAME}`` references
to project secrets::

    connections:
      warehouse:
        type: snowflake
        account: acme-prod
        user: PHLO
        warehouse: LOAD_WH
        database: ANALYTICS
        token: ${SNOWFLAKE_TOKEN}

The installed ``connection_type`` capability for that ``type`` checks the
settings and turns them into what each engine needs: Sling takes the name as
``source_conn``/``target_conn``, dlt reads tables through
:func:`sqlalchemy_engine`, and ``phlo connections test`` probes it.

Resolution fails closed: an unknown name, an unknown type, a missing secret or
a setting the type rejects raises :class:`ConnectionsConfigError` before
anything connects, and no message holds a credential.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from phlo.capabilities.connection_types import (
    Connection,
    ConnectionType,
    ConnectionUnavailable,
)
from phlo.config.secret_references import (
    SecretReferenceError,
    expand_references,
    project_secret_lookup,
)

if TYPE_CHECKING:
    from pathlib import Path

__all__ = [
    "ConnectionsConfigError",
    "ResolvedConnection",
    "configured_connections",
    "probe",
    "resolve_connection",
    "sling_connection",
    "sqlalchemy_engine",
]


class ConnectionsConfigError(ValueError):
    """``connections:`` or a connection name cannot be used as written."""


@dataclass(frozen=True)
class ResolvedConnection:
    """One configured connection and the installed type that serves it."""

    connection: Connection
    connection_type: ConnectionType

    @property
    def name(self) -> str:
        """The connection's name in ``phlo.yaml``."""
        return self.connection.name


def _project_root(project_root: Path | None) -> Path:
    from phlo.config.project import _default_project_root

    return project_root or _default_project_root()


def configured_connections(project_root: Path | None = None) -> dict[str, Any]:
    """The ``connections:`` entries of ``phlo.yaml``, unexpanded (no secrets read)."""
    from phlo.config.project import load_project_model

    root = _project_root(project_root)
    if not (root / "phlo.yaml").is_file():
        return {}
    return dict(load_project_model(root).connections)


def _installed() -> dict[str, ConnectionType]:
    from phlo.capabilities.registry import get_capability_registry

    registry = get_capability_registry()
    if not registry.list("connection_type"):
        from phlo.application.discovery import discover_capabilities

        discover_capabilities()
    return {spec.name: spec.provider for spec in registry.list("connection_type")}


def resolve_connection(name: str, project_root: Path | None = None) -> ResolvedConnection:
    """Resolve a connection name to its settings (secrets expanded) and installed type.

    Raises ConnectionsConfigError for an unknown name, a type no installed
    package provides, a missing secret, or settings the type rejects.
    """
    root = _project_root(project_root)
    configured = configured_connections(root)
    entry = configured.get(name) or configured.get(name.lower())
    if entry is None:
        known = ", ".join(sorted(configured)) or "none configured"
        raise ConnectionsConfigError(
            f"connections has no {name!r} (configured: {known}). Add it to phlo.yaml."
        )
    name = name.lower()
    installed = _installed()
    connection_type = installed.get(entry.type)
    if connection_type is None:
        available = ", ".join(sorted(installed)) or "none installed"
        raise ConnectionsConfigError(
            f"connections.{name}: no installed package provides type {entry.type!r} "
            f"(installed: {available}). Add the package for it, such as phlo-{entry.type}."
        )
    lookup = project_secret_lookup(root)
    try:
        settings = expand_references(entry.settings(), lookup)
        sling = expand_references(dict(entry.sling), lookup)
    except SecretReferenceError as exc:
        hint = f" Set it with `phlo secrets set {exc.missing[0]}`." if exc.missing else ""
        raise ConnectionsConfigError(f"connections.{name}: {exc}.{hint}") from exc
    connection = Connection(name=name, type=entry.type, settings=settings, sling=sling)
    try:
        connection_type.check(connection)
    except ValueError as exc:
        raise ConnectionsConfigError(f"connections.{name} ({entry.type}): {exc}") from exc
    return ResolvedConnection(connection=connection, connection_type=connection_type)


def sling_connection(name: str, project_root: Path | None = None) -> dict[str, Any]:
    """The Sling connection properties for a configured connection.

    The type's own properties come first; the entry's ``sling:`` mapping is
    laid over them, so a project can set any Sling property the type does
    not (``use_bulk: false``, say). Raises ConnectionsConfigError, with the
    reason, when the type cannot prepare them (a service principal that
    cannot sign in, say).
    """
    resolved = resolve_connection(name, project_root)
    try:
        properties = dict(resolved.connection_type.sling_connection(resolved.connection))
    except Exception as exc:  # reason: a type may sign in here; report any failure as config
        raise ConnectionsConfigError(
            f"connections.{resolved.name}: cannot prepare the Sling connection: "
            f"{type(exc).__name__}: {_first_line(exc)}"
        ) from exc
    properties.update(resolved.connection.sling)
    return properties


def sqlalchemy_engine(name: str, project_root: Path | None = None) -> Any:
    """A SQLAlchemy engine for a configured connection, for readers such as dlt.

    Example:
        >>> from dlt.sources.sql_database import sql_table
        >>> import phlo.connections
        >>> orders = sql_table(  # doctest: +SKIP
        ...     credentials=phlo.connections.sqlalchemy_engine("warehouse"),
        ...     schema="SALES",
        ...     table="ORDERS",
        ... )
    """
    resolved = resolve_connection(name, project_root)
    return resolved.connection_type.sqlalchemy_engine(resolved.connection)


def probe(name: str, project_root: Path | None = None) -> str:
    """Connect to a configured connection and run a trivial query; return what answered.

    Raises ConnectionsConfigError for a configuration problem and
    ConnectionUnavailable when the database cannot be reached.
    """
    resolved = resolve_connection(name, project_root)
    try:
        return resolved.connection_type.probe(resolved.connection)
    except ConnectionUnavailable:
        raise
    except Exception as exc:  # reason: drivers raise their own types; report them uniformly
        raise ConnectionUnavailable(
            f"connections.{resolved.name}: {type(exc).__name__}: {_first_line(exc)}"
        ) from exc


def _first_line(exc: BaseException) -> str:
    text = str(exc).strip().splitlines()
    return text[0][:300] if text else "no detail"
