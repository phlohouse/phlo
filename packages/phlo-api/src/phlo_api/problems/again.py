"""Running a failing check again on its table as it is now, without a load."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from phlo.table_checks import TableCheck
from starlette.requests import Request

from phlo_api.api import v1_query
from phlo_api.api.v1 import _target
from phlo_api.api.v1_assets import declared_tables
from phlo_api.checks_after_change import CheckView, TableChecks
from phlo_api.errors import ConflictError, UnprocessableInputError
from phlo_api.problems import store
from phlo_api.problems.finding import check_title
from phlo_api.sql_access import QUERY, access_of
from phlo_api.v1_contract import Environment

_SECONDS = 30.0


async def check_of(
    request: Request, env: Environment, problem: store.Problem, allowed: frozenset[str]
) -> TableCheck | None:
    """The check as SQL, or None for one that only a load can run."""
    if problem.kind != "check":
        return None
    location = _target(request, env, allowed_query=allowed).dagster_location
    checks: Sequence[TableCheck] = next(
        (
            table.checks
            for table in await declared_tables(location)
            if table.written_by == problem.asset_ids[0]
        ),
        (),
    )
    return next((one for one in checks if one.name == problem.facts.get("check")), None)


async def run_again(request: Request, env: Environment, check: TableCheck) -> CheckView:
    """How the check goes now, counted with what the caller may read."""
    workspace = v1_query._workspace(request, env, sessions=False)
    access = access_of(request, env)
    checks = TableChecks(
        [check], workspace.engine, workspace.scope, lambda table: access.may(QUERY, table)
    )
    (view,) = await checks.run(_SECONDS)
    if view.passed is None:
        raise UnprocessableInputError(view.reason or "The check could not run.")
    return view


def keep_result(
    cur: Any, env: Environment, problem: store.Problem, view: CheckView, actor: str
) -> None:
    """Close the problem when no row fails any more, or note how many still do."""
    if problem.ended_at is not None:
        raise ConflictError("It is over already.")
    now = datetime.now(UTC)
    facts = {**problem.facts, "checked_at": now.isoformat()}
    title = problem.title
    if not view.passed:
        facts["failed_rows"] = view.rows
        title = check_title(view.name, problem.says, view.rows)
    store.set_facts(cur, env, problem.problem_id, title, facts)
    if view.passed:
        store.end(cur, env, problem.problem_id, now)
        store.note_event(cur, env, problem.problem_id, None, "over", {"checked_by": actor})
    else:
        store.note_event(cur, env, problem.problem_id, actor, "checked", {"rows": view.rows})
