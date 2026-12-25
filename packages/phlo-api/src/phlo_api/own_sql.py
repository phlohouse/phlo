"""The SQL that phlo answers itself: who may do what, and the project's settings."""

from __future__ import annotations

from fastapi import Request
from phlo.capabilities.interfaces import AuthPrincipal

from phlo_api import personal_data
from phlo_api.access_sql import AccessWork, make_access_change, plan_access_sql
from phlo_api.settings_sql import SettingsWork, plan_settings_sql, run_settings_sql
from phlo_api.sql_access import DataAccess

OwnWork = AccessWork | SettingsWork


def plan_own_sql(
    request: Request, actor: AuthPrincipal, sql: str, access: DataAccess
) -> OwnWork | None:
    """Check a statement of phlo's own. ``None`` when ``sql`` is for a query engine."""
    return plan_settings_sql(request, actor.subject, sql, access) or plan_access_sql(
        request, actor, sql, access
    )


async def run_own_sql(work: OwnWork) -> None:
    """Make the change, or find what was asked to be shown."""
    if isinstance(work, SettingsWork):
        await run_settings_sql(work)
    elif work.looks is not None and work.access is not None:
        work.answer = await personal_data.shown(work.access, work.looks.tables)
    else:
        await make_access_change(work)


__all__ = ["OwnWork", "plan_own_sql", "run_own_sql"]
