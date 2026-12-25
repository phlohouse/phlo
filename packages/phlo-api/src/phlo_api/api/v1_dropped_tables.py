"""The tables that were dropped, and bringing one back."""

from __future__ import annotations

import asyncio
from functools import partial
from typing import Annotated

from fastapi import APIRouter, Query, Request
from phlo.exceptions import PhloConfigError
from phlo.storage.dropped import LOOK_BACK_DAYS, dropped_report
from pydantic import AwareDatetime, Field

from phlo_api.api.operation_controls import audit_operation, enforce_rate_limit
from phlo_api.api.v1 import _target
from phlo_api.data_changes import (
    CHANGE_SECONDS,
    main_is_closed,
    person,
    require_no_approval,
    require_open_main,
)
from phlo_api.dropped_tables import bring_back
from phlo_api.errors import BackendUnavailableError
from phlo_api.sql_access import access_of, require_nothing_hidden, something_hidden
from phlo_api.v1_contract import Environment, WireModel

router = APIRouter(tags=["v1 dropped tables"])

_READ_SECONDS = 20.0
# Just a schema and a name: a store could read more parts as another table than the one checked.
_DROPPED_NAME = r"^[^.\s]+\.[^.\s]+$"
_NAME = r"^[a-z_][a-z0-9_]{0,127}\.[a-z_][a-z0-9_]{0,127}$"


class DroppedTableView(WireModel):
    # The name that it had, as ``schema.table``.
    table: str
    # Tells this drop from another one of the same name.
    drop_id: str
    dropped_at: AwareDatetime = Field(strict=False)
    # Who dropped it, where the lakehouse knows.
    dropped_by: str | None
    # When it is deleted for good, where the lakehouse knows.
    kept_until: AwareDatetime | None = Field(strict=False)
    # Whether there is a table of that name again, so that this one needs another.
    name_taken: bool
    # Whether the caller may bring it back.
    may_restore: bool


class DroppedTables(WireModel):
    env: Environment
    # Why this lakehouse cannot bring tables back, or null when it can.
    unavailable: str | None
    days: int
    # The last one dropped first.
    items: list[DroppedTableView]


class RestoreDroppedTable(WireModel):
    table: str = Field(pattern=_DROPPED_NAME, max_length=512)
    drop_id: str = Field(min_length=1, max_length=128)
    # Another name for it, when its own is taken.
    as_name: str | None = Field(default=None, pattern=_NAME)


class RestoredTable(WireModel):
    env: Environment
    table: str


@router.get("/dropped-tables", response_model=DroppedTables)
async def v1_dropped_tables(
    request: Request,
    env: Environment = Query(),
    days: Annotated[int, Query(ge=1, le=3650)] = LOOK_BACK_DAYS,
) -> DroppedTables:
    """List the tables that were dropped and can still be brought back."""
    target = _target(request, env, allowed_query=frozenset({"env", "days"}))
    access = access_of(request, env)
    try:
        rows = await asyncio.wait_for(
            asyncio.to_thread(dropped_report, days, ref=target.nessie_ref, shown=access.may_know),
            timeout=_READ_SECONDS,
        )
    except PhloConfigError as exc:
        return DroppedTables(env=env, unavailable=exc.message, days=days, items=[])
    except TimeoutError as exc:
        raise BackendUnavailableError(
            "It took too long to look for dropped tables. Ask for fewer days."
        ) from exc
    except Exception as exc:
        raise BackendUnavailableError("The dropped tables could not be read.") from exc
    closed = main_is_closed(target.nessie_ref)

    def may_restore(table: str) -> bool:
        return not closed and access.may_write(table) and not something_hidden(access, table)

    return DroppedTables(
        env=env,
        unavailable=None,
        days=days,
        items=[DroppedTableView(**row, may_restore=may_restore(row["table"])) for row in rows],
    )


@router.post("/dropped-tables/restore", response_model=RestoredTable)
async def v1_dropped_table_restore(
    request: Request, payload: RestoreDroppedTable, env: Environment = Query()
) -> RestoredTable:
    """Bring a dropped table back with its rows, under its old name or another."""
    from phlo_api.api.v1_assets import declared_tables

    target = _target(request, env)
    access = access_of(request, env)
    subject = access.principal.subject
    enforce_rate_limit(subject, "dropped_table_restore")
    old, new = payload.table.lower(), payload.as_name or payload.table.lower()
    # Under another name its rows would be read by whoever may read that one.
    access.require_write({old, new})
    require_nothing_hidden(access, old)
    if new != old:
        access.require_read([old])
        require_nothing_hidden(access, new)
        await require_no_approval(new, partial(declared_tables, target.dagster_location))
    require_open_main(target.nessie_ref)

    def audit(outcome: str) -> None:
        audit_operation(
            operation="v1_dropped_table_restore",
            target=f"{env}:{target.nessie_ref}:{old}",
            dry_run=False,
            auth={"subject": subject, "scopes": []},
            payload=payload.model_dump(),
            result={"outcome": outcome},
        )

    # Before the change, so that none is made that could not be noted.
    audit("started")
    try:
        table = await bring_back(
            payload.table,
            as_name=payload.as_name,
            drop_id=payload.drop_id,
            by=person(access),
            ref=target.nessie_ref,
            seconds=CHANGE_SECONDS,
        )
    except Exception:
        audit("failed")
        raise
    audit("made")
    return RestoredTable(env=env, table=table)
