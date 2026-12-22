"""The project's own PostgreSQL, as its settings and generated secrets describe it.

Commands on the host and code in the pipeline containers must agree on where
the project keeps its metadata. Reading the project configuration rather than
the process environment lets a command on the host find the same database, with
no setting of its own.
"""

from __future__ import annotations

from urllib.parse import quote

from phlo.config.base import BaseConfig
from phlo.config.network import resolve_host
from phlo.config.secrets import require_secret


class _ProjectDatabaseSettings(BaseConfig):
    postgres_host: str = "postgres"
    postgres_port: int = 5432
    postgres_user: str = "phlo"
    postgres_password: str = ""
    postgres_db: str = "phlo"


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
