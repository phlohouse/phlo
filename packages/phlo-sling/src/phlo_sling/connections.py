"""Sling connections from phlo capability metadata and ``connections:`` in phlo.yaml.

Discovers and configures Sling connections based on installed phlo package
capabilities, resolving Postgres, Iceberg, and S3-compatible object-store
connections by inspecting the configuration of related phlo packages.

Warehouses and other outside databases named under ``connections:`` in
``phlo.yaml`` become Sling connections of the same name (Sling matches names
without regard to case), so ``source_conn="warehouse"`` reads from the
``warehouse`` entry. They are resolved only when a replication names them, so
one connection's missing secret never fails another's run.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any

from phlo.capabilities import list_capabilities, resolve_capability
from phlo.config.secrets import MissingSecretError
from phlo.exceptions import PhloConfigError
from phlo.infrastructure.config import load_project_config
from phlo.logging import get_logger

from phlo_sling.settings import SlingProcessSettings, get_settings

if TYPE_CHECKING:
    from collections.abc import Iterable, MutableMapping

logger = get_logger(__name__)


def resolve_phlo_connections(names: Iterable[str | None] = ()) -> dict[str, dict[str, Any]]:
    """Build Sling connection definitions from installed phlo package settings.

    Inspects known phlo capability providers (phlo-postgres, phlo-minio, etc.)
    and returns a dict mapping connection name to a Sling-compatible config with
    connection-specific parameters (host, port, credentials, endpoint URLs),
    so phlo-managed infrastructure can back Sling replications without manual
    connection configuration.

    A project can have a package installed without running its service, so a
    connection whose secret was never made is left out, unless ``names`` asks for it.

    Example:
        Get auto-discovered connections::

            connections = resolve_phlo_connections()
            # {"PHLO_POSTGRES": {"type": "postgres", "host": "...", ...}}
    """
    if not get_settings().sling_auto_connections:
        logger.debug("sling_auto_connections_disabled")
        return {}

    wanted = {name.upper() for name in names if name}
    connections: dict[str, dict[str, Any]] = {}
    for connection_name, resolve in (
        ("PHLO_POSTGRES", _resolve_postgres_connection),
        ("PHLO_ICEBERG", _resolve_iceberg_connection),
        ("PHLO_S3", _resolve_s3_connection),
        ("PHLO_CLICKHOUSE", _resolve_clickhouse_connection),
        ("PHLO_DELTA", _resolve_delta_connection),
    ):
        try:
            connections.update(resolve())
        except MissingSecretError as exc:
            if connection_name in wanted:
                raise
            logger.debug("sling_connection_skipped", name=connection_name, missing=exc.name)

    return connections


def _project_env_value(name: str) -> str | None:
    """Read a non-secret default from phlo.yaml env: when host os.environ lacks it.

    Falls back to the project configuration file for ``name`` when the variable
    is not set in the actual environment; returns the phlo.yaml value when found
    and valid, otherwise None.

    """
    try:
        project_config = load_project_config()
    except Exception as exc:
        logger.debug("project_env_lookup_failed", name=name, error=str(exc))
        return None

    env_config = project_config.get("env", {})
    if not isinstance(env_config, dict):
        return None

    value = env_config.get(name)
    return value if isinstance(value, str) and value else None


def _ensure_capabilities_discovered(*kinds: str) -> None:
    """Populate the capability registry only when the requested kinds are absent.

    Lazily discovers capabilities from installed phlo packages when none of the
    requested capability kinds are already registered.
    """
    if any(list_capabilities(kind) for kind in kinds):
        return

    from phlo.application.discovery import discover_capabilities

    discover_capabilities()


def _resolve_sling_connection_capability(
    capability_name: str, connection_name: str
) -> dict[str, dict[str, Any]]:
    """Resolve one provider-owned Sling connection through the neutral seam.

    Providers register a ``sling_connection`` capability exposing
    ``to_sling_connection()``; Sling never imports another provider package.
    """
    _ensure_capabilities_discovered("sling_connection")
    resolution = resolve_capability("sling_connection", capability_name)
    if resolution is None:
        return {}
    provider = resolution.provider
    config = provider.to_sling_connection() if hasattr(provider, "to_sling_connection") else {}
    if not config:
        return {}
    return {connection_name: config}


def _resolve_postgres_connection() -> dict[str, dict[str, Any]]:
    """Resolve Postgres connection through the provider-owned capability."""
    return _resolve_sling_connection_capability("postgres", "PHLO_POSTGRES")


def _resolve_iceberg_connection() -> dict[str, dict[str, Any]]:
    """Resolve Iceberg REST catalogue connection through the provider-owned capability."""
    return _resolve_sling_connection_capability("iceberg", "PHLO_ICEBERG")


def _resolve_clickhouse_connection() -> dict[str, dict[str, Any]]:
    """Resolve ClickHouse connection through the provider-owned capability."""
    return _resolve_sling_connection_capability("clickhouse", "PHLO_CLICKHOUSE")


def _resolve_delta_connection() -> dict[str, dict[str, Any]]:
    """Resolve Delta Lake connection through the provider-owned capability."""
    return _resolve_sling_connection_capability("delta", "PHLO_DELTA")


def _resolve_s3_connection() -> dict[str, dict[str, Any]]:
    """Resolve S3 connection from the active object-store capability.

    Discovers and builds a Sling-compatible S3 connection configuration from the
    active object-store capability provider (e.g., phlo-minio); returns
    {"PHLO_S3": ...} or an empty dict when no object-store capability is
    available.

    """
    _ensure_capabilities_discovered("object_store")
    requested_name = SlingProcessSettings().object_store or _project_env_value("PHLO_OBJECT_STORE")
    resolution = resolve_capability("object_store", requested_name)
    if resolution is None:
        available = list_capabilities("object_store")
        logger.debug(
            "object_store_connection_skipped",
            requested_name=requested_name,
            available=available,
        )
        return {}

    provider = resolution.provider
    if hasattr(provider, "to_sling_connection"):
        config = provider.to_sling_connection()
    else:
        config = {
            key: value
            for key, value in resolution.metadata.items()
            if key in {"type", "endpoint", "access_key_id", "secret_access_key", "region"}
        }

    if not config:
        logger.debug(
            "object_store_connection_missing_config",
            capability_name=resolution.name,
        )
        return {}

    return {"PHLO_S3": config}


def export_sling_env(connections: dict[str, dict[str, Any]]) -> dict[str, str]:
    """Convert connection dicts to Sling environment variable format.

    Sling expects connections as environment variables with JSON values; returns
    a dict mapping each connection name to its JSON-serialized config.

    Example:
        Export connections for environment setup::

            conns = resolve_phlo_connections()
            env_vars = export_sling_env(conns)
            # {"PHLO_POSTGRES": '{"type": "postgres", ...}'}

    """
    import json

    env_vars: dict[str, str] = {}
    for name, config in connections.items():
        env_vars[name] = json.dumps(config)
    return env_vars


def project_connection_names() -> set[str]:
    """Names of the ``connections:`` entries in phlo.yaml (lower case); empty without one."""
    from phlo.connections import configured_connections

    try:
        return set(configured_connections())
    except (OSError, ValueError) as exc:
        logger.debug("project_connections_unreadable", error=str(exc))
        return set()


def resolve_project_connections(names: Iterable[str | None]) -> dict[str, dict[str, Any]]:
    """Sling properties for each named ``connections:`` entry, keyed by upper-case name.

    Names that are not ``connections:`` entries (Sling's own connections, the
    stack's ``PHLO_*`` ones) are left out. A named entry that cannot be used
    (unknown type, missing secret, bad setting) raises PhloConfigError, so a
    replication fails before Sling starts rather than with Sling's own
    "connection not found".
    """
    from phlo.connections import ConnectionsConfigError, sling_connection

    configured = project_connection_names()
    wanted = {name.lower() for name in names if name and name.lower() in configured}
    resolved: dict[str, dict[str, Any]] = {}
    for name in sorted(wanted):
        try:
            resolved[name.upper()] = sling_connection(name)
        except ConnectionsConfigError as exc:
            raise PhloConfigError(
                message=str(exc),
                suggestions=["Run `phlo connections list` to check every configured connection."],
            ) from exc
    return resolved


def target_bulk_options(
    name: str | None, environ: MutableMapping[str, str] | None = None
) -> dict[str, Any]:
    """Target options that carry a connection's ``use_bulk: false`` into a write.

    Sling reads ``use_bulk`` for a target from the replication's target
    options, which default to bulk loading, so a connection that turns bulk
    loading off (a warehouse without stage or volume rights, say) would
    otherwise be ignored on writes. Empty when the connection says nothing.
    """
    import json

    source = os.environ if environ is None else environ
    raw = source.get(str(name).upper()) if name else None
    if not raw:
        return {}
    try:
        properties = json.loads(raw)
    except ValueError:
        return {}
    if not isinstance(properties, dict):
        return {}
    if str(properties.get("use_bulk", "")).lower() == "false":
        return {"use_bulk": False}
    return {}


def apply_sling_connection_env(
    environ: MutableMapping[str, str] | None = None,
    names: Iterable[str | None] = (),
) -> dict[str, str]:
    """Inject resolved Sling connections into an environment mapping.

    Applies auto-discovered Sling connections to ``environ`` (default
    ``os.environ``), preserving existing variables rather than overwriting them,
    then the addresses that the project's secrets and settings hold for ``names``,
    then the ``connections:`` entries ``names`` mentions, which replace any
    variable of the same name (phlo.yaml is the declaration); returns the
    injected environment variables.

    Example:
        Apply connections before running Sling::

            apply_sling_connection_env()
            # Now os.environ contains PHLO_POSTGRES, PHLO_S3, etc.

    """
    target_env = os.environ if environ is None else environ
    names = list(names)
    env_vars = export_sling_env(resolve_phlo_connections(names))
    for name, value in env_vars.items():
        target_env.setdefault(name, value)
    stored = _stored_connections(names, target_env)
    target_env.update(stored)
    declared = apply_project_connection_env(names, target_env)
    return {**env_vars, **stored, **declared}


def _stored_connections(
    names: Iterable[str | None], environ: MutableMapping[str, str]
) -> dict[str, str]:
    """Connections that ``phlo secrets set NAME`` or ``env:`` in phlo.yaml hold as an address.

    A run gets them with the rest of the project's environment. ``phlo sling`` on the
    host does not, so Sling would not know the name there.
    """
    from phlo.config.env import resolve_project_root
    from phlo.config.secret_references import SecretReferenceError, project_secret_lookup

    known = {name.upper() for name in environ}
    lookup = project_secret_lookup(resolve_project_root())
    stored: dict[str, str] = {}
    for name in names:
        if not name or name.upper() in known:
            continue
        for spelling in dict.fromkeys((name, name.upper())):
            try:
                value = lookup(spelling)
            except SecretReferenceError as exc:
                raise PhloConfigError(str(exc)) from exc
            if value:
                stored[spelling] = value
                break
    return stored


def apply_project_connection_env(
    names: Iterable[str | None], environ: MutableMapping[str, str] | None = None
) -> dict[str, str]:
    """Put the ``connections:`` entries ``names`` mentions into the environment for Sling.

    They replace any variable of the same name: phlo.yaml is the declaration.
    """
    target_env = os.environ if environ is None else environ
    declared = export_sling_env(resolve_project_connections(names))
    target_env.update(declared)
    return declared
