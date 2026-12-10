"""Fivetran REST API client with fail-closed sync handling.

Fivetran owns connectors, their credentials and where they land data; phlo
starts syncs, watches them finish and records what landed. The client never
changes a connection's configuration (schedule, schema, pause state).

A sync has no job id in Fivetran's API. A sync is known to have finished when
the connection's last completed time (the later of ``succeeded_at`` and
``failed_at``) moves past the value read before the sync started, and it
succeeded when ``succeeded_at`` is the later of the two. Any sync state phlo
does not know raises :class:`AmbiguousSyncStateError` instead of guessing.
"""

from __future__ import annotations

import base64
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import requests

from phlo.logging import get_logger

from phlo_fivetran.settings import FivetranSettings, get_settings

logger = get_logger(__name__)

ACCEPT = "application/json;version=2"
DASHBOARD_URL = "https://fivetran.com/dashboard/connections/{connection_id}"
MAX_RETRY_AFTER_SECONDS = 300
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)

# ``status.sync_state`` values from Fivetran's connection API reference.
WAITING_SYNC_STATES = frozenset({"scheduled", "syncing", "rescheduled"})
PAUSED_SYNC_STATE = "paused"
KNOWN_SYNC_STATES = WAITING_SYNC_STATES | {PAUSED_SYNC_STATE}


class FivetranError(RuntimeError):
    """A Fivetran API call or sync did not succeed."""


class FivetranAuthError(FivetranError):
    """Fivetran refused the API key and secret."""


class AmbiguousSyncStateError(FivetranError):
    """Fivetran reported a sync state phlo does not know."""


class SyncFailedError(FivetranError):
    """The sync finished and Fivetran recorded it as failed."""


def parse_time(value: Any) -> datetime | None:
    """Parse a Fivetran UTC timestamp, or None when it is absent."""
    if not value:
        return None
    text = str(value).strip()
    if text.endswith("Z"):
        text = f"{text[:-1]}+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise AmbiguousSyncStateError(f"Fivetran returned an unreadable time {value!r}") from exc
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


@dataclass(frozen=True)
class Connection:
    """The parts of a Fivetran connection that decide whether and how it syncs."""

    id: str
    service: str
    schema: str
    group_id: str
    paused: bool
    setup_state: str
    sync_state: str
    succeeded_at: datetime | None
    failed_at: datetime | None
    schedule_type: str | None
    rescheduled_for: str | None
    tasks: tuple[dict[str, Any], ...] = ()
    warnings: tuple[dict[str, Any], ...] = ()
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_api(cls, data: Mapping[str, Any]) -> Connection:
        """Build a connection from the ``data`` of a connection details response."""
        status = data.get("status") or {}
        if not isinstance(status, Mapping) or "sync_state" not in status:
            raise AmbiguousSyncStateError("Fivetran returned a connection without a sync state")
        raw_schedule = data.get("schedule")
        schedule: Mapping[str, Any] = raw_schedule if isinstance(raw_schedule, Mapping) else {}
        return cls(
            id=str(data.get("id") or ""),
            service=str(data.get("service") or ""),
            schema=str(data.get("schema") or ""),
            group_id=str(data.get("group_id") or ""),
            paused=bool(data.get("paused")),
            setup_state=str(status.get("setup_state") or ""),
            sync_state=str(status.get("sync_state") or "").strip().lower(),
            succeeded_at=parse_time(data.get("succeeded_at")),
            failed_at=parse_time(data.get("failed_at")),
            schedule_type=data.get("schedule_type") or schedule.get("schedule_type"),
            rescheduled_for=status.get("rescheduled_for"),
            tasks=tuple(item for item in status.get("tasks") or () if isinstance(item, dict)),
            warnings=tuple(item for item in status.get("warnings") or () if isinstance(item, dict)),
            raw=dict(data),
        )

    @property
    def dashboard_url(self) -> str:
        """Return the connection's page in the Fivetran dashboard."""
        return DASHBOARD_URL.format(connection_id=self.id)

    @property
    def last_completed_at(self) -> datetime:
        """Return when the last sync finished, successfully or not."""
        return max(self.succeeded_at or _EPOCH, self.failed_at or _EPOCH)

    @property
    def last_sync_succeeded(self) -> bool:
        """Return whether the last finished sync succeeded."""
        if self.succeeded_at is None:
            return False
        return self.failed_at is None or self.succeeded_at > self.failed_at

    @property
    def has_completed_sync(self) -> bool:
        """Return whether any sync has ever finished."""
        return self.succeeded_at is not None or self.failed_at is not None

    def check_sync_state(self) -> None:
        """Raise AmbiguousSyncStateError for a sync state phlo does not know."""
        if self.sync_state not in KNOWN_SYNC_STATES:
            raise AmbiguousSyncStateError(
                f"Fivetran connection {self.id} reports sync state {self.sync_state!r}, "
                "which phlo does not know; refusing to guess the sync's outcome"
            )

    def check_syncable(self) -> None:
        """Raise FivetranError when Fivetran would not run a sync of this connection."""
        if self.paused or self.sync_state == PAUSED_SYNC_STATE:
            raise FivetranError(
                f"Fivetran connection {self.id} is paused, so it cannot sync. "
                f"Resume it in Fivetran: {self.dashboard_url}"
            )
        if self.setup_state != "connected":
            raise FivetranError(
                f"Fivetran connection {self.id} is not set up (setup state "
                f"{self.setup_state or 'unknown'!r}). Finish its setup in Fivetran: "
                f"{self.dashboard_url}"
            )
        self.check_sync_state()

    def problems(self) -> list[str]:
        """Return Fivetran's task and warning messages for this connection."""
        return [
            str(item.get("message") or item.get("code"))
            for item in (*self.tasks, *self.warnings)
            if item.get("message") or item.get("code")
        ]


def enabled_tables(schema_config: Mapping[str, Any]) -> list[str]:
    """Return ``schema.table`` destination names of every enabled table, sorted.

    ``schema_config`` is the ``data`` of a connection schema config response.
    Destination names come from ``name_in_destination``; the map keys are the
    source's names and can differ.
    """
    tables: set[str] = set()
    schemas = schema_config.get("schemas") or {}
    if not isinstance(schemas, Mapping):
        return []
    for schema_key, schema in schemas.items():
        if not isinstance(schema, Mapping) or not schema.get("enabled", False):
            continue
        schema_name = str(schema.get("name_in_destination") or schema_key)
        for table_key, table in (schema.get("tables") or {}).items():
            if isinstance(table, Mapping) and table.get("enabled", False):
                tables.add(f"{schema_name}.{table.get('name_in_destination') or table_key}")
    return sorted(tables)


@dataclass(frozen=True)
class SyncEvidence:
    """What phlo records about one finished sync."""

    connection: Connection
    triggered: bool
    joined_running_sync: bool
    previous_completed_at: datetime | None
    requested_at: datetime | None
    elapsed_seconds: float | None

    def metadata(self) -> dict[str, Any]:
        """Return the evidence as materialization metadata."""
        connection = self.connection
        return {
            "fivetran_connection_id": connection.id,
            "fivetran_service": connection.service,
            "fivetran_group_id": connection.group_id,
            "fivetran_schedule_type": connection.schedule_type,
            "fivetran_succeeded_at": _iso(connection.succeeded_at),
            "fivetran_failed_at": _iso(connection.failed_at),
            "fivetran_previous_completed_at": _iso(self.previous_completed_at),
            "fivetran_sync_requested_at": _iso(self.requested_at),
            "fivetran_triggered_by_phlo": self.triggered,
            "fivetran_joined_running_sync": self.joined_running_sync,
            "fivetran_elapsed_seconds": self.elapsed_seconds,
            "fivetran_dashboard_url": connection.dashboard_url,
        }


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


class FivetranClient:
    """HTTP client for the Fivetran REST API (v1, response version 2)."""

    def __init__(
        self,
        api_key: str,
        api_secret: str,
        *,
        settings: FivetranSettings | None = None,
        session: requests.Session | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not api_key or not api_secret:
            raise FivetranAuthError("A Fivetran API key and secret are required")
        token = base64.b64encode(f"{api_key}:{api_secret}".encode()).decode()
        self._authorization = f"Basic {token}"
        self._settings = settings
        self._session = session or requests.Session()
        self._sleep = sleep
        self._clock = clock

    @property
    def settings(self) -> FivetranSettings:
        """Return the settings in use, loading the project's on first use."""
        if self._settings is None:
            self._settings = get_settings()
        return self._settings

    def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: Mapping[str, Any] | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        settings = self.settings
        url = f"{settings.api_base()}{path}"
        headers = {"Accept": ACCEPT, "Authorization": self._authorization}
        attempt = 0
        while True:
            try:
                response = self._session.request(
                    method,
                    url,
                    headers=headers,
                    json=dict(json_body) if json_body is not None else None,
                    params=dict(params) if params else None,
                    timeout=settings.fivetran_request_timeout_seconds,
                )
            except (requests.ConnectionError, requests.Timeout) as exc:
                if attempt >= settings.fivetran_request_max_retries:
                    raise FivetranError(f"Fivetran API {method} {path} failed: {exc}") from exc
                attempt += 1
                self._sleep(_backoff(attempt))
                continue
            status = response.status_code
            if status in {401, 403}:
                raise FivetranAuthError(
                    f"Fivetran refused the API key and secret ({status} on {method} {path}). "
                    "Check FIVETRAN_API_KEY and FIVETRAN_API_SECRET, or the secrets this "
                    "source names, with `phlo secrets set`."
                )
            if status == 429 or status >= 500:
                if attempt >= settings.fivetran_request_max_retries:
                    raise FivetranError(
                        f"Fivetran API {method} {path} returned {status} after "
                        f"{attempt + 1} attempts: {_message(response)}"
                    )
                attempt += 1
                delay = _retry_after(response) if status == 429 else None
                self._sleep(delay if delay is not None else _backoff(attempt))
                continue
            if status >= 400:
                raise FivetranError(
                    f"Fivetran API {method} {path} returned {status}: {_message(response)}"
                )
            try:
                payload = response.json()
            except ValueError as exc:
                raise FivetranError(f"Fivetran API {method} {path} returned no JSON") from exc
            if not isinstance(payload, dict):
                raise FivetranError(f"Fivetran API {method} {path} returned {payload!r}")
            return payload

    def _data(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        payload = self._request(method, path, **kwargs)
        data = payload.get("data")
        return data if isinstance(data, dict) else {}

    def _paged(self, path: str, params: Mapping[str, Any] | None = None) -> Iterator[dict]:
        cursor: str | None = None
        while True:
            query = {"limit": 1000, **(params or {})}
            if cursor:
                query["cursor"] = cursor
            data = self._data("GET", path, params=query)
            yield from (item for item in data.get("items") or () if isinstance(item, dict))
            cursor = data.get("next_cursor") or data.get("nextCursor")
            if not cursor:
                return

    def list_groups(self) -> list[dict[str, Any]]:
        """Return every group (destination) the API key can see."""
        return list(self._paged("/groups"))

    def list_connections(self, group_id: str | None = None) -> list[dict[str, Any]]:
        """Return every connection, or the connections of one group."""
        return list(self._paged("/connections", {"group_id": group_id} if group_id else None))

    def get_connection(self, connection_id: str) -> Connection:
        """Return one connection's current state."""
        return Connection.from_api(self._data("GET", f"/connections/{connection_id}"))

    def get_schema_config(self, connection_id: str) -> dict[str, Any]:
        """Return one connection's schema config (schemas, tables, columns)."""
        return self._data("GET", f"/connections/{connection_id}/schemas")

    def get_destination(self, group_id: str) -> dict[str, Any]:
        """Return the destination of one group (a group has exactly one)."""
        return self._data("GET", f"/destinations/{group_id}")

    def start_sync(self, connection_id: str, *, force: bool = False) -> None:
        """Ask Fivetran to sync now; ``force`` restarts a sync already running."""
        self._request("POST", f"/connections/{connection_id}/sync", json_body={"force": force})

    def enabled_tables(self, connection_id: str) -> list[str]:
        """Return the destination tables the connection lands, as ``schema.table``."""
        return enabled_tables(self.get_schema_config(connection_id))

    def wait_for_sync(
        self,
        connection_id: str,
        *,
        after: datetime,
        timeout_seconds: float,
        poll_interval_seconds: float | None = None,
        on_poll: Callable[[Connection], None] | None = None,
    ) -> Connection:
        """Poll until a sync finishes after ``after`` and return the connection then.

        Raises: TimeoutError when none finishes in time; SyncFailedError when it
        failed; AmbiguousSyncStateError for an unknown state; FivetranError
        when the connection is paused while waiting.
        """
        interval = poll_interval_seconds or self.settings.fivetran_poll_interval_seconds
        deadline = self._clock() + timeout_seconds
        reported_reschedule: str | None = None
        while True:
            connection = self.get_connection(connection_id)
            connection.check_sync_state()
            if on_poll is not None:
                on_poll(connection)
            if connection.last_completed_at > after:
                if not connection.last_sync_succeeded:
                    problems = "; ".join(connection.problems()) or "no reason given"
                    raise SyncFailedError(
                        f"Fivetran sync of connection {connection_id} failed at "
                        f"{_iso(connection.failed_at)} ({problems}). "
                        f"See {connection.dashboard_url}"
                    )
                return connection
            if connection.paused or connection.sync_state == PAUSED_SYNC_STATE:
                raise FivetranError(
                    f"Fivetran connection {connection_id} was paused before its sync finished. "
                    f"See {connection.dashboard_url}"
                )
            if (
                connection.sync_state == "rescheduled"
                and connection.rescheduled_for != reported_reschedule
            ):
                reported_reschedule = connection.rescheduled_for
                logger.warning(
                    "fivetran_sync_rescheduled",
                    connection_id=connection_id,
                    rescheduled_for=connection.rescheduled_for,
                )
            if self._clock() >= deadline:
                raise TimeoutError(
                    f"Fivetran sync of connection {connection_id} did not finish within "
                    f"{int(timeout_seconds)}s (sync state {connection.sync_state!r}"
                    + (
                        f", rescheduled for {connection.rescheduled_for}"
                        if connection.sync_state == "rescheduled"
                        else ""
                    )
                    + f"). See {connection.dashboard_url}"
                )
            self._sleep(interval)

    def sync(
        self,
        connection_id: str,
        *,
        timeout_seconds: float,
        force: bool = False,
        poll_interval_seconds: float | None = None,
    ) -> SyncEvidence:
        """Start one sync, wait for it to finish, and return its evidence.

        When a sync is already running and ``force`` is false, Fivetran does not
        start another; phlo waits for the running one and records that it
        joined it.
        """
        before = self.get_connection(connection_id)
        before.check_syncable()
        joined = before.sync_state == "syncing" and not force
        started = self._clock()
        requested_at = datetime.now(UTC)
        self.start_sync(connection_id, force=force)
        logger.info(
            "fivetran_sync_requested",
            connection_id=connection_id,
            force=force,
            joined_running_sync=joined,
        )
        after = self.wait_for_sync(
            connection_id,
            after=before.last_completed_at,
            timeout_seconds=timeout_seconds,
            poll_interval_seconds=poll_interval_seconds,
        )
        return SyncEvidence(
            connection=after,
            triggered=True,
            joined_running_sync=joined,
            previous_completed_at=before.last_completed_at if before.has_completed_sync else None,
            requested_at=requested_at,
            elapsed_seconds=round(self._clock() - started, 2),
        )

    def last_sync(self, connection_id: str) -> SyncEvidence:
        """Return evidence of the last sync Fivetran ran on its own schedule.

        Raises: FivetranError when the connection has never finished a sync;
        SyncFailedError when the last one failed.
        """
        connection = self.get_connection(connection_id)
        connection.check_sync_state()
        if not connection.has_completed_sync:
            raise FivetranError(
                f"Fivetran connection {connection_id} has not finished a sync yet. "
                f"See {connection.dashboard_url}"
            )
        if not connection.last_sync_succeeded:
            problems = "; ".join(connection.problems()) or "no reason given"
            raise SyncFailedError(
                f"The last Fivetran sync of connection {connection_id} failed at "
                f"{_iso(connection.failed_at)} ({problems}). See {connection.dashboard_url}"
            )
        return SyncEvidence(
            connection=connection,
            triggered=False,
            joined_running_sync=False,
            previous_completed_at=None,
            requested_at=None,
            elapsed_seconds=None,
        )


def _backoff(attempt: int) -> float:
    return float(min(2**attempt, 60))


def _retry_after(response: requests.Response) -> float | None:
    value = response.headers.get("Retry-After")
    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            when = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return None
        if when.tzinfo is None:
            when = when.replace(tzinfo=UTC)
        seconds = (when - datetime.now(UTC)).total_seconds()
    if seconds != seconds:  # NaN
        return None
    return min(max(seconds, 0.0), float(MAX_RETRY_AFTER_SECONDS))


def _message(response: requests.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return response.text[:200]
    if isinstance(payload, dict):
        return str(payload.get("message") or payload.get("code") or payload)[:200]
    return str(payload)[:200]
