"""What someone should know about: failed loads, alerts, and what happens to incidents.

A failed load is one item for each reason, however many tables and runs it stopped. Nothing
keeps these items: they come from the runs themselves, so one is over as soon as its tables
load. phlo only notes up to which failure each person has read. An item is unread again once
its reason stops something anew, but not each time that a schedule fails for it.

Where ``alerts:`` in phlo.yaml names Observatory, every other alert is here too: a check that
did not pass, a load of an unusual size, a file that did not come, a backup that failed, a
service that is down. The same thing said again is one item, and it is over once phlo said so.
A failed run is not told of twice: the failed loads have it already.

What happened to incidents comes from their own events, for those the caller may see.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Annotated, Any, Literal

from anyio.to_thread import run_sync
from fastapi import APIRouter, HTTPException, Query, Request
from phlo.alerts import inbox
from phlo.capabilities.alerts import RECOVERIES, AlertEvent
from phlo.logging import get_logger
from pydantic import AwareDatetime, Field

from phlo_api import incidents
from phlo_api.activity import (
    LOADS_HOURS,
    OVER,
    FailureReason,
    Scene,
    Table,
    failure_reasons,
    read_scene,
    turned_off_when_last_read,
)
from phlo_api.api.operation_controls import project_root
from phlo_api.api.v1 import _target, _targets
from phlo_api.errors import BackendUnavailableError, BadGatewayError, NotFoundError
from phlo_api.security_manifest import OperationSpec, may_http_operation
from phlo_api.v1_contract import Environment, WireModel

logger = get_logger(__name__)
router = APIRouter(tags=["v1 notifications"])
NotificationView = Literal["for_you", "watching", "all"]

_QUERY = frozenset({"env", "view", "limit", "after", "unread_only", "domain"})
_SCANNED = 200
# "load:" or "alert:", what it is about, and the latest time it happened, in microseconds.
_NEWS_ID = re.compile(r"(?:load|alert):([0-9a-f]{12}):(\d{1,16})")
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


class AlertNotification(WireModel):
    """Something that phlo raised an alert for."""

    type: Literal["alert"] = "alert"
    id: str
    # Such as check_failed, load_unusual, backup_failed or service_unhealthy.
    kind: str
    title: str
    message: str
    severity: str
    # The table it is about, where it is about one that the environment holds.
    asset_id: str | None
    # What that table is about, such as Shop.
    domain: str | None
    run_id: str | None
    # The last time, and how often it happened in the last week.
    occurred_at: AwareDatetime
    times: int = Field(ge=1)
    # Since when it is well again, for what phlo looks at all the time.
    over_at: AwareDatetime | None
    read: bool


class IncidentNotification(WireModel):
    """Something that happened to an incident."""

    type: Literal["incident"] = "incident"
    id: str
    incident_id: str
    title: str
    asset_id: str
    domain: str | None
    # The id of who did it, and what they are called where phlo knows.
    actor: str
    actor_name: str
    kind: str
    occurred_at: datetime
    read: bool


NotificationItem = Annotated[
    FailedLoadNotification | AlertNotification | IncidentNotification,
    Field(discriminator="type"),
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
    def about(self) -> str:
        return self.reason.id

    def item(self, read_until: datetime | None) -> FailedLoadNotification:
        return FailedLoadNotification(
            id=f"load:{self.about}:{_micros(self.reason.last_failed_at)}",
            reason=self.reason,
            occurred_at=self.began,
            read=not self.standing or _has_read(read_until, self.began),
        )


def _without_run(event: AlertEvent) -> str:
    """The message, less the line on how to find the run: the item has a link to it."""
    if event.run_id is None:
        return event.message
    lines = event.message.splitlines()
    return "\n".join(line for line in lines if not line.startswith("Run id: "))


@dataclass(frozen=True, slots=True)
class Alert:
    """What phlo raised alerts for, as an item before anyone has read it."""

    about: str
    event: AlertEvent
    asset: str | None
    domain: str | None
    times: int
    over_at: datetime | None

    @property
    def standing(self) -> bool:
        return self.over_at is None

    def item(self, read_until: datetime | None) -> AlertNotification:
        event = self.event
        return AlertNotification(
            id=f"alert:{self.about}:{_micros(event.occurred_at)}",
            kind=event.kind,
            title=event.title,
            message=_without_run(event),
            severity=event.severity,
            asset_id=self.asset,
            domain=self.domain,
            run_id=event.run_id,
            occurred_at=event.occurred_at,
            times=self.times,
            over_at=self.over_at,
            read=not self.standing or _has_read(read_until, event.occurred_at),
        )


News = FailedLoad | Alert


def _micros(moment: datetime) -> int:
    return (moment - _EPOCH) // timedelta(microseconds=1)


def _has_read(read_until: datetime | None, moment: datetime) -> bool:
    return read_until is not None and moment <= read_until


@dataclass(frozen=True, slots=True)
class _Mine:
    """Whose tables concern someone."""

    # By their names, in small letters.
    owners: set[str]
    # The domains that they chose, which say what concerns them.
    domains: set[str]
    everything: bool

    def has(self, table: Table) -> bool:
        owner = (table.owner or "").casefold()
        return table.domain in self.domains or owner in self.owners

    def concerns(self, table: Table) -> bool:
        """Whether they should hear of what happens to a table.

        What nobody owns concerns everyone, because otherwise nobody would hear of it.
        Someone who chose domains said what concerns them.
        """
        return self.everything or self.has(table) or not (table.owned or self.domains)


def _mine(
    scene: Scene, view: NotificationView, names: Collection[str], domains: Collection[str]
) -> _Mine:
    tables = scene.tables.values()
    # Domains that the project no longer has must not hide everything.
    chosen = {table.domain for table in tables}.intersection(domains)
    mine = _Mine({name.casefold() for name in names if name}, chosen, everything=False)
    # Someone with no table of their own, such as whoever runs a small project, hears of all.
    return replace(mine, everything=view == "all" or not any(map(mine.has, tables)))


def _concerns(scene: Scene, reason: FailureReason, mine: _Mine) -> bool:
    """Whether someone should hear of a reason, by the tables that it stops."""
    parts = scene.parts[reason.id]
    standing = {asset for (asset, _), stop in parts.items() if stop.state not in OVER}
    assets = standing or {asset for asset, _ in parts}
    known = [scene.tables[asset] for asset in assets if asset in scene.tables]
    if any(map(mine.concerns, known)):
        return True
    return mine.everything or (len(known) < len(assets) or not assets) and not mine.domains


def _failed_loads(scene: Scene, mine: _Mine) -> list[FailedLoad]:
    return [
        FailedLoad(
            reason=reason,
            began=scene.began.get(reason.id, reason.first_failed_at),
            standing=scene.stands(reason.id),
        )
        for reason, stopped in failure_reasons(scene)
        # Nothing is left to say about what is no longer in the project.
        if (stopped or reason.jobs) and _concerns(scene, reason, mine)
    ]


def _told_as_load(scene: Scene, event: AlertEvent, asset: str | None) -> bool:
    """Whether the failed loads say this already, or it is of another environment."""
    if event.run_id is None:
        return False
    seen = next((seen for seen in scene.runs if seen.run.run_id == event.run_id), None)
    if seen is None:
        return scene.complete and len(_targets()) > 1
    if event.kind == "run_failed":
        return bool(seen.why)
    # A check can fail in a run that failed for something else, or did not fail at all.
    reason = seen.reasons.get(asset) if asset is not None else None
    return event.kind == "check_failed" and reason is not None and reason.kind == "check"


def _table_of(scene: Scene | None, event: AlertEvent) -> str | None:
    asset = (event.subject or "").replace(".", "/")
    return asset if scene is not None and asset in scene.tables else None


def _domain_of(scene: Scene | None, asset: str | None) -> str | None:
    table = scene.tables.get(asset) if scene is not None and asset is not None else None
    return table.domain if table is not None else None


def _alerts(scene: Scene | None, mine: _Mine | None, events: Sequence[AlertEvent]) -> list[Alert]:
    """One item for everything that happened, however often, from the oldest event on."""
    found: dict[str, Alert] = {}
    for event in events:
        same = str(event.details.get("incident_key") or f"{event.kind}:{event.title}")
        about = sha256(f"alert:{same}".encode()).hexdigest()[:12]
        before = found.get(about)
        if event.kind in RECOVERIES:
            if before is not None:
                found[about] = replace(before, over_at=event.occurred_at)
            continue
        asset = _table_of(scene, event)
        if scene is not None and mine is not None:
            if _told_as_load(scene, event, asset):
                continue
            # Nothing is wrong with what someone turned off.
            if asset is not None and scene.tables[asset].turned_off:
                continue
            if asset is not None and not mine.concerns(scene.tables[asset]):
                continue
        found[about] = Alert(
            about,
            event,
            asset,
            _domain_of(scene, asset),
            times=before.times + 1 if before else 1,
            over_at=None,
        )
    return list(found.values())


def _own_groups(request: Request) -> tuple[str, ...]:
    principal = incidents.get_request_principal(request)
    return tuple(principal.groups) if principal is not None else ()


async def _read_news(
    request: Request, env: Environment, view: NotificationView, domains: Collection[str]
) -> tuple[list[News], bool, dict[str, str]]:
    """Failed loads and alerts of late, whether the runs could be read, and tables' domains.

    Whoever may read notifications may read runs: both take the same right.
    """
    if view == "watching":
        return [], True, {}
    events = await run_sync(inbox.kept, project_root())
    try:
        target = _target(request, env, allowed_query=_QUERY)
        scene = await read_scene(request, env, target, LOADS_HOURS, _QUERY)
    except (BackendUnavailableError, BadGatewayError, NotFoundError):
        # What happened to incidents is kept elsewhere, and still counts.
        logger.warning("notifications_without_loads", env=env, exc_info=True)
        off = await run_sync(turned_off_when_last_read, project_root())
        standing = [event for event in events if (event.subject or "").replace(".", "/") not in off]
        return [*_alerts(None, None, standing)], False, {}
    names = [*incidents._own_names(request), *_own_groups(request)]
    mine = _mine(scene, view, names, domains)
    news = [*_failed_loads(scene, mine), *_alerts(scene, mine, events)]
    return news, True, {asset: table.domain for asset, table in scene.tables.items()}


def _read_until(env: Environment, subject: str, reasons: Sequence[str]) -> dict[str, datetime]:
    """Up to when someone has read about each of these."""
    if not reasons:
        return {}
    with incidents._transaction() as connection, connection.cursor() as cur:
        cur.execute(
            "SELECT reason_id,read_until FROM phlo.failed_load_read"
            " WHERE env=%s AND subject=%s AND reason_id=ANY(%s)",
            (env, subject, list(reasons)),
        )
        return dict(cur.fetchall())


def _news_items(
    env: Environment, subject: str, news: Sequence[News]
) -> list[FailedLoadNotification | AlertNotification]:
    read = _read_until(env, subject, [one.about for one in news if one.standing])
    return [one.item(read.get(one.about)) for one in news]


def _incident_item(row: tuple, domains: Mapping[str, str]) -> IncidentNotification:
    return IncidentNotification(
        id=row[0],
        incident_id=row[1],
        title=row[2],
        asset_id=row[3],
        domain=domains.get(row[3]),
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
    news: Sequence[News],
    loads_known: bool = True,
    domains: Mapping[str, str] | None = None,
) -> NotificationPage:
    """One page of every kind, newest first."""
    subject = incidents._actor(request)
    scope = f"notifications:{sha256(subject.encode()).hexdigest()}:{view}:{unread_only}"
    position = incidents._decode_cursor(after, env, scope)
    rows = _notification_candidates(
        env, subject, incidents._own_names(request), view, _SCANNED, position, unread_only
    )
    found: list[FailedLoadNotification | AlertNotification | IncidentNotification] = [
        *(_incident_item(row, domains or {}) for row in rows),
        *(
            item
            for item in _news_items(env, subject, news)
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
        loads_known=loads_known,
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
    domain: Annotated[
        list[str] | None,
        Query(max_length=100, description="Your domains: only their failed loads are for you."),
    ] = None,
) -> NotificationPage:
    """List failed loads, alerts and what happened to incidents, and count what you have not read."""
    # Refuse someone who is not signed in before anything is read.
    incidents._actor(request)
    news, loads_known, domains = await _read_news(request, env, view, domain or [])
    return await run_sync(
        _page, request, env, view, limit, after, unread_only, news, loads_known, domains
    )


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


def _note_news_read(
    cur: Any, env: Environment, subject: str, news: Sequence[re.Match[str]]
) -> None:
    """Keep up to when someone has read, and drop what is too old to matter."""
    cur.execute(
        "DELETE FROM phlo.failed_load_read WHERE env=%s AND subject=%s AND read_until<%s",
        (env, subject, datetime.now(UTC) - _READ_KEPT),
    )
    cur.executemany(
        "INSERT INTO phlo.failed_load_read(env,subject,reason_id,read_until)"
        " VALUES (%s,%s,%s,%s) ON CONFLICT (env,subject,reason_id)"
        " DO UPDATE SET read_until=greatest(phlo.failed_load_read.read_until,EXCLUDED.read_until)",
        [(env, subject, one[1], _EPOCH + timedelta(microseconds=int(one[2]))) for one in news],
    )


@router.put("/notifications/read-state", response_model=NotificationReadResult)
def v1_notifications_read(
    request: Request, body: NotificationReadInput, env: Environment = Query()
) -> NotificationReadResult:
    """Mark notifications as read, of every kind."""
    _require_read_intent(request)
    subject = incidents._actor(request)
    ids = list(dict.fromkeys(body.event_ids))
    if any(not value.strip() or len(value) > 128 for value in ids):
        raise HTTPException(
            status_code=422, detail="Event identities must contain 1 to 128 characters."
        )
    news = [match for value in ids if (match := _NEWS_ID.fullmatch(value))]
    events = [value for value in ids if not _NEWS_ID.fullmatch(value)]
    with incidents._transaction() as connection, connection.cursor() as cur:
        if news:
            _note_news_read(cur, env, subject, news)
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
