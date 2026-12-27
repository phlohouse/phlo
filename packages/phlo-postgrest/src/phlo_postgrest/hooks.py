"""PostgREST hooks for auto-configuration and schema discovery.

This module provides automated configuration hooks that integrate PostgREST
with Phlo's infrastructure management. It handles dynamic schema discovery
and the PostgREST settings that depend on the current database state.

Functions:
    discover_schemas: Automatically discover user schemas containing tables.
    configure_schemas: Expose published schemas to read-only anonymous callers.

Example:
    $ python -m phlo_postgrest.hooks configure-schemas
    >>> from phlo_postgrest.hooks import discover_schemas
    >>> schemas = discover_schemas()
    >>> print(schemas)
    ['public', 'marts', 'staging']

Run as a standalone module (python -m phlo_postgrest.hooks) for schema auto-configuration rather
than imported directly; builds on phlo.infrastructure.config and phlo.logging.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

import psycopg2
from phlo.config.env import project_env_value
from phlo.config.project import runs_without_containers
from phlo.infrastructure.config import get_project_name_from_config
from phlo.infrastructure.containers import resolve_container_name
from phlo.logging import get_logger, setup_logging

logger = get_logger(__name__)


def _get_config_file() -> Path:
    """Return the PostgREST configuration file path.

    Locates PostgREST configuration within the project's .phlo directory at
    .phlo/postgrest/conf/postgrest.conf; the file may not exist yet if
    PostgREST hasn't been initialized.
    """
    phlo_dir = Path.cwd() / ".phlo"
    return phlo_dir / "postgrest" / "conf" / "postgrest.conf"


def _read_config_values(config_file: Path) -> dict[str, str]:
    """Parse PostgREST configuration file into key-value pairs.

    Extracts configuration directives while handling comments and quoted
    values; returns an empty dict when the file doesn't exist.

    Example:
        >>> config = _read_config_values(Path("postgrest.conf"))
        >>> config.get("db-uri")
        'postgres://user:pass@localhost/db'
    """
    values: dict[str, str] = {}
    if not config_file.exists():
        return values

    for raw_line in config_file.read_text().splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if "#" in line:
            line = line.split("#", 1)[0].strip()
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if (value.startswith('"') and value.endswith('"')) or (
            value.startswith("'") and value.endswith("'")
        ):
            value = value[1:-1]
        values[key] = value

    return values


def _parse_db_uri(db_uri: str) -> dict[str, str]:
    """Parse database URI into connection components.

    Extracts username, password, and database name from a PostgreSQL
    connection URI, handling URL-encoded characters.

    Example:
        >>> _parse_db_uri("postgres://lake:secret@localhost/lakehouse")
        {'username': 'lake', 'password': 'secret', 'database': 'lakehouse'}
    """
    parsed = urlparse(db_uri)
    username = unquote(parsed.username or "")
    password = unquote(parsed.password or "")
    database = parsed.path.lstrip("/")
    return {
        "username": username,
        "password": password,
        "database": database,
    }


def _resolve_container_name(service_name: str) -> str:
    """Return the name of the project's container for a service, such as phlo-postgres-1."""
    return resolve_container_name(service_name, get_project_name_from_config() or Path.cwd().name)


def _discover_schemas_via_docker(db_uri: str) -> list[str]:
    """Discover database schemas by querying PostgreSQL container.

    Executes psql inside the PostgreSQL Docker container to discover all user
    schemas containing tables, excluding system schemas; returns a sorted list
    of schema names.

    Raises: ValueError when db_uri lacks username or database components;
    RuntimeError when the psql command fails or returns an error.

    Example:
        >>> schemas = _discover_schemas_via_docker(
        ...     "postgres://lake:lakepass@postgres/lakehouse"
        ... )
        >>> print(schemas)
        ['marts', 'public', 'staging']
    """
    db_parts = _parse_db_uri(db_uri)
    if not db_parts["username"] or not db_parts["database"]:
        raise ValueError("db-uri must include username and database")

    sql = (
        "SELECT DISTINCT table_schema "
        "FROM information_schema.tables "
        "WHERE table_type = 'BASE TABLE' "
        "AND table_schema NOT LIKE 'pg_%' "
        "AND table_schema != 'information_schema' "
        "AND table_schema != 'hdb_catalog' "
        "ORDER BY table_schema;"
    )

    postgres_container = _resolve_container_name("postgres")
    logger.info(
        "postgrest_schema_discovery_docker_exec_started",
        postgres_container=postgres_container,
        database=db_parts["database"],
        db_user=db_parts["username"],
    )
    cmd = [
        "docker",
        "exec",
    ]
    if db_parts["password"]:
        cmd.extend(["-e", f"PGPASSWORD={db_parts['password']}"])
    cmd.extend(
        [
            postgres_container,
            "psql",
            "-t",
            "-A",
            "-U",
            db_parts["username"],
            "-d",
            db_parts["database"],
            "-c",
            sql,
        ]
    )

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except Exception:
        logger.exception(
            "postgrest_schema_discovery_docker_exec_failed",
            postgres_container=postgres_container,
            database=db_parts["database"],
            db_user=db_parts["username"],
        )
        raise

    if result.returncode != 0:
        stderr_lines = [line for line in result.stderr.splitlines() if line.strip()]
        logger.error(
            "postgrest_schema_discovery_docker_exec_failed",
            postgres_container=postgres_container,
            database=db_parts["database"],
            db_user=db_parts["username"],
            return_code=result.returncode,
            stderr_line_count=len(stderr_lines),
        )
        raise RuntimeError(f"psql failed: {result.stderr.strip()}")

    schemas = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    logger.info(
        "postgrest_schema_discovery_docker_exec_succeeded",
        postgres_container=postgres_container,
        database=db_parts["database"],
        db_user=db_parts["username"],
        schema_count=len(schemas),
        schemas=schemas,
    )
    return schemas


def _run_on_process(user: str, database: str, sql: str) -> None:
    """Run SQL on a PostgreSQL that is a process of this computer."""
    root = Path.cwd()
    connection = psycopg2.connect(
        host="127.0.0.1",
        port=int(project_env_value("POSTGRES_PORT", project_root=root) or 10000),
        dbname=database,
        user=user,
        password=project_env_value("POSTGRES_PASSWORD", project_root=root),
    )
    try:
        with connection, connection.cursor() as cursor:
            cursor.execute(sql)
    finally:
        connection.close()


def _run_psql(db_uri: str, sql: str) -> None:
    """Run a SQL statement in the project's PostgreSQL, in its container if it has one."""
    db_parts = _parse_db_uri(db_uri)
    if not db_parts["username"] or not db_parts["database"]:
        raise ValueError("db-uri must include username and database")
    if runs_without_containers(Path.cwd()):
        _run_on_process(db_parts["username"], db_parts["database"], sql)
        return

    postgres_container = _resolve_container_name("postgres")
    cmd = ["docker", "exec"]
    if db_parts["password"]:
        cmd.extend(["-e", f"PGPASSWORD={db_parts['password']}"])
    cmd.extend(
        [
            postgres_container,
            "psql",
            "-v",
            "ON_ERROR_STOP=1",
            "-U",
            db_parts["username"],
            "-d",
            db_parts["database"],
            "-c",
            sql,
        ]
    )
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except Exception:
        logger.exception(
            "postgrest_schema_reload_psql_failed",
            postgres_container=postgres_container,
            database=db_parts["database"],
            db_user=db_parts["username"],
        )
        raise
    if result.returncode != 0:
        stderr_lines = [line for line in result.stderr.splitlines() if line.strip()]
        logger.error(
            "postgrest_schema_reload_psql_failed",
            postgres_container=postgres_container,
            database=db_parts["database"],
            db_user=db_parts["username"],
            return_code=result.returncode,
            stderr_line_count=len(stderr_lines),
        )
        raise RuntimeError(f"psql failed: {result.stderr.strip()}")


def _get_db_uri() -> str:
    """Read db-uri from postgrest.conf."""
    config_file = _get_config_file()
    if not config_file.exists():
        raise FileNotFoundError(f"Config file not found at {config_file}")

    config_values = _read_config_values(config_file)
    db_uri = config_values.get("db-uri")
    if not db_uri:
        raise ValueError("db-uri not found in PostgREST config")
    return db_uri


def reload_schema() -> None:
    """Ask PostgREST to reload its schema cache without restarting the container."""
    db_uri = _get_db_uri()
    _run_psql(db_uri, "NOTIFY pgrst, 'reload schema';")
    logger.info("postgrest_schema_reload_notified")


def discover_schemas() -> list[str]:
    """Discover all user schemas containing tables.

    Reads PostgREST configuration to obtain database connection details, then
    queries the database for all non-system schemas with tables.

    Raises: FileNotFoundError when the PostgREST configuration file is missing;
    ValueError when db-uri is not configured in PostgREST config.

    Example:
        >>> from phlo_postgrest.hooks import discover_schemas
        >>> schemas = discover_schemas()
        >>> print(schemas)
        ['marts', 'public']
    """
    db_uri = _get_db_uri()
    return _discover_schemas_via_docker(db_uri)


ANON_ROLE = "anon"
API_SCHEMA = "api"
_IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]*$")


def _mart_schema() -> str:
    """Return the schema phlo publishes serving tables to (POSTGRES_MART_SCHEMA)."""
    schema = (project_env_value("POSTGRES_MART_SCHEMA", project_root=Path.cwd()) or "").strip()
    schema = schema or "marts"
    if not _IDENTIFIER.match(schema):
        raise ValueError(f"POSTGRES_MART_SCHEMA must be a plain lowercase identifier: {schema!r}")
    return schema


def anonymous_access_sql(mart_schema: str) -> str:
    """Return idempotent SQL giving the anonymous role read-only access.

    Anonymous callers may read published marts and the ``api`` schema that
    ``phlo postgrest generate-views`` fills. They get no write privileges and
    nothing in Dagster, Nessie, Polaris or phlo's own schemas.
    """
    return f"""
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ANON_ROLE}') THEN
    CREATE ROLE {ANON_ROLE} NOLOGIN NOINHERIT;
  END IF;
END
$$;
GRANT {ANON_ROLE} TO CURRENT_USER;
CREATE SCHEMA IF NOT EXISTS {API_SCHEMA};
CREATE SCHEMA IF NOT EXISTS {mart_schema};
GRANT USAGE ON SCHEMA {API_SCHEMA}, {mart_schema} TO {ANON_ROLE};
GRANT SELECT ON ALL TABLES IN SCHEMA {mart_schema} TO {ANON_ROLE};
ALTER DEFAULT PRIVILEGES IN SCHEMA {mart_schema} GRANT SELECT ON TABLES TO {ANON_ROLE};
"""


def follow_tables_sql(mart_schema: str) -> str:
    """Return idempotent SQL that makes PostgREST see a new or changed table by itself.

    PostgREST keeps its list of tables in memory and rereads it when told to. An
    event trigger tells it after every change of a served table, whoever makes it.
    Only a superuser may create one, so another database user keeps
    ``phlo postgrest reload-schema``.
    """
    return f"""
CREATE SCHEMA IF NOT EXISTS phlo;
CREATE OR REPLACE FUNCTION phlo.postgrest_follow_tables() RETURNS event_trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
DECLARE
  changed boolean;
BEGIN
  IF TG_EVENT = 'sql_drop' THEN
    SELECT bool_or(schema_name IN ('{mart_schema}', '{API_SCHEMA}')) INTO changed
      FROM pg_event_trigger_dropped_objects();
  ELSE
    SELECT bool_or(schema_name IN ('{mart_schema}', '{API_SCHEMA}')) INTO changed
      FROM pg_event_trigger_ddl_commands();
  END IF;
  IF changed THEN
    NOTIFY pgrst, 'reload schema';
  END IF;
END
$$;
DO $$
BEGIN
  DROP EVENT TRIGGER IF EXISTS phlo_postgrest_tables_changed;
  DROP EVENT TRIGGER IF EXISTS phlo_postgrest_tables_dropped;
  CREATE EVENT TRIGGER phlo_postgrest_tables_changed ON ddl_command_end
    EXECUTE FUNCTION phlo.postgrest_follow_tables();
  CREATE EVENT TRIGGER phlo_postgrest_tables_dropped ON sql_drop
    EXECUTE FUNCTION phlo.postgrest_follow_tables();
EXCEPTION WHEN insufficient_privilege THEN
  RAISE NOTICE 'PostgREST needs phlo postgrest reload-schema after a new table';
END
$$;
"""


def _project_db_uri(config_db_uri: str) -> str:
    """Use the project's POSTGRES_USER and POSTGRES_DB over the static template.

    The container gets its real URI from PGRST_DB_URI; the template's db-uri
    only holds development defaults.
    """
    parsed = urlparse(config_db_uri)
    parts = _parse_db_uri(config_db_uri)
    root = Path.cwd()
    user = project_env_value("POSTGRES_USER", project_root=root) or parts["username"]
    database = project_env_value("POSTGRES_DB", project_root=root) or parts["database"]
    host = parsed.hostname or "postgres"
    return f"postgresql://{quote(user, safe='')}@{host}/{quote(database, safe='')}"


def _exposed_schemas_sql(database: str, mart_schema: str) -> str:
    """Return SQL that tells PostgREST which schemas to serve, now and after a restart.

    PostgREST reads settings stored on its database role over its config file.
    The file is a template that every ``phlo services add`` writes again, so a
    value kept there would be lost.
    """
    quoted_database = '"' + database.replace('"', '""') + '"'
    return f"""
ALTER ROLE CURRENT_USER IN DATABASE {quoted_database}
  SET pgrst.db_schemas = '{mart_schema},{API_SCHEMA}';
NOTIFY pgrst, 'reload config';
NOTIFY pgrst, 'reload schema';
"""


def configure_schemas() -> None:
    """Expose published marts read-only through a least-privilege anonymous role.

    Creates the ``anon`` role, grants it SELECT on the published mart schema
    (``POSTGRES_MART_SCHEMA``, default ``marts``) and USAGE on ``api``, then
    points PostgREST at those schemas and has it follow the tables in them.
    PostgREST applies all of it while it runs.

    A missing PostgREST configuration is logged and skipped. Raises:
    ValueError when db-uri is missing or POSTGRES_MART_SCHEMA is unsafe;
    RuntimeError when the role setup fails.
    """
    config_file = _get_config_file()
    if not config_file.exists():
        logger.warning("Config file not found at %s", config_file)
        return

    # Run as the project's Postgres user, which also publishes marts, so the
    # default privileges cover tables it publishes later.
    db_uri = _project_db_uri(_get_db_uri())
    mart_schema = _mart_schema()
    database = _parse_db_uri(db_uri)["database"]
    _run_psql(
        db_uri,
        anonymous_access_sql(mart_schema)
        + follow_tables_sql(mart_schema)
        + _exposed_schemas_sql(database, mart_schema),
    )
    logger.info("postgrest_schemas_exposed", schemas=f"{mart_schema},{API_SCHEMA}")


if __name__ == "__main__":
    setup_logging()

    if len(sys.argv) > 1 and sys.argv[1] == "configure-schemas":
        configure_schemas()
    elif len(sys.argv) > 1 and sys.argv[1] == "reload-schema":
        reload_schema()
    else:
        logger.info("Usage: python -m phlo_postgrest.hooks configure-schemas|reload-schema")
