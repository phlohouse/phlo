"""The project's own PostgreSQL, as its settings and generated secrets describe it.

Commands on the host and code in the pipeline containers must agree on where
the project keeps its metadata. Reading the project configuration rather than
the process environment lets a command on the host find the same database, with
no setting of its own.
"""

from __future__ import annotations

from urllib.parse import quote

from pydantic import Field

from phlo.config.base import BaseConfig
from phlo.config.network import resolve_host
from phlo.config.project import (
    get_enabled_disabled_service_names,
    load_project_config,
    runs_without_containers,
)
from phlo.config.secrets import require_secret


class _ProjectDatabaseSettings(BaseConfig):
    postgres_host: str = Field("postgres", description="Host name of the project's PostgreSQL.")
    postgres_port: int = Field(5432, description="Port of the project's PostgreSQL.")
    postgres_user: str = Field("phlo", description="User of the project's PostgreSQL.")
    postgres_password: str = Field("", description="Password of the project's PostgreSQL.")
    postgres_db: str = Field("phlo", description="Database in the project's PostgreSQL.")


def project_database_url() -> str:
    """Return the connection string of the project's PostgreSQL.

    The password has no default: when the project has none, this raises
    ``MissingSecretError``, which says how to set it.
    """
    project = _ProjectDatabaseSettings()
    host, port = resolve_host(
        project.postgres_host, project.postgres_port, port_env_var="POSTGRES_PORT"
    )
    user = quote(project.postgres_user, safe="")
    password = quote(require_secret(project.postgres_password, "POSTGRES_PASSWORD"), safe="")
    return f"postgresql://{user}:{password}@{host}:{port}/{quote(project.postgres_db, safe='')}"


def project_has_database() -> bool:
    """Whether the project has a PostgreSQL to keep anything in, reachable now or not.

    Only a project without containers, that enables no services and names no server or
    password, has none. Whatever is unclear counts as one.
    """
    if not runs_without_containers():
        return True
    if get_enabled_disabled_service_names(load_project_config())[0]:
        return True
    return bool(
        _ProjectDatabaseSettings().model_fields_set & {"postgres_host", "postgres_password"}
    )
