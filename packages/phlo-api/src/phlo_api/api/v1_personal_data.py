"""Columns that look like personal data, for people who may see who has access.

Hiding one, or saying that it is no personal data, goes through ``/admin/access``
like every other change of what is hidden.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request
from phlo.application.access_policies import hides_columns
from phlo.security.policies_now import settings_now
from pydantic import AwareDatetime, Field

from phlo_api import personal_data
from phlo_api.api.operation_controls import audit_operation, project_root
from phlo_api.api.v1 import _target
from phlo_api.api.v1_query import _actor
from phlo_api.sql_access import access_of
from phlo_api.v1_contract import Environment, WireModel

router = APIRouter(tags=["v1 personal data"])

TableName = Annotated[str, Field(min_length=3, max_length=512, pattern=r"^[^.\s]+\.[^.\s]+$")]


class PersonalColumn(WireModel):
    """A column that looks like personal data and is hidden from nobody."""

    table: str
    column: str
    type: str
    kind: str
    # The kind in words, as in "email addresses".
    called: str
    confidence: Literal["likely", "maybe"]
    # How phlo can tell. It has no value of the column in it.
    why: str
    # Whether phlo looked at values, and not only at the name.
    looked: bool
    # Whether a rule can name the column.
    nameable: bool


class DecidedColumn(WireModel):
    table: str
    column: str


class KnownColumn(DecidedColumn):
    """A column that is known to be personal or that a rule hides from someone."""

    # Whether it has the label ``personal``.
    personal: bool
    # The column that it has the label from, as schema.table.column. Null when someone gave it.
    made_from: str | None
    hidden: bool


class NotFollowed(WireModel):
    """A table that is made from personal data in a way that phlo cannot follow."""

    table: str
    why: str
    # The personal columns that it reads, as schema.table.column.
    reads: list[str]


class PersonalDataLook(WireModel):
    """The look at values of every table."""

    state: Literal["never", "running", "done", "failed"]
    done: int = Field(default=0, ge=0)
    total: int = Field(default=0, ge=0)
    # When the last one that finished did so.
    finished_at: AwareDatetime | None = None
    message: str | None = None


class PersonalData(WireModel):
    env: Environment
    columns: list[PersonalColumn]
    # What someone said is no personal data.
    not_personal: list[DecidedColumn]
    known: list[KnownColumn]
    # From whom a rule hides every personal column, in words. Null while no rule does.
    hidden_from: str | None
    not_followed: list[NotFollowed]
    # How many tables there are, and of how many phlo has read values.
    tables: int = Field(ge=0)
    tables_read: int = Field(ge=0)
    # Tables whose values could not be read.
    unread: list[str]
    look: PersonalDataLook
    # Whether the query engine can hide columns. Without that these are only for reading.
    can_hide: bool


class LookForPersonalData(WireModel):
    table: TableName | None = Field(
        default=None, description="Look at one table and wait for it. Without it, begin with all."
    )


@router.get("/admin/personal-data", response_model=PersonalData)
async def v1_personal_data(
    request: Request,
    env: Environment = Query(),
    table: Annotated[TableName | None, Query()] = None,
) -> PersonalData:
    """List columns that look like personal data and that nobody has decided about."""
    _target(request, env, allowed_query=frozenset({"env", "table"}))
    return await _view(request, env, table)


@router.post("/admin/personal-data/looks", response_model=PersonalData)
async def v1_personal_data_look(
    request: Request, payload: LookForPersonalData, env: Environment = Query()
) -> PersonalData:
    """Look for personal data in some values of one table, or begin to do so for all of them."""
    _target(request, env)
    access = access_of(request, env)
    await asyncio.to_thread(
        audit_operation,
        operation="v1_personal_data_look",
        target=f"{env}:{payload.table or '*'}",
        dry_run=False,
        auth={"subject": _actor(request), "scopes": []},
        payload={"env": env, "table": payload.table},
        result={"asked": True},
        # A table's own page asks for the one, without anyone pressing anything.
        seal=payload.table is None,
    )
    if payload.table is not None:
        await personal_data.look_at_one(access, payload.table)
    else:
        await personal_data.look_at_all(access)
    return await _view(request, env, payload.table)


async def _view(request: Request, env: Environment, table: str | None) -> PersonalData:
    known = await personal_data.found(access_of(request, env), table)
    going = known.going
    look = PersonalDataLook(state="never" if known.looked_at is None else "done")
    if going is not None and going.running:
        look = PersonalDataLook(state="running", done=going.done, total=going.total)
    elif going is not None and going.failed:
        look = PersonalDataLook(state="failed", message=going.failed)
    if known.looked_at is not None:
        look.finished_at = datetime.fromisoformat(known.looked_at)
    return PersonalData(
        env=env,
        columns=[
            PersonalColumn(
                table=one.table,
                column=one.column,
                type=one.type,
                kind=one.kind,
                called=one.called,
                confidence=one.confidence,
                why=one.why,
                looked=one.looked,
                nameable=one.nameable,
            )
            for one in known.suggestions
        ],
        not_personal=[DecidedColumn(table=name, column=column) for name, column in known.cleared],
        known=[
            KnownColumn(
                table=one.table,
                column=one.column,
                personal=one.personal,
                made_from=(
                    f"{one.made_from.table}.{one.made_from.column}" if one.made_from else None
                ),
                hidden=one.hidden,
            )
            for one in known.known
        ],
        hidden_from=known.hidden_from,
        not_followed=[
            NotFollowed(table=one.table, why=one.why, reads=list(one.reads))
            for one in known.not_followed
        ],
        tables=known.tables,
        tables_read=known.read,
        unread=known.unread,
        look=look,
        can_hide=await asyncio.to_thread(hides_columns, settings_now(project_root())),
    )
