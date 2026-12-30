"""What people asked of the lakehouse: each query that ran, by whom, and on which data."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any

from phlo_api.database import digest_of, remember_name, transaction
from phlo_api.v1_contract import Environment


def persist_query_execution(
    *,
    query_id: str,
    env: Environment,
    actor: str,
    nessie_ref: str,
    statement: str,
    executed_statement: str,
    result: dict[str, Any],
    provider_query_id: str | None,
    engine: str = "trino",
    typed: str | None = None,
    name: str | None = None,
) -> None:
    """Record server-produced execution identity, never a browser result snapshot."""
    with transaction() as connection, connection.cursor() as cur:
        remember_name(cur, actor, name)
        cur.execute(
            """INSERT INTO phlo.query_execution(query_id,env,actor,nessie_ref,engine,statement,
               statement_sha256,executed_statement,result,result_sha256,provider_query_id,typed,
               completed_at)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,now())""",
            (
                query_id,
                env,
                actor,
                nessie_ref,
                engine,
                statement,
                hashlib.sha256(statement.encode()).hexdigest(),
                executed_statement,
                json.dumps(result, default=str),
                digest_of(result),
                provider_query_id,
                typed,
            ),
        )


def list_query_executions(
    env: Environment, nessie_ref: str, limit: int, *, reader: str
) -> list[dict[str, Any]]:
    """List who asked something and when, with the SQL of ``reader`` and of nobody else."""
    with transaction() as connection, connection.cursor() as cur:
        cur.execute(
            """SELECT query_id,env,nessie_ref,engine,statement_sha256,completed_at,
               coalesce(p.name,actor),
               CASE WHEN actor=%s THEN coalesce(typed,statement) END
               FROM phlo.query_execution LEFT JOIN phlo.person p ON p.subject=actor WHERE env=%s AND nessie_ref=%s
               ORDER BY completed_at DESC,query_id DESC LIMIT %s""",
            (reader, env, nessie_ref, limit),
        )
        return [
            dict(
                zip(
                    (
                        "id",
                        "env",
                        "nessie_ref",
                        "engine",
                        "sql_hash",
                        "completed_at",
                        "asked_by",
                        "sql",
                    ),
                    row,
                    strict=True,
                )
            )
            for row in cur.fetchall()
        ]


def count_query_statements(
    env: Environment, nessie_ref: str, since: datetime
) -> list[tuple[str, int]]:
    """How often each statement ran. For counting what was read, never for showing a statement."""
    with transaction() as connection, connection.cursor() as cur:
        cur.execute(
            """SELECT statement,count(*) FROM phlo.query_execution
               WHERE env=%s AND nessie_ref=%s AND completed_at >= %s
               GROUP BY statement ORDER BY count(*) DESC LIMIT 5000""",
            (env, nessie_ref, since),
        )
        return [(row[0], row[1]) for row in cur.fetchall()]


def statements_by_person(
    env: Environment, nessie_ref: str, since: datetime
) -> list[tuple[str, str, int]]:
    """Each statement, who ran it, and how often.

    A statement is for its writer's eyes only. Whoever calls this may show others what
    several people ask alike, and never what one person wrote in it.
    """
    with transaction() as connection, connection.cursor() as cur:
        cur.execute(
            """SELECT statement,actor,count(*) FROM phlo.query_execution
               WHERE env=%s AND nessie_ref=%s AND completed_at >= %s
               GROUP BY statement,actor ORDER BY count(*) DESC LIMIT 5000""",
            (env, nessie_ref, since),
        )
        return [(row[0], row[1], row[2]) for row in cur.fetchall()]


def load_query_execution(query_id: str, env: Environment, actor: str) -> dict[str, Any] | None:
    """Return confidential evidence only to its initiating actor in the same environment."""
    with transaction() as connection, connection.cursor() as cur:
        cur.execute(
            """SELECT nessie_ref,statement,result,completed_at,engine FROM phlo.query_execution
               WHERE query_id=%s AND env=%s AND actor=%s""",
            (query_id, env, actor),
        )
        row = cur.fetchone()
    return (
        dict(zip(("nessie_ref", "statement", "result", "completed_at", "engine"), row, strict=True))
        if row
        else None
    )
