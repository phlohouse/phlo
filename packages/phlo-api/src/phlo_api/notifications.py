"""What someone should know about: loads that fail, and what happens to incidents.

A failed load is one item for each reason, however many tables and runs it stopped. Nothing
keeps these items: they come from the runs themselves, so one is over as soon as its tables
load. phlo only notes up to which failure each person has read. An item is unread again once
its reason stops something anew, but not each time that a schedule fails for it.

What happened to incidents comes from their own events, for those the caller may see.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Annotated, Any, Literal

from anyio.to_thread import run_sync
from fastapi import APIRouter, HTTPException, Query, Request
from phlo.logging import get_logger
from pydantic import AwareDatetime, Field

from phlo_api import incidents
from phlo_api.activity import (
    LOADS_HOURS,
    OVER,
    FailureReason,
    Scene,
    failure_reasons,
    read_scene,
)
from phlo_api.api.v1 import _target
from phlo_api.errors import BackendUnavailableError, BadGatewayError, NotFoundError
from phlo_api.security_manifest import OperationSpec, may_http_operation
from phlo_api.v1_contract import Environment, WireModel

logger = get_logger(__name__)
router = APIRouter(tags=["v1 notifications"])
NotificationView = Literal["for_you", "watching", "all"]

_QUERY = frozenset({"env", "view", "limit", "after", "unread_only", "team"})
_SCANNED = 200
# "load:", the reason, and the latest failure that the item told of, in microseconds.
_LOAD_ID = re.compile(r"load:([0-9a-f]{12}):(\d{1,16})")
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
# Longer than failures are listed for, so by then nothing asks for what was read.
_READ_KEPT = timedelta(days=30)


class FailedLoadNotification(WireModel):
    """Loads that fail for one reason."""

    type: Literal["failed_load"] = "failed_load"
    id: str
    reason: FailureReason
    # Since when it stops something without a break.
    occurred_at: AwareDatetime
    # Also true once it stops nothing any more.
    read: bool


class IncidentNotification(WireModel):
    """Something that happened to an incident."""

    type: Literal["incident"] = "incident"
    id: str
    incident_id: str
    title: str
    asset_id: str
    # The id of who did it, and what they are called where phlo knows.
    actor: str
    actor_name: str
    kind: str
    occurred_at: datetime
    read: bool


NotificationItem = Annotated[
    FailedLoadNotification | IncidentNotification, Field(discriminator="type")
]


class NotificationPage(WireModel):
    env: Environment
    view: NotificationView
    observed_at: AwareDatetime
    items: list[NotificationItem]
    # False when the runs could not be read, so failed loads may be missing here.
    loads_known: bool
    unread: int
    truncated: bool
    next_cursor: str | None


class NotificationReadInput(WireModel):
    event_ids: list[str] = Field(min_length=1, max_length=100)


class NotificationReadResult(WireModel):
    event_ids: list[str]


async def _may_read_incident(request: Request, incident_id: str) -> bool:
    spec = OperationSpec(
        operation_name="incident_detail",
        surface="http",
        action="run.read",
        resource_type="run",
        resource_keys=("env", "incident_id"),
        resource_sources=(("env", "query"), ("incident_id", "path")),
    )
    return await may_http_operation(request, spec, {"incident_id": incident_id})


def _visible(request: Request, incident_id: str) -> bool:
    try:
        return asyncio.run(_may_read_incident(request, incident_id))
    except HTTPException as exc:
        if exc.status_code == 404:
            return False
        raise


def _notification_candidates(
    env: Environment,
    subject: str,
    names: list[str],
    view: NotificationView,
    limit: int,
    after: tuple[datetime, str] | None = None,
    unread_only: bool = False,
):
    filters = {"for_you": "AND i.owner=ANY(%s)", "watching": "AND s.subject IS NOT NULL", "all": ""}
    params: tuple = (subject, subject, env)
    if view == "for_you":
        params += (names,)
    continuation = ""
    if after is not None:
        continuation = "AND (e.occurred_at,e.event_id) < (%s,%s)"
        params += after
    params += (limit + 1,)
    with incidents._transaction() as connection, connection.cursor() as cur:
        cur.execute(
            f"""SELECT e.event_id,e.incident_id,i.title,i.asset_id,e.actor,e.kind,e.occurred_at,
                       (r.event_id IS NOT NULL),coalesce(p.name,e.actor)
                FROM phlo.incident_event e
                JOIN phlo.incident i ON i.incident_id=e.incident_id AND i.env=e.env
                LEFT JOIN phlo.person p ON p.subject=e.actor
                LEFT JOIN phlo.incident_notification_read r ON r.env=e.env
                    AND r.event_id=e.event_id AND r.subject=%s
                LEFT JOIN phlo.incident_subscription s ON s.env=e.env
                    AND s.incident_id=e.incident_id AND s.subject=%s
                WHERE e.env=%s AND e.occurred_at >= now()-interval '30 days'
                    {filters[view]}
                    {"AND r.event_id IS NULL" if unread_only else ""}
                    {continuation}
                ORDER BY e.occurred_at DESC,e.event_id DESC LIMIT %s""",  # noqa: S608 # Reason: Static view fragments only; identity, scope and limit remain bound.
            params,
        )
        return cur.fetchall()


@dataclass(frozen=True, slots=True)
class FailedLoad:
    """A reason that loads failed for, as an item before anyone has read it."""

    reason: FailureReason
    began: datetime
    standing: bool

    @property
    def id(self) -> str:
        until = (self.reason.last_failed_at - _EPOCH) // timedelta(microseconds=1)
        return f"load:{self.reason.id}:{until}"


def _concerns(scene: Scene, reason: FailureReason, teams: set[str], *, chosen: bool) -> bool:
    """Whether a reason is for someone whose tables are those of ``teams``.

    What nobody owns concerns everyone, because otherwise nobody would hear of it. Someone who
    chose teams said what concerns them.
    """
    parts = scene.parts[reason.id]
    standing = {asset for (asset, _), stop in parts.items() if stop.state not in OVER}
    assets = standing or {asset for asset, _ in parts}
    if any(scene.team(asset) in teams for asset in assets):
        return True
    return not chosen and (
        not assets
        or any(asset not in scene.tables or not scene.tables[asset].owned for asset in assets)
    )


def _failed_loads(
    scene: Scene, view: NotificationView, names: Collection[str], teams: Collection[str]
) -> list[FailedLoad]:
    if view == "watching":
        return []
    known = {table.team for table in scene.tables.values()}
    # Teams that the project no longer has must not hide everything.
    chosen = known.intersection(teams)
    called = {name.casefold() for name in names}
    own = chosen | {team for team in known if team.casefold() in called}
    # Someone with no table of their own, such as whoever runs a small project, hears of all.
    everything = view == "all" or not own
    return [
        FailedLoad(
            reason=reason,
            began=scene.began.get(reason.id, reason.first_failed_at),
            standing=scene.stands(reason.id),
        )
        for reason, stopped in failure_reasons(scene)
        # Nothing is left to say about what is no longer in the project.
        if (stopped or reason.jobs)
        and (everything or _concerns(scene, reason, own, chosen=bool(chosen)))
    ]


def _own_groups(request: Request) -> tuple[str, ...]:
    principal = incidents.get_request_principal(request)
    return tuple(principal.groups) if principal is not None else ()


async def _read_failed_loads(
    request: Request, env: Environment, view: NotificationView, teams: Collection[str]
) -> list[FailedLoad] | None:
    """The loads that failed lately, or ``None`` when the runs cannot be read.

    Whoever may read notifications may read runs: both take the same right.
    """
    if view == "watching":
        return []
    try:
        target = _target(request, env, allowed_query=_QUERY)
        scene = await read_scene(request, env, target, LOADS_HOURS, _QUERY)
    except (BackendUnavailableError, BadGatewayError, NotFoundError):
        # What happened to incidents is kept elsewhere, and still counts.
        logger.warning("notifications_without_loads", env=env, exc_info=True)
        return None
    return _failed_loads(
        scene, view, [*incidents._own_names(request), *_own_groups(request)], teams
    )


def _read_until(env: Environment, subject: str, reasons: Sequence[str]) -> dict[str, datetime]:
    """Up to which failure someone has read about each of these reasons."""
    if not reasons:
        return {}
    with incidents._transaction() as connection, connection.cursor() as cur:
        cur.execute(
            "SELECT reason_id,read_until FROM phlo.failed_load_read"
            " WHERE env=%s AND subject=%s AND reason_id=ANY(%s)",
            (env, subject, list(reasons)),
        )
        return dict(cur.fetchall())


def _load_items(env: Environment, subject: str, loads: list[FailedLoad]) -> list[Any]:
    read = _read_until(env, subject, [load.reason.id for load in loads if load.standing])
    return [
        FailedLoadNotification(
            id=load.id,
            reason=load.reason,
            occurred_at=load.began,
            read=not load.standing
            or (load.reason.id in read and load.began <= read[load.reason.id]),
        )
        for load in loads
    ]


def _incident_item(row: tuple) -> IncidentNotification:
    return IncidentNotification(
        id=row[0],
        incident_id=row[1],
        title=row[2],
        asset_id=row[3],
        actor=row[4],
        actor_name=row[8],
        kind=row[5],
        occurred_at=row[6],
        read=row[7],
    )


def _page(
    request: Request,
    env: Environment,
    view: NotificationView,
    limit: int,
    after: str | None,
    unread_only: bool,
    loads: list[FailedLoad] | None,
) -> NotificationPage:
    """One page of both kinds, newest first."""
    subject = incidents._actor(request)
    scope = f"notifications:{sha256(subject.encode()).hexdigest()}:{view}:{unread_only}"
    position = incidents._decode_cursor(after, env, scope)
    rows = _notification_candidates(
        env, subject, incidents._own_names(request), view, _SCANNED, position, unread_only
    )
    found: list[FailedLoadNotification | IncidentNotification] = [
        *(_incident_item(row) for row in rows),
        *(
            item
            for item in _load_items(env, subject, loads or [])
            if (position is None or (item.occurred_at, item.id) < position)
            and not (unread_only and item.read)
        ),
    ]
    found.sort(key=lambda item: (item.occurred_at, item.id), reverse=True)
    allowed: dict[str, bool] = {}
    items = []
    scanned = 0
    for item in found[:_SCANNED]:
        scanned += 1
        if isinstance(item, IncidentNotification):
            if item.incident_id not in allowed:
                allowed[item.incident_id] = _visible(request, item.incident_id)
            if not allowed[item.incident_id]:
                continue
        items.append(item)
        if len(items) == limit:
            break
    more = len(found) > scanned
    last = found[scanned - 1] if more else None
    return NotificationPage(
        env=env,
        view=view,
        observed_at=datetime.now(UTC),
        items=items,
        loads_known=loads is not None,
        unread=sum(not item.read for item in items),
        truncated=more,
        next_cursor=(
            incidents._encode_cursor(env, scope, last.occurred_at, last.id) if last else None
        ),
    )


@router.get("/notifications", response_model=NotificationPage)
async def v1_notifications(
    request: Request,
    env: Environment = Query(),
    view: NotificationView = "for_you",
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
    after: str | None = None,
    unread_only: bool = False,
    team: Annotated[
        list[str] | None,
        Query(max_length=100, description="Your teams: only their failed loads are for you."),
    ] = None,
) -> NotificationPage:
    """List failed loads and what happened to incidents, and count what you have not read."""
    # Refuse someone who is not signed in before anything is read.
    incidents._actor(request)
    loads = await _read_failed_loads(request, env, view, team or [])
    return await run_sync(_page, request, env, view, limit, after, unread_only, loads)


def _require_read_intent(request: Request) -> None:
    """Reject browser form submissions and cross-site personal-state writes."""
    if request.headers.get("x-phlo-intent") != "notifications.mark-read":
        raise HTTPException(status_code=403, detail="Explicit notification read intent required.")
    if (
        request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        != "application/json"
    ):
        raise HTTPException(status_code=415, detail="Notification read state requires JSON.")
    origin = request.headers.get("origin")
    if request.headers.get("sec-fetch-site") == "cross-site" or (
        origin is not None and origin.rstrip("/") != str(request.base_url).rstrip("/")
    ):
        raise HTTPException(
            status_code=403, detail="Cross-origin read state updates are forbidden."
        )


def _note_loads_read(
    cur: Any, env: Environment, subject: str, loads: Sequence[re.Match[str]]
) -> None:
    """Keep up to which failure someone has read, and drop what is too old to matter."""
    cur.execute(
        "DELETE FROM phlo.failed_load_read WHERE env=%s AND subject=%s AND read_until<%s",
        (env, subject, datetime.now(UTC) - _READ_KEPT),
    )
    cur.executemany(
        "INSERT INTO phlo.failed_load_read(env,subject,reason_id,read_until)"
        " VALUES (%s,%s,%s,%s) ON CONFLICT (env,subject,reason_id)"
        " DO UPDATE SET read_until=greatest(phlo.failed_load_read.read_until,EXCLUDED.read_until)",
        [(env, subject, load[1], _EPOCH + timedelta(microseconds=int(load[2]))) for load in loads],
    )


@router.put("/notifications/read-state", response_model=NotificationReadResult)
def v1_notifications_read(
    request: Request, body: NotificationReadInput, env: Environment = Query()
) -> NotificationReadResult:
    """Mark notifications as read, of both kinds."""
    _require_read_intent(request)
    subject = incidents._actor(request)
    ids = list(dict.fromkeys(body.event_ids))
    if any(not value.strip() or len(value) > 128 for value in ids):
        raise HTTPException(
            status_code=422, detail="Event identities must contain 1 to 128 characters."
        )
    loads = [match for value in ids if (match := _LOAD_ID.fullmatch(value))]
    events = [value for value in ids if not _LOAD_ID.fullmatch(value)]
    with incidents._transaction() as connection, connection.cursor() as cur:
        if loads:
            _note_loads_read(cur, env, subject, loads)
        if not events:
            return NotificationReadResult(event_ids=ids)
        cur.execute(
            "SELECT e.event_id,e.incident_id FROM phlo.incident_event e JOIN phlo.incident i ON i.incident_id=e.incident_id AND i.env=e.env WHERE e.env=%s AND e.event_id=ANY(%s)",
            (env, events),
        )
        rows = cur.fetchall()
        if len(rows) != len(events) or any(not _visible(request, row[1]) for row in rows):
            raise HTTPException(status_code=404, detail="Notification not found.")
        cur.executemany(
            "INSERT INTO phlo.incident_notification_read(env,subject,event_id) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
            [(env, subject, identity) for identity in events],
        )
    return NotificationReadResult(event_ids=ids)


@router.get(
    "/incidents/{incident_id}/subscriptions", response_model=incidents.IncidentSubscriptionView
)
def v1_incident_subscription(
    request: Request, incident_id: str, env: Environment = Query()
) -> incidents.IncidentSubscriptionView:
    """Say whether you follow an incident."""
    subject = incidents._actor(request)
    with incidents._transaction() as connection, connection.cursor() as cur:
        cur.execute(
            "SELECT EXISTS(SELECT 1 FROM phlo.incident_subscription WHERE env=%s AND incident_id=%s AND subject=%s) FROM phlo.incident WHERE env=%s AND incident_id=%s",
            (env, incident_id, subject, env, incident_id),
        )
        row = cur.fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Incident not found.")
    return incidents.IncidentSubscriptionView(incident_id=incident_id, subscribed=row[0])
