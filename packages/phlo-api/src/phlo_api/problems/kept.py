"""What the rest of the API asks and tells of kept problems.

It imports nothing that finds problems, because finding them reads tables and jobs, and those
are what asks here.
"""

from __future__ import annotations

from typing import Any

from phlo_api.database import transaction
from phlo_api.errors import BackendUnavailableError
from phlo_api.v1_contract import Environment


def open_problems(env: Environment) -> dict[str, int] | None:
    """How many problems of each kind go on, or None when that cannot be read."""
    try:
        with transaction() as connection, connection.cursor() as cur:
            cur.execute(
                "SELECT kind,count(*) FROM phlo.problem WHERE env=%s AND ended_at IS NULL"
                " GROUP BY kind",
                (env,),
            )
            return dict(cur.fetchall())
    except BackendUnavailableError:
        return None


def lock(cur: Any, env: Environment) -> None:
    """Let one change at a time decide who holds a schedule, until its transaction ends."""
    cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (f"problem-pauses:{env}",))


def let_go(env: Environment, schedule_id: str) -> None:
    """Somebody started or stopped the schedule by hand, so from now on it is theirs."""
    with transaction() as connection, connection.cursor() as cur:
        lock(cur, env)
        cur.execute(
            "UPDATE phlo.problem_pause SET held=false,wanted=false WHERE env=%s AND schedule_id=%s",
            (env, schedule_id),
        )
