"""Tests for the Airbyte public API client: sign-in, requests and fail-closed jobs."""

from __future__ import annotations

from typing import Any

import pytest
import requests

from phlo_airbyte.client import (
    AirbyteAuthError,
    AirbyteClient,
    AirbyteError,
    AmbiguousJobStateError,
)
from phlo_airbyte.settings import AirbyteSettings

BASE = "http://127.0.0.1:8000/api/public/v1"


class FakeResponse:
    def __init__(self, status_code: int, payload: Any = None) -> None:
        self.status_code = status_code
        self._payload = payload
        self.content = b"{}" if payload is not None else b""
        self.text = str(payload)

    def json(self) -> Any:
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeAirbyte:
    """Airbyte's public API: tokens, jobs and connections, with scripted job states."""

    def __init__(self, statuses: list[str] | None = None, token_status: int = 200) -> None:
        self.statuses = list(statuses or ["running", "succeeded"])
        self.token_status = token_status
        self.tokens_issued = 0
        self.reject_next_with_401 = False
        self.trouble: list[int | Exception] = []
        self.running: dict[str, Any] | None = None
        self.calls: list[tuple[str, str, Any, str | None]] = []

    def post(self, url: str, json: Any = None, timeout: float = 0) -> FakeResponse:
        assert url == f"{BASE}/applications/token"
        assert json == {
            "client_id": "id",
            "client_secret": "secret",
            "grant_type": "client_credentials",
        }
        if self.token_status != 200:
            return FakeResponse(self.token_status, {"message": "nope"})
        self.tokens_issued += 1
        return FakeResponse(200, {"access_token": f"t{self.tokens_issued}", "expires_in": 900})

    def get(self, url: str, timeout: float = 0) -> FakeResponse:
        return FakeResponse(200 if url == f"{BASE}/health" else 404, {})

    def request(self, method, url, json=None, params=None, headers=None, timeout=0):
        self.calls.append(
            (method, url.removeprefix(BASE), json or params, headers["Authorization"])
        )
        if self.reject_next_with_401:
            self.reject_next_with_401 = False
            return FakeResponse(401, {"message": "expired"})
        if self.trouble:
            answer = self.trouble.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return FakeResponse(answer, {"message": "busy"})
        if method == "POST" and url == f"{BASE}/jobs" and self.running:
            return FakeResponse(409, {"message": "A sync is already running"})
        if method == "GET" and url == f"{BASE}/jobs":
            return FakeResponse(200, {"data": [self.running] if self.running else []})
        if method == "POST" and url == f"{BASE}/jobs":
            return FakeResponse(200, {"jobId": 42, "status": "pending", "startTime": "t0"})
        if method == "GET" and url == f"{BASE}/jobs/42":
            status = self.statuses.pop(0)
            return FakeResponse(
                200, {"jobId": 42, "status": status, "rowsSynced": 3, "lastUpdatedAt": "t1"}
            )
        if method == "GET" and url == f"{BASE}/connections":
            offset = params["offset"]
            page = [{"connectionId": f"c{i}"} for i in range(offset, min(offset + 100, 150))]
            return FakeResponse(200, {"data": page})
        return FakeResponse(404, {"message": "not found"})


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def _client(api: FakeAirbyte, clock: Clock | None = None) -> AirbyteClient:
    settings = AirbyteSettings(airbyte_api_url=BASE, airbyte_poll_interval_seconds=1)
    clock = clock or Clock()
    return AirbyteClient(
        "id",
        "secret",
        settings=settings,
        session=api,  # type: ignore[arg-type]  # reason: FakeAirbyte stands in for requests.Session
        clock=clock,
        sleep=clock.sleep,
    )


def test_run_sync_signs_in_starts_a_job_and_returns_evidence() -> None:
    api = FakeAirbyte()
    clock = Clock()
    evidence = _client(api, clock).run_sync("conn-1")

    assert evidence["status"] == "succeeded"
    assert evidence["job_id"] == "42"
    assert evidence["rows_synced"] == 3
    assert api.calls[0] == (
        "POST",
        "/jobs",
        {"connectionId": "conn-1", "jobType": "sync"},
        "Bearer t1",
    )
    assert all(call[3] == "Bearer t1" for call in api.calls)
    assert api.tokens_issued == 1


def test_a_refused_token_is_renewed_once() -> None:
    api = FakeAirbyte()
    client = _client(api)
    api.reject_next_with_401 = True
    client.trigger_sync("conn-1")
    assert api.tokens_issued == 2
    assert api.calls[-1][3] == "Bearer t2"


def test_the_token_is_renewed_before_it_expires() -> None:
    api = FakeAirbyte()
    clock = Clock()
    client = _client(api, clock)
    client.trigger_sync("conn-1")
    clock.now += 899
    client.trigger_sync("conn-1")
    assert api.tokens_issued == 2


def test_refused_credentials_fail_with_an_auth_error() -> None:
    with pytest.raises(AirbyteAuthError, match="refused the client id and secret"):
        _client(FakeAirbyte(token_status=401)).trigger_sync("conn-1")


def test_missing_credentials_are_refused_up_front() -> None:
    with pytest.raises(AirbyteAuthError):
        AirbyteClient("", "secret")


@pytest.mark.parametrize("status", ["failed", "cancelled"])
def test_run_sync_raises_for_an_unsuccessful_end(status: str) -> None:
    clock = Clock()
    with pytest.raises(AirbyteError, match=f"ended with status '{status}'"):
        _client(FakeAirbyte([status]), clock).run_sync("conn-1")


def test_unknown_job_status_fails_closed() -> None:
    assert AirbyteClient.classify_status("succeeded") == "succeeded"
    assert AirbyteClient.classify_status("running") is None
    assert AirbyteClient.classify_status("incomplete") is None
    with pytest.raises(AmbiguousJobStateError, match="refusing to guess"):
        AirbyteClient.classify_status("mystery-state")
    with pytest.raises(AmbiguousJobStateError):
        AirbyteClient.classify_status(None)


def test_run_sync_times_out_without_a_terminal_state() -> None:
    clock = Clock()
    api = FakeAirbyte(["running"] * 10)
    with pytest.raises(TimeoutError, match="did not reach a terminal state"):
        _client(api, clock).run_sync("conn-1", timeout_seconds=3)


def test_connections_are_read_page_by_page() -> None:
    connections = _client(FakeAirbyte()).list_connections()
    assert [c["connectionId"] for c in connections][-1] == "c149"
    assert len(connections) == 150


def test_health_needs_no_sign_in() -> None:
    api = FakeAirbyte()
    assert _client(api).health_check() is True
    assert api.tokens_issued == 0


def test_a_lost_answer_does_not_fail_a_running_sync() -> None:
    api = FakeAirbyte(["running", "running", "succeeded"])
    client = _client(api)
    trigger = client.trigger_sync

    def start(connection_id: str) -> dict[str, Any]:
        job = trigger(connection_id)
        api.trouble = [requests.ConnectionError("reset"), 503, 429]
        return job

    client.trigger_sync = start  # type: ignore[method-assign]  # reason: trouble starts after it
    assert client.run_sync("conn-1")["status"] == "succeeded"


def test_airbyte_that_stays_away_fails_the_run() -> None:
    api = FakeAirbyte()
    api.trouble = [503] * 5
    with pytest.raises(AirbyteError, match=r"GET /jobs/42 failed \(503\)"):
        _client(api).get_job("42")


@pytest.mark.parametrize("trouble", [503, requests.Timeout("slow")])
def test_starting_a_sync_is_not_repeated_blindly(trouble: int | Exception) -> None:
    """Airbyte may have started it before the answer was lost."""
    api = FakeAirbyte()
    api.trouble = [trouble]
    with pytest.raises(AirbyteError):
        _client(api).trigger_sync("conn-1")
    assert [call[:2] for call in api.calls] == [("POST", "/jobs")]


def test_a_sync_already_running_is_waited_for() -> None:
    api = FakeAirbyte()
    api.running = {"jobId": 42, "status": "running", "startTime": "t0"}
    evidence = _client(api).run_sync("conn-1")
    assert (evidence["job_id"], evidence["joined_running_sync"]) == ("42", True)


def test_a_conflict_without_a_running_sync_fails() -> None:
    api = FakeAirbyte()
    api.running = {"jobId": 41, "status": "succeeded"}
    with pytest.raises(AirbyteError, match="already running"):
        _client(api).run_sync("conn-1")


def test_an_address_that_is_not_the_api_is_named() -> None:
    class Page(FakeResponse):
        def json(self) -> Any:
            raise ValueError("no JSON")

    api = FakeAirbyte()
    api.post = lambda url, json=None, timeout=0: Page(200, "<html>")  # type: ignore[method-assign]  # reason: the web app answers
    with pytest.raises(AirbyteError, match="Check AIRBYTE_API_URL"):
        _client(api).list_connections()
