"""Tests for the log API: store selection, typed failures and regex filtering.

The router reads through whichever monitoring source implements log reading
and names none. Store failures map to typed 502/503 responses. Regex
filtering must reject oversized or invalid patterns before fetching, time
out as a structured 422, and never echo log content in errors.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from time import monotonic

import httpx
import pytest
from fastapi import FastAPI, HTTPException

from phlo.capabilities import (
    LogQuery,
    LogRecord,
    LogStoreResponseError,
    LogStoreStatus,
    LogStoreUnavailableError,
    MonitoringSourceSpec,
)
from phlo_api.errors import BackendUnavailableError, BadGatewayError, BadInputError
from phlo_api.observatory_api import logs
from phlo_api.observatory_api.logs import (
    LogEntry,
    LogQueryResult,
    fetch_connection_status,
    fetch_log_entries,
    fetch_log_labels,
    fetch_run_log_entries,
)


class _Reader:
    """A log reader that records what it was asked."""

    def __init__(self, records: list[LogRecord] | None = None, error: Exception | None = None):
        self.records = records or []
        self.error = error
        self.queries: list[LogQuery] = []

    def log_store_status(self) -> LogStoreStatus:
        if self.error:
            raise self.error
        return LogStoreStatus(connected=True, version="1.2.3")

    def read_logs(self, query: LogQuery) -> list[LogRecord]:
        self.queries.append(query)
        if self.error:
            raise self.error
        return self.records

    def log_labels(self) -> list[str]:
        return ["service", "level"]


class _LinksOnly:
    """A monitoring source that reads no logs."""

    def dashboard_links(self) -> list:
        return []


def _install(monkeypatch, **providers: object) -> None:
    specs = [MonitoringSourceSpec(name=name, provider=p) for name, p in sorted(providers.items())]
    monkeypatch.setattr("phlo.application.observability.monitoring_sources", lambda: specs)
    monkeypatch.setattr(logs, "monitoring_sources", lambda: specs)


WINDOW = {"start": "2026-01-01T00:00:00Z", "end": "2026-01-02T00:00:00Z"}


@pytest.mark.anyio
async def test_the_only_installed_log_reader_is_used(monkeypatch) -> None:
    reader = _Reader([LogRecord("2026-01-01T10:00:00", "error", "boom", {"run_id": "r1"})])
    _install(monkeypatch, tool=reader, dashboards=_LinksOnly())

    result = await fetch_log_entries(**WINDOW, run_id="r1", job="daily", limit=50)

    assert [(e.level, e.message, e.metadata) for e in result.entries] == [
        ("error", "boom", {"run_id": "r1"})
    ]
    query = reader.queries[0]
    assert (query.run_id, query.job_name, query.limit) == ("r1", "daily", 50)
    assert query.start == datetime(2026, 1, 1, tzinfo=UTC)


@pytest.mark.anyio
async def test_entries_come_back_newest_first_with_unknown_levels_as_info(monkeypatch) -> None:
    _install(
        monkeypatch,
        tool=_Reader(
            [
                LogRecord("2026-01-01T10:00:00", "NOTICE", "older"),
                LogRecord("2026-01-01T11:00:00", "warn", "newer"),
            ]
        ),
    )

    result = await fetch_log_entries(**WINDOW, limit=2)

    assert [(e.message, e.level) for e in result.entries] == [("newer", "warn"), ("older", "info")]
    assert result.has_more is True


@pytest.mark.anyio
async def test_no_log_store_is_a_typed_503(monkeypatch) -> None:
    _install(monkeypatch, dashboards=_LinksOnly())

    with pytest.raises(BackendUnavailableError, match="No log store is installed"):
        await fetch_log_entries(**WINDOW)


@pytest.mark.anyio
async def test_several_log_stores_need_a_choice(monkeypatch) -> None:
    first, second = _Reader(), _Reader()
    _install(monkeypatch, alpha=first, beta=second)

    with pytest.raises(BadInputError, match=r"pass store=.*\['alpha', 'beta'\]"):
        await fetch_log_entries(**WINDOW)

    await fetch_log_entries(**WINDOW, store="beta")
    assert (len(first.queries), len(second.queries)) == (0, 1)

    with pytest.raises(BadInputError, match="No log store named 'gamma'"):
        await fetch_log_entries(**WINDOW, store="gamma")


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (LogStoreUnavailableError("down"), BackendUnavailableError),
        (LogStoreResponseError("bad"), BadGatewayError),
        (RuntimeError("anything else"), BackendUnavailableError),
    ],
)
async def test_store_failures_are_typed(monkeypatch, error, expected) -> None:
    _install(monkeypatch, tool=_Reader(error=error))

    with pytest.raises(expected):
        await fetch_log_entries(**WINDOW)
    with pytest.raises(expected):
        await fetch_connection_status()


@pytest.mark.anyio
async def test_invalid_window_is_rejected_before_the_store_is_read(monkeypatch) -> None:
    reader = _Reader()
    _install(monkeypatch, tool=reader)

    with pytest.raises(BadInputError, match="Invalid start or end"):
        await fetch_log_entries(start="yesterday", end="today")
    assert reader.queries == []


@pytest.mark.anyio
async def test_connection_status_names_the_store_that_answered(monkeypatch) -> None:
    _install(monkeypatch, tool=_Reader())

    status = await fetch_connection_status()
    labels = await fetch_log_labels()

    assert (status.connected, status.store, status.version) == (True, "tool", "1.2.3")
    assert labels.labels == ["service", "level"]


@pytest.mark.anyio
async def test_run_log_regex_preserves_documented_filtering(monkeypatch) -> None:
    entries = [
        LogEntry(timestamp="1", level="info", message="Started job 42", metadata={}),
        LogEntry(timestamp="2", level="info", message="Completed job 42", metadata={}),
    ]

    async def fetch_entries(**_: object) -> LogQueryResult:
        return LogQueryResult(entries=entries, has_more=False)

    monkeypatch.setattr(logs, "fetch_log_entries", fetch_entries)

    result = await fetch_run_log_entries("run-1", regex=r"^Started\s+job\s+\d+$")

    assert [entry.message for entry in result.entries] == ["Started job 42"]


@pytest.mark.anyio
async def test_run_log_regex_budget_excludes_worker_startup(monkeypatch, tmp_path) -> None:
    """A slow interpreter start must not read as a regex evaluation timeout."""
    slow_worker = tmp_path / "slow_worker.py"
    slow_worker.write_text(
        "import runpy, time\n"
        f"time.sleep({logs.REGEX_EVALUATION_TIMEOUT_SECONDS * 5})\n"
        f"runpy.run_path({str(logs._REGEX_WORKER_PATH)!r}, run_name='__main__')\n"
    )
    entries = [
        LogEntry(timestamp="1", level="info", message="Started job 42", metadata={}),
        LogEntry(timestamp="2", level="info", message="Completed job 42", metadata={}),
    ]

    async def fetch_entries(**_: object) -> LogQueryResult:
        return LogQueryResult(entries=entries, has_more=False)

    monkeypatch.setattr(logs, "fetch_log_entries", fetch_entries)
    logs._drop_regex_filter_worker()
    monkeypatch.setattr(logs, "_REGEX_WORKER_PATH", slow_worker)
    try:
        result = await fetch_run_log_entries("run-1", regex=r"^Started\s+job\s+\d+$")
    finally:
        logs._drop_regex_filter_worker()

    assert [entry.message for entry in result.entries] == ["Started job 42"]


@pytest.mark.anyio
async def test_run_log_regex_rejects_oversized_pattern_before_fetch(monkeypatch) -> None:
    async def fetch_entries(**_: object) -> LogQueryResult:
        raise AssertionError(
            "oversized regex must be rejected before fetching or iterating messages"
        )

    monkeypatch.setattr(logs, "fetch_log_entries", fetch_entries)

    with pytest.raises(HTTPException) as exc:
        await fetch_run_log_entries("run-1", regex="a" * 513)

    assert exc.value.status_code == 400
    assert exc.value.detail == {"error": "invalid_regex"}


@pytest.mark.anyio
async def test_run_log_regex_rejects_invalid_syntax_without_log_content(monkeypatch) -> None:
    secret_message = "credential=do-not-echo"

    async def fetch_entries(**_: object) -> LogQueryResult:
        return LogQueryResult(
            entries=[LogEntry(timestamp="1", level="info", message=secret_message, metadata={})],
            has_more=False,
        )

    monkeypatch.setattr(logs, "fetch_log_entries", fetch_entries)

    with pytest.raises(HTTPException) as exc:
        await fetch_run_log_entries("run-1", regex="(")

    assert exc.value.status_code == 400
    assert exc.value.detail == {"error": "invalid_regex"}
    assert secret_message not in str(exc.value.detail)


@pytest.mark.anyio
async def test_run_log_regex_timeout_does_not_stall_heartbeat_request(monkeypatch) -> None:
    secret_message = "a" * 30 + "!"
    fetched = asyncio.Event()

    async def fetch_entries(**_: object) -> LogQueryResult:
        fetched.set()
        return LogQueryResult(
            entries=[LogEntry(timestamp="1", level="info", message=secret_message, metadata={})],
            has_more=False,
        )

    monkeypatch.setattr(logs, "fetch_log_entries", fetch_entries)
    app = FastAPI()
    app.include_router(logs.router, prefix="/api/v1/logs")

    @app.get("/heartbeat")
    async def heartbeat() -> dict[str, bool]:
        return {"alive": True}

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        filter_request = asyncio.create_task(
            client.get("/api/v1/logs/runs/run-1", params={"regex": r"(a+)+$"})
        )
        await asyncio.wait_for(fetched.wait(), timeout=5)
        heartbeat_started = monotonic()
        heartbeat_response = await client.get("/heartbeat")
        heartbeat_seconds = monotonic() - heartbeat_started
        filter_response = await filter_request

    assert heartbeat_response.json() == {"alive": True}
    # In-process backtracking would block the loop for seconds; the worker's
    # 0.1s budget must keep the heartbeat well under a second.
    assert heartbeat_seconds < 1.0
    assert filter_response.status_code == 422
    assert filter_response.json() == {"detail": {"error": "regex_evaluation_timeout"}}
    assert secret_message not in filter_response.text
