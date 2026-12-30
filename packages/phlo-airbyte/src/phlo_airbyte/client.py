"""Airbyte public API client with fail-closed job-state handling.

phlo talks to an Airbyte the project runs itself (installed with Airbyte's
``abctl``, or a Helm install) or to Airbyte Cloud, through Airbyte's public API.
Dagster owns scheduling; Airbyte owns connectors, their credentials and state.
This client starts one sync, polls its job, and only returns a verdict when
Airbyte reports a known terminal state. Unknown states raise
:class:`AmbiguousJobStateError` so the phlo asset fails closed instead of
guessing.

Every request carries a bearer token that the client exchanges for the
connection's client id and secret (``POST /applications/token``) and renews
before it expires.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

import requests
from phlo.logging import get_logger

from phlo_airbyte.settings import AirbyteSettings, get_settings

if TYPE_CHECKING:
    from collections.abc import Callable

logger = get_logger(__name__)

# Seconds before a token's stated expiry at which the client asks for a new one.
TOKEN_RENEWAL_MARGIN_SECONDS = 60

# How often one request is tried when Airbyte does not answer or says to come back.
REQUEST_ATTEMPTS = 5
_TEMPORARY = frozenset({429, 500, 502, 503, 504})
# Airbyte's answer to starting a sync that is already running.
_ALREADY_RUNNING = 409

KNOWN_TERMINAL_STATUSES: dict[str, str] = {
    "succeeded": "succeeded",
    "failed": "failed",
    "cancelled": "cancelled",
}
IN_PROGRESS_STATUSES = frozenset({"pending", "running", "incomplete"})


class AirbyteError(RuntimeError):
    """An Airbyte API call or sync did not succeed."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        """Keep the HTTP status next to the message, when there was one."""
        super().__init__(message)
        self.status_code = status_code


class AirbyteAuthError(AirbyteError):
    """Airbyte refused the client id and secret, or the token they gave."""


class AmbiguousJobStateError(AirbyteError):
    """Raised when a sync job reports a state phlo does not know."""


class AirbyteClient:
    """HTTP client for Airbyte's public API."""

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        *,
        settings: AirbyteSettings | None = None,
        session: requests.Session | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not client_id or not client_secret:
            raise AirbyteAuthError("An Airbyte client id and secret are both required")
        self._client_id = client_id
        self._client_secret = client_secret
        self._settings = settings
        self._session = session or requests.Session()
        self._clock = clock
        self._sleep = sleep
        self._token: str | None = None
        self._token_expires_at = 0.0

    @property
    def settings(self) -> AirbyteSettings:
        if self._settings is None:
            self._settings = get_settings()
        return self._settings

    def _url(self, path: str) -> str:
        return f"{self.settings.api_base()}{path}"

    def _access_token(self) -> str:
        if self._token is not None and self._clock() < self._token_expires_at:
            return self._token
        response = self._answer(
            "POST /applications/token",
            lambda: self._session.post(
                self._url("/applications/token"),
                json={
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                    "grant_type": "client_credentials",
                },
                timeout=self.settings.airbyte_request_timeout_seconds,
            ),
        )
        if response.status_code in (400, 401, 403):
            raise AirbyteAuthError(
                f"Airbyte refused the client id and secret ({response.status_code}) at "
                f"{self.settings.api_base()}"
            )
        payload = self._payload(response, "POST /applications/token")
        token = payload.get("access_token")
        if not token:
            raise AirbyteAuthError("Airbyte returned no access token")
        lifetime = float(payload.get("expires_in") or 180)
        self._token = str(token)
        self._token_expires_at = self._clock() + max(
            lifetime - TOKEN_RENEWAL_MARGIN_SECONDS, lifetime / 2
        )
        return self._token

    def _answer(
        self, what: str, send: Callable[[], requests.Response], *, repeatable: bool = True
    ) -> requests.Response:
        """Send a request, again after a pause while Airbyte is briefly unreachable or busy.

        A sync runs for hours, and one lost answer must not fail it. A request that
        is not ``repeatable`` is only sent again when Airbyte said it did nothing (429).
        """
        for attempt in range(1, REQUEST_ATTEMPTS + 1):
            last = attempt == REQUEST_ATTEMPTS
            try:
                response = send()
            except (requests.ConnectionError, requests.Timeout) as exc:
                if last or not repeatable:
                    raise AirbyteError(f"Airbyte {what} got no answer: {exc}") from exc
                reason = type(exc).__name__
            else:
                status = response.status_code
                if status not in _TEMPORARY or last or not (repeatable or status == 429):
                    return response
                reason = str(status)
            logger.warning("airbyte_request_repeated", request=what, attempt=attempt, reason=reason)
            self._sleep(min(2**attempt, 60))
        raise AssertionError("unreachable")

    def _payload(self, response: requests.Response, what: str) -> dict[str, Any]:
        """The answer's JSON object; raises AirbyteError for an error or another answer."""
        if response.status_code >= 400:
            raise AirbyteError(
                f"Airbyte {what} failed ({response.status_code}): {response.text[:500]}",
                status_code=response.status_code,
            )
        if not response.content:
            return {}
        try:
            payload = response.json()
        except ValueError as exc:
            raise AirbyteError(
                f"Airbyte {what} returned no JSON. Check AIRBYTE_API_URL "
                f"({self.settings.api_base()}): for your own Airbyte it ends in /api/public/v1"
            ) from exc
        return payload if isinstance(payload, dict) else {}

    def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        for attempt in (1, 2):
            token = self._access_token()
            response = self._answer(
                f"{method} {path}",
                lambda: self._session.request(
                    method,
                    self._url(path),
                    json=json_body,
                    params=params,
                    headers={
                        "Authorization": f"Bearer {token}",  # noqa: B023  # reason: called at once
                        "Accept": "application/json",
                    },
                    timeout=self.settings.airbyte_request_timeout_seconds,
                ),
                repeatable=method == "GET",
            )
            if response.status_code == 401 and attempt == 1:
                # The token expired early or was revoked: get a new one, once.
                self._token = None
                continue
            if response.status_code in (401, 403):
                raise AirbyteAuthError(
                    f"Airbyte refused {method} {path} ({response.status_code}); "
                    "check the application's permissions"
                )
            return self._payload(response, f"{method} {path}")
        raise AirbyteAuthError(f"Airbyte refused {method} {path} after a new token")

    def health_check(self) -> bool:
        """Return whether Airbyte answers its health endpoint (no sign-in needed)."""
        try:
            response = self._session.get(
                self._url("/health"), timeout=self.settings.airbyte_request_timeout_seconds
            )
        except requests.RequestException:
            logger.warning("airbyte_health_check_failed", exc_info=True)
            return False
        return response.status_code == 200

    def check_access(self) -> None:
        """Sign in and read the workspaces, raising when Airbyte refuses either."""
        self._request("GET", "/workspaces", params={"limit": 1})

    def list_connections(self, workspace_id: str | None = None) -> list[dict[str, Any]]:
        """List connections, in one workspace when given (else the setting, else all)."""
        workspace = workspace_id or self.settings.airbyte_workspace_id
        params: dict[str, Any] = {"limit": 100}
        if workspace:
            params["workspaceIds"] = workspace
        connections: list[dict[str, Any]] = []
        offset = 0
        while True:
            payload = self._request("GET", "/connections", params={**params, "offset": offset})
            page = [item for item in payload.get("data") or [] if isinstance(item, dict)]
            connections.extend(page)
            if len(page) < params["limit"]:
                return connections
            offset += len(page)

    def trigger_sync(self, connection_id: str) -> dict[str, Any]:
        """Start one sync for a pre-existing Airbyte connection; return its job."""
        return self._request(
            "POST", "/jobs", json_body={"connectionId": connection_id, "jobType": "sync"}
        )

    def running_job(self, connection_id: str) -> dict[str, Any] | None:
        """Return the connection's newest sync job when it has not ended yet, else None."""
        payload = self._request(
            "GET",
            "/jobs",
            params={
                "connectionId": connection_id,
                "jobType": "sync",
                "orderBy": "createdAt|DESC",
                "limit": 1,
            },
        )
        jobs = [item for item in payload.get("data") or [] if isinstance(item, dict)]
        if jobs and self.classify_status(jobs[0].get("status")) is None:
            return jobs[0]
        return None

    def _start_or_join(self, connection_id: str) -> tuple[dict[str, Any], bool]:
        """Start a sync, or return the one already running and True."""
        try:
            return self.trigger_sync(connection_id), False
        except AirbyteError as exc:
            running = (
                self.running_job(connection_id) if exc.status_code == _ALREADY_RUNNING else None
            )
            if running is None:
                raise
            return running, True

    def get_job(self, job_id: str) -> dict[str, Any]:
        """Return the current record of one job."""
        return self._request("GET", f"/jobs/{job_id}")

    @staticmethod
    def classify_status(status: str | None) -> str | None:
        """Map an Airbyte job status to a phlo terminal verdict, else None.

        Raises AmbiguousJobStateError for any status that is neither a known
        terminal state nor a known in-progress state, so callers fail closed.
        """
        if status is None:
            raise AmbiguousJobStateError("Airbyte job returned no status")
        normalized = str(status).strip().lower()
        if normalized in KNOWN_TERMINAL_STATUSES:
            return KNOWN_TERMINAL_STATUSES[normalized]
        if normalized in IN_PROGRESS_STATUSES:
            return None
        raise AmbiguousJobStateError(
            f"Unknown Airbyte job status {status!r}; refusing to guess the outcome"
        )

    def run_sync(
        self,
        connection_id: str,
        *,
        poll_interval_seconds: int | None = None,
        timeout_seconds: int = 3600,
    ) -> dict[str, Any]:
        """Run one sync to a verified terminal state and return its evidence.

        When the connection is syncing already, as after a run that stopped
        waiting, phlo waits for that sync and the evidence says it joined it.

        The evidence carries the job id, connection id, terminal status, row
        and byte counts and timestamps for lineage. Failed or cancelled syncs,
        unknown states and timeouts raise rather than reporting success.
        """
        poll_interval = poll_interval_seconds or self.settings.airbyte_poll_interval_seconds
        started = self._clock()
        job, joined = self._start_or_join(connection_id)
        job_id = str(job.get("jobId") or "")
        if not job_id:
            raise AmbiguousJobStateError("Airbyte started a sync but returned no job id")
        logger.debug(
            "airbyte_sync_started",
            connection_id=connection_id,
            job_id=job_id,
            joined_running_sync=joined,
        )

        while True:
            record = self.get_job(job_id)
            verdict = self.classify_status(record.get("status"))
            if verdict is not None:
                if verdict != "succeeded":
                    raise AirbyteError(
                        f"Airbyte sync {job_id} for connection {connection_id} "
                        f"ended with status {verdict!r}"
                    )
                return {
                    "job_id": job_id,
                    "connection_id": connection_id,
                    "status": verdict,
                    "joined_running_sync": joined,
                    "started_at": record.get("startTime") or job.get("startTime"),
                    "ended_at": record.get("lastUpdatedAt"),
                    "elapsed_seconds": round(self._clock() - started, 2),
                    "rows_synced": record.get("rowsSynced"),
                    "bytes_synced": record.get("bytesSynced"),
                }
            if self._clock() - started > timeout_seconds:
                raise TimeoutError(
                    f"Airbyte sync {job_id} for connection {connection_id} did not reach a "
                    f"terminal state within {timeout_seconds}s"
                )
            self._sleep(poll_interval)
