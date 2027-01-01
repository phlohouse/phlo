"""Superset hooks for automatic configuration.

This module provides hooks for configuring Apache Superset integration with
phlo's query engine capabilities. It handles automatic database connection
setup, authentication, and health checking.

Functions in this module are designed to be called during service startup
or manually via the CLI to provision Superset with database connections
from discovered query engine capabilities.

Example:
    >>> from phlo_superset.hooks import add_query_engine_database
    >>> add_query_engine_database()

Provisions Superset databases from query engines discovered through phlo.application.discovery.
"""

from __future__ import annotations

import json
import os
import time
from typing import Any
from urllib.parse import SplitResult, quote, urlsplit, urlunsplit

import requests
from phlo.application.discovery import discover_capabilities
from phlo.capabilities import resolve_capability
from phlo.capabilities.read_only_query import ReadOnlyQueryUnavailable
from phlo.capabilities.resolver import resolve_read_only_query
from phlo.config.env import load_project_env
from phlo.config.project import get_default_environment_ref
from phlo.config.query_auth import query_auth_enabled
from phlo.config.tls import tls_enabled
from phlo.logging import get_logger, setup_logging

from phlo_superset.settings import get_settings

logger = get_logger(__name__)


def _superset_admin_credentials() -> tuple[str, str]:
    """Resolve Superset admin credentials from env or standard settings files."""
    admin_user = os.environ.get("SUPERSET_ADMIN_USER")
    admin_password = os.environ.get("SUPERSET_ADMIN_PASSWORD")
    if admin_user and admin_password:
        return admin_user, admin_password

    settings = get_settings()
    resolved_user = admin_user or settings.superset_admin_user
    resolved_password = admin_password or settings.superset_admin_password
    return resolved_user, resolved_password


def _superset_auth_provider() -> str:
    """Return the Superset authentication provider for API logins
    (SUPERSET_AUTH_PROVIDER, default 'db').

    Example:
        >>> provider = _superset_auth_provider()
        >>> print(provider)
        'db'

    """
    return os.environ.get("SUPERSET_AUTH_PROVIDER", "db")


def _superset_database_name() -> str:
    """Return the logical database name displayed in Superset: explicit
    SUPERSET_DATABASE_NAME, else a catalogue key from query engine capability
    metadata, else what its read-only path reads, such as DuckDB's ``lake``.

    Raises RuntimeError when none of them provides a name.

    Example:
        >>> name = _superset_database_name()
        >>> print(name)
        'my_catalog'

    """
    configured = os.environ.get("SUPERSET_DATABASE_NAME")
    if configured:
        return configured

    discover_capabilities()
    resolution = resolve_capability("query_engine", _query_engine_name())
    if resolution is not None:
        for key in ("default_catalog", "catalog", "catalog_name"):
            value = resolution.metadata.get(key)
            if isinstance(value, str) and value:
                return value

    _, _, scope = _read_only_engine()
    return scope


def _read_only_engine() -> tuple[str, str, str]:
    """The SQL dialect, the environment and the name of what the project's query engine reads."""
    discover_capabilities()
    env, ref = get_default_environment_ref()
    try:
        _, engine = resolve_read_only_query(_query_engine_name())
        return engine.sql_dialect, env, engine.scope(env, ref)
    except ReadOnlyQueryUnavailable as exc:
        raise RuntimeError(f"Superset has nothing to connect to. {exc}") from exc


def _query_engine_name() -> str | None:
    """Return the SUPERSET_QUERY_ENGINE capability name for Superset to connect
    to, or None to auto-discover an appropriate engine.

    Example:
        >>> engine = _query_engine_name()
        >>> print(engine)
        'trino'

    """
    return os.environ.get("SUPERSET_QUERY_ENGINE")


def _configured_database_uri() -> str | None:
    """Return the SUPERSET_DATABASE_URI SQLAlchemy override, or None when unset,
    bypassing capability-based URI discovery.

    Example:
        >>> uri = _configured_database_uri()
        >>> if uri:
        ...     print(uri)
        'trino://localhost:8080/mycatalog'

    """
    uri = os.environ.get("SUPERSET_DATABASE_URI")
    if uri:
        return uri
    return None


def _discover_query_engine_database_uri() -> str:
    """Build a SQLAlchemy URI from query_engine capability metadata: either a
    direct sqlalchemy_uri or a sqlalchemy_uri_template with placeholders like
    {host} and {port}.

    Raises RuntimeError when the capability cannot be resolved, its metadata
    lacks URI information, or template formatting is missing required keys.

    Example:
        >>> uri = _discover_query_engine_database_uri()
        >>> print(uri)
        'trino://user:pass@localhost:8080/catalog'

    """
    discover_capabilities()
    resolution = resolve_capability("query_engine", _query_engine_name())
    if resolution is None:
        target = _query_engine_name() or "query_engine"
        raise RuntimeError(
            "Superset database URI is not configured. Set SUPERSET_DATABASE_URI or "
            f"install/configure capability '{target}'."
        )

    metadata = resolution.metadata
    direct_uri = metadata.get("sqlalchemy_uri")
    if isinstance(direct_uri, str) and direct_uri:
        return direct_uri

    template = metadata.get("sqlalchemy_uri_template")
    if isinstance(template, str) and template:
        try:
            return template.format(**metadata)
        except KeyError as exc:
            missing = exc.args[0]
            raise RuntimeError(
                f"Query engine metadata is missing '{missing}' required for Superset SQLAlchemy URI."
            ) from exc

    raise RuntimeError(
        "Superset requires SUPERSET_DATABASE_URI or query_engine capability metadata "
        "with sqlalchemy_uri/sqlalchemy_uri_template."
    )


# The name by which Trino and the API know Superset.
_USER = "superset"
# Where the stack CA is mounted in the Superset container with TLS on.
_CONTAINER_CA_BUNDLE = "/etc/phlo/tls/ca-bundle.crt"


def _stack_connection(uri: str) -> tuple[str, dict[str, Any]]:
    """The URI and ``extra`` for the stack's own Trino or API, signed in as Superset.

    Trino is reached by HTTPS with TLS, and asks who it is with query_auth. The API always
    does. Leaves any other database untouched. The password goes into the URI, which
    Superset stores encrypted and shows masked.
    """
    extra: dict[str, Any] = {"allows_virtual_table_explore": True}
    parts = urlsplit(uri)
    if parts.scheme == "phlo":
        return _by_api(parts), extra
    # ast-grep-ignore: no-tool-name-check, reason: the address of the stack's Trino in a database URI
    if parts.scheme != "trino" or parts.hostname != "trino":
        return uri, extra
    env = load_project_env()
    if tls_enabled(env):
        extra["engine_params"] = {
            "connect_args": {"http_scheme": "https", "verify": _CONTAINER_CA_BUNDLE}
        }
    if query_auth_enabled(env) and parts.password is None:
        password = env.get("SUPERSET_TRINO_PASSWORD", "")
        if not password:
            raise RuntimeError(
                "Trino accepts only signed-in identities (query_auth), but "
                "SUPERSET_TRINO_PASSWORD is not set: run phlo services init"
            )
        return _signed_in(parts, password), extra
    return urlunsplit(parts if parts.username else _signed_in_as(parts, _USER)), extra


def _signed_in_as(parts: SplitResult, who: str) -> SplitResult:
    port = f":{parts.port}" if parts.port else ""
    return parts._replace(netloc=f"{who}@{parts.hostname}{port}")


def _signed_in(parts: SplitResult, password: str) -> str:
    who = f"{parts.username or _USER}:{quote(password, safe='')}"
    return urlunsplit(_signed_in_as(parts, who))


def _by_api(parts: SplitResult) -> str:
    """The URI that phlo's own driver takes, which begins with the query engine's SQL."""
    token = load_project_env().get("SUPERSET_API_TOKEN", "")
    if not token:
        raise RuntimeError(
            "Superset reads tables through the API, and SUPERSET_API_TOKEN is not set: "
            "run phlo services init"
        )
    dialect, env, _ = _read_only_engine()
    named = parts._replace(scheme=f"{dialect}+phlo", path=f"/{env}")
    return _signed_in(named, token)


def _masked(uri: str) -> str:
    parts = urlsplit(uri)
    if parts.password is None:
        return uri
    return uri.replace(f":{parts.password}@", ":***@", 1)


def _existing_database_id(session: requests.Session, superset_url: str, name: str) -> int | None:
    response = session.get(f"{superset_url}/api/v1/database/", timeout=10)
    for database in response.json().get("result", []):
        if database.get("database_name") == name:
            return int(database["id"])
    return None


def add_query_engine_database() -> bool:
    """Provision the configured query-engine database connection in Superset:
    wait for health (up to 60 seconds), authenticate, fetch a CSRF token, then
    create a read-only, synchronous SQL Lab connection if it does not
    already exist. Errors are logged, never raised; the return
    value says whether the connection exists afterwards.

    Environment:
        SUPERSET_URL: Superset base URL (default: http://localhost:<SUPERSET_PORT>).
        SUPERSET_ADMIN_USER: Admin username for API authentication (required).
        SUPERSET_ADMIN_PASSWORD: Admin password for API authentication (required).
        SUPERSET_DATABASE_NAME: Logical name for the database in Superset UI.
        SUPERSET_DATABASE_URI: Direct SQLAlchemy URI (optional).
        SUPERSET_QUERY_ENGINE: Query engine capability name for auto-discovery.

    Example:
        >>> from phlo_superset.hooks import add_query_engine_database
        >>> add_query_engine_database()
        # Database connection is now available in Superset

    """
    start = time.perf_counter()
    admin_user, admin_password = _superset_admin_credentials()
    if not admin_user or not admin_password:
        logger.error(
            "superset_admin_credentials_missing",
            admin_user_set=bool(admin_user),
            admin_password_set=bool(admin_password),
        )
        return False
    superset_url = os.environ.get(
        "SUPERSET_URL", f"http://localhost:{get_settings().superset_port}"
    )
    logger.info(
        "superset_add_query_engine_database_started",
        superset_url=superset_url,
    )

    # Wait for Superset to be ready
    for attempt in range(30):
        try:
            resp = requests.get(f"{superset_url}/health", timeout=5)
            if resp.status_code == 200:
                logger.info(
                    "superset_health_check_ready",
                    superset_url=superset_url,
                    attempts=attempt + 1,
                )
                break
        except requests.RequestException:
            pass
        logger.debug(
            "superset_health_check_retry",
            superset_url=superset_url,
            attempt=attempt + 1,
            max_attempts=30,
        )
        time.sleep(2)
    else:
        logger.error(
            "superset_health_check_failed",
            superset_url=superset_url,
            attempts=30,
            elapsed_ms=round((time.perf_counter() - start) * 1000, 2),
        )
        return False

    session = requests.Session()

    # Login to get CSRF token and session
    try:
        logger.info("superset_login_started", superset_url=superset_url, username=admin_user)
        login_resp = session.post(
            f"{superset_url}/api/v1/security/login",
            json={
                "username": admin_user,
                "password": admin_password,
                "provider": _superset_auth_provider(),
            },
            timeout=10,
        )
        login_resp.raise_for_status()
        access_token = login_resp.json().get("access_token")
        session.headers["Authorization"] = f"Bearer {access_token}"
        logger.info("superset_login_completed", superset_url=superset_url)
    except requests.RequestException as exc:
        logger.error(
            "superset_login_failed",
            superset_url=superset_url,
            error=str(exc),
        )
        return False

    # Get CSRF token
    try:
        csrf_resp = session.get(f"{superset_url}/api/v1/security/csrf_token/", timeout=10)
        csrf_token = csrf_resp.json().get("result")
        session.headers["X-CSRFToken"] = csrf_token
        logger.info("superset_csrf_token_loaded", superset_url=superset_url)
    except requests.RequestException as exc:
        logger.warning(
            "superset_csrf_token_load_failed",
            superset_url=superset_url,
            error=str(exc),
        )

    try:
        database_name = _superset_database_name()
    except RuntimeError as exc:
        logger.error("superset_database_name_resolution_failed", error=str(exc))
        return False

    try:
        configured_uri = _configured_database_uri() or _discover_query_engine_database_uri()
        database_uri, extra = _stack_connection(configured_uri)
    except RuntimeError as exc:
        logger.error("superset_database_uri_resolution_failed", error=str(exc))
        return False

    # An existing connection is brought up to date, so turning TLS or query
    # sign-in on later still reaches Trino.
    try:
        existing_id = _existing_database_id(session, superset_url, database_name)
    except requests.RequestException as exc:
        logger.warning(
            "superset_database_list_failed",
            superset_url=superset_url,
            error=str(exc),
        )
        existing_id = None

    database_payload = {
        "database_name": database_name,
        "sqlalchemy_uri": database_uri,
        "expose_in_sqllab": True,
        # The stack runs no Celery worker or results backend, so async queries
        # would fail; and lake writes go through phlo pipelines, not SQL Lab.
        "allow_run_async": False,
        "allow_ctas": False,
        "allow_cvas": False,
        "allow_dml": False,
        "extra": json.dumps(extra),
    }
    if existing_id is not None:
        return _update_database(
            session, superset_url, existing_id, database_name, database_payload, start
        )

    try:
        logger.info(
            "superset_query_engine_database_create_started",
            superset_url=superset_url,
            database_name=database_name,
            sqlalchemy_uri=_masked(database_uri),
        )
        resp = session.post(
            f"{superset_url}/api/v1/database/",
            json=database_payload,
            timeout=30,
        )
        resp.raise_for_status()
        logger.info(
            "superset_query_engine_database_create_completed",
            superset_url=superset_url,
            database_name=database_name,
            elapsed_ms=round((time.perf_counter() - start) * 1000, 2),
        )
    except requests.RequestException as exc:
        logger.error(
            "superset_query_engine_database_create_failed",
            superset_url=superset_url,
            database_name=database_name,
            error=str(exc),
            elapsed_ms=round((time.perf_counter() - start) * 1000, 2),
        )
        return False
    return True


def _update_database(
    session: requests.Session,
    superset_url: str,
    database_id: int,
    database_name: str,
    payload: dict[str, Any],
    start: float,
) -> bool:
    """Bring an existing connection's URI and engine settings up to date."""
    update = {key: payload[key] for key in ("sqlalchemy_uri", "extra")}
    try:
        resp = session.put(f"{superset_url}/api/v1/database/{database_id}", json=update, timeout=30)
        resp.raise_for_status()
    except requests.RequestException as exc:
        logger.error(
            "superset_query_engine_database_update_failed",
            superset_url=superset_url,
            database_name=database_name,
            error=str(exc),
        )
        return False
    logger.info(
        "superset_query_engine_database_exists",
        superset_url=superset_url,
        database_name=database_name,
        elapsed_ms=round((time.perf_counter() - start) * 1000, 2),
    )
    return True


def publish_semantic_models() -> bool:
    """Publish the project's semantic layer (``domains/*/metrics/*.yml``) as Superset datasets.

    A project without a semantic layer publishes nothing and succeeds. Errors
    are logged; the return value says whether publication succeeded.
    """
    from pathlib import Path

    from phlo.semantic.definitions import project_semantic_layer
    from phlo.semantic.errors import SemanticError

    from phlo_superset.semantic import SupersetSemanticSink

    try:
        layer = project_semantic_layer(Path.cwd())
    except SemanticError as exc:
        logger.error("superset_semantic_definition_invalid", error=str(exc))
        return False
    if layer is None:
        logger.info("superset_semantic_layer_not_configured")
        return True
    try:
        report = SupersetSemanticSink().publish(layer)
    except SemanticError as exc:
        logger.error("superset_semantic_publish_failed", error=str(exc))
        return False
    logger.info("superset_semantic_published", **report.to_dict())
    return True


if __name__ == "__main__":
    import sys

    setup_logging()

    # `phlo services start` and `add` report the failure in these words.
    if len(sys.argv) > 1 and sys.argv[1] == "add-database":
        if not add_query_engine_database():
            sys.exit(
                "Superset has no connection to your tables yet. "
                "`phlo services logs superset` shows whether it is up; "
                "then run `phlo services start` to try again."
            )
    elif len(sys.argv) > 1 and sys.argv[1] == "publish-semantic-models":
        if not publish_semantic_models():
            sys.exit(
                "The project's metrics are not in Superset yet. Once their tables are loaded, "
                "run `phlo semantic publish`."
            )
    else:
        logger.info("Usage: python -m phlo_superset.hooks add-database | publish-semantic-models")
