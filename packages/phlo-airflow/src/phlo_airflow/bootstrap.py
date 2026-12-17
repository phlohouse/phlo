"""Container start-up steps for the Airflow services phlo runs.

``python -m phlo_airflow.bootstrap create-database`` creates Airflow's
metadata database in the stack's PostgreSQL when it does not exist yet, so a
fresh ``phlo services start`` needs no manual step.
"""

from __future__ import annotations

import os
import sys
from urllib.parse import unquote, urlsplit


def create_database(url: str) -> bool:
    """Create the database ``url`` names; True when it was created."""
    import psycopg2
    from psycopg2 import sql

    parts = urlsplit(url.replace("postgresql+psycopg2://", "postgresql://", 1))
    database = unquote(parts.path.lstrip("/"))
    if not database:
        raise SystemExit("AIRFLOW__DATABASE__SQL_ALCHEMY_CONN names no database")
    maintenance = os.environ.get("POSTGRES_DB") or "postgres"
    connection = psycopg2.connect(
        host=parts.hostname,
        port=parts.port or 5432,
        user=unquote(parts.username or ""),
        password=unquote(parts.password or ""),
        dbname=maintenance,
    )
    connection.autocommit = True
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM pg_database WHERE datname = %s", (database,))
            if cursor.fetchone():
                return False
            cursor.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
            return True
    finally:
        connection.close()


def main(argv: list[str]) -> int:
    if argv[:1] != ["create-database"]:
        print("usage: python -m phlo_airflow.bootstrap create-database", file=sys.stderr)
        return 2
    url = os.environ.get("AIRFLOW__DATABASE__SQL_ALCHEMY_CONN", "")
    if not url:
        print("AIRFLOW__DATABASE__SQL_ALCHEMY_CONN is not set", file=sys.stderr)
        return 1
    created = create_database(url)
    print("Created Airflow database" if created else "Airflow database exists")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
