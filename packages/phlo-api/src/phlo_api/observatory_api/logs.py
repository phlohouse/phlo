"""Log querying API router.

Endpoints for reading the logs the project's monitoring source has collected,
correlated by run_id, asset_key, job_name and partition_key.

The router names no log store. It reads through whichever installed
monitoring source implements log reading; when a project has several, the
``store`` query parameter says which.

Key Endpoints:
    GET /connection: Check the log store answers.
    GET /query: Query logs with filters.
    GET /runs/{run_id}: Query logs for a specific run.
    GET /assets/{asset_key}: Query logs for a specific asset.
    GET /labels: Get the names logs can be filtered on.

Example:
    Querying logs for a run:

    .. code-block:: bash

        curl http://localhost:4000/api/v1/logs/runs/abc-123

"""

from __future__ import annotations

import asyncio
import atexit
import contextlib
import json
import os
import subprocess
import sys
import threading
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from multiprocessing.connection import Connection
from pathlib import Path
from typing import Annotated, Literal, TypeVar, cast

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from phlo.capabilities import (
    LogQuery,
    LogReader,
    LogRecord,
    LogStoreResponseError,
    LogStoreUnavailableError,
    monitoring_sources,
    resolve_log_reader,
)
from phlo.logging import get_logger
from pydantic import BaseModel

from phlo_api.errors import (
    BackendUnavailableError,
    BadGatewayError,
    BadInputError,
    PhloApiError,
    error_envelope,
)
from phlo_api.pagination import decode_cursor, paginate_items

logger = get_logger(__name__)

router = APIRouter(tags=["logs"])

MAX_REGEX_PATTERN_LENGTH = 512
REGEX_EVALUATION_TIMEOUT_SECONDS = 0.1
# Starting the worker's interpreter is not regex evaluation: on a busy or slow
# host it alone can take longer than the evaluation budget.
REGEX_WORKER_STARTUP_TIMEOUT_SECONDS = 10.0

LogLevel = Literal["debug", "info", "warn", "error"]
_T = TypeVar("_T")

_INVALID_REGEX_ERROR = {"error": "invalid_regex"}
_REGEX_EVALUATION_TIMEOUT_ERROR = {"error": "regex_evaluation_timeout"}


class _InvalidRegexError(Exception):
    """Raised when a message-filter regex is invalid."""


class _RegexEvaluationTimeoutError(Exception):
    """Raised when message-filter regex evaluation exceeds its budget."""


_REGEX_WORKER_PATH = Path(__file__).resolve().with_name("_log_regex_worker.py")

_regex_filter_lock = threading.Lock()
_regex_filter_process: subprocess.Popen[bytes] | None = None
_regex_filter_reader: Connection | None = None
_regex_filter_writer: Connection | None = None


def _start_regex_filter_worker() -> tuple[subprocess.Popen[bytes], Connection, Connection]:
    """Spawn the long-lived regex filter worker as a clean interpreter.

    ``python -I`` execs a fresh interpreter carrying no shared state from this
    multi-threaded process, unlike ``fork()`` which can copy a thread-held
    lock and deadlock the child. The worker announces itself once its
    interpreter is up; waiting for that here keeps start-up time out of the
    evaluation deadline.
    """
    to_worker_read, to_worker_write = os.pipe()
    from_worker_read, from_worker_write = os.pipe()
    try:
        process = subprocess.Popen(
            [sys.executable or "python3", "-I", str(_REGEX_WORKER_PATH)],
            stdin=to_worker_read,
            stdout=from_worker_write,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )
    finally:
        os.close(to_worker_read)
        os.close(from_worker_write)
    reader, writer = Connection(from_worker_read), Connection(to_worker_write)
    try:
        ready = reader.poll(REGEX_WORKER_STARTUP_TIMEOUT_SECONDS) and reader.recv() == ("ready", [])
    except (EOFError, OSError):
        ready = False
    if not ready:
        for connection in (reader, writer):
            with contextlib.suppress(OSError):
                connection.close()
        with contextlib.suppress(OSError):
            process.kill()
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(timeout=2)
        raise _RegexEvaluationTimeoutError
    return process, reader, writer


def _drop_regex_filter_worker() -> None:
    """Kill the current worker if any, close its pipes, and reap it."""
    global _regex_filter_process, _regex_filter_reader, _regex_filter_writer
    reader, writer, process = (
        _regex_filter_reader,
        _regex_filter_writer,
        _regex_filter_process,
    )
    _regex_filter_process = None
    _regex_filter_reader = None
    _regex_filter_writer = None
    for connection in (reader, writer):
        if connection is not None:
            with contextlib.suppress(OSError):
                connection.close()
    if process is None:
        return
    if process.poll() is None:
        with contextlib.suppress(OSError):
            process.kill()
    with contextlib.suppress(subprocess.TimeoutExpired):
        process.wait(timeout=2)


def _ensure_regex_filter_worker() -> tuple[Connection, Connection]:
    """Return live worker pipes, respawning the worker when it has died."""
    global _regex_filter_process, _regex_filter_reader, _regex_filter_writer
    if _regex_filter_process is not None and _regex_filter_process.poll() is not None:
        _drop_regex_filter_worker()
    if _regex_filter_process is None:
        _regex_filter_process, _regex_filter_reader, _regex_filter_writer = (
            _start_regex_filter_worker()
        )
    reader = _regex_filter_reader
    writer = _regex_filter_writer
    # reason: the worker always owns its pipes; this only narrows the types.
    if reader is None or writer is None:  # pragma: no cover
        raise RuntimeError("regex filter worker pipes not initialised")
    return reader, writer


def _filter_entries_with_regex(entries: list[LogEntry], pattern_text: str) -> list[LogEntry]:
    """Filter entries with a hard evaluation deadline inside a spawned worker.

    The worker enforces the deadline and is hard-killed and lazily respawned on
    timeout so a stuck evaluation can never stall the API process. Only
    matching indexes cross the process boundary, so errors can never include
    log contents.
    """
    with _regex_filter_lock:
        reader, writer = _ensure_regex_filter_worker()
        try:
            writer.send((pattern_text, [entry.message for entry in entries]))
            if not reader.poll(REGEX_EVALUATION_TIMEOUT_SECONDS):
                raise _RegexEvaluationTimeoutError
            status, matching_indexes = reader.recv()
        except _RegexEvaluationTimeoutError:
            _drop_regex_filter_worker()
            raise
        except (EOFError, OSError) as exc:
            _drop_regex_filter_worker()
            raise _RegexEvaluationTimeoutError from exc

    if status == "invalid":
        raise _InvalidRegexError
    if status != "matches":
        raise _RegexEvaluationTimeoutError
    return [entries[index] for index in matching_indexes]


def _shutdown_regex_filter_worker() -> None:
    with contextlib.suppress(Exception):
        _drop_regex_filter_worker()


atexit.register(_shutdown_regex_filter_worker)


# --- Pydantic Models ---


class LogEntry(BaseModel):
    """Represents a normalized log record carrying correlation metadata."""

    timestamp: str
    level: LogLevel
    message: str
    metadata: dict[str, str]


class LogQueryResult(BaseModel):
    """Contains query results: the entries plus ``has_more``, which says
    whether additional entries may exist beyond the returned limit.
    """

    entries: list[LogEntry]
    has_more: bool
    next_cursor: str | None = None


class LogStoreConnectionStatus(BaseModel):
    """Describes log store connectivity: which store answered, and its version
    when it reports one.
    """

    connected: bool
    store: str | None = None
    error: str | None = None
    version: str | None = None


class LogLabelsResponse(BaseModel):
    """Names logs can be filtered on."""

    labels: list[str]


StoreParam = Annotated[
    str | None,
    Query(description="Monitoring source to read logs from, when the project has several"),
]

_LEVELS: frozenset[str] = frozenset({"debug", "info", "warn", "error"})


# --- Log store access ---


def _log_reader(store: str | None) -> tuple[str, LogReader]:
    """Return the project's log reader, or say which ones could be chosen."""
    resolved = resolve_log_reader(store)
    if resolved is not None:
        return resolved
    available = [spec.name for spec in monitoring_sources() if isinstance(spec.provider, LogReader)]
    if store is not None:
        raise BadInputError(f"No log store named '{store}'. Available: {available}.")
    if not available:
        raise BackendUnavailableError(
            "No log store is installed. Add a monitoring service that collects logs."
        )
    raise BadInputError(f"Several log stores are installed; pass store=. Available: {available}.")


async def _read[T](store: str | None, call: Callable[[LogReader], T]) -> T:
    """Run one blocking log store call off the event loop with typed failures."""
    name, reader = _log_reader(store)
    try:
        return await asyncio.to_thread(call, reader)
    except LogStoreResponseError as exc:
        logger.exception("Log store returned an error", store=name)
        raise BadGatewayError("The log store returned an error response.") from exc
    except LogStoreUnavailableError as exc:
        logger.exception("Log store is unavailable", store=name)
        raise BackendUnavailableError("The log store is unavailable.") from exc
    except PhloApiError:
        raise
    except Exception as exc:
        logger.exception("Log store call failed", store=name)
        raise BackendUnavailableError("The log store is unavailable.") from exc


def _entry(record: LogRecord) -> LogEntry:
    level = record.level if record.level in _LEVELS else "info"
    return LogEntry(
        timestamp=record.timestamp,
        level=cast(LogLevel, level),
        message=record.message,
        metadata=dict(record.metadata),
    )


async def fetch_connection_status(store: str | None = None) -> LogStoreConnectionStatus:
    """Check whether the log store answers, returning its name and version."""
    name, _ = _log_reader(store)
    status = await _read(store, lambda reader: reader.log_store_status())
    return LogStoreConnectionStatus(
        connected=status.connected, store=name, error=status.error, version=status.version
    )


async def fetch_log_entries(
    start: str,
    end: str,
    run_id: str | None = None,
    asset_key: str | None = None,
    job: str | None = None,
    partition_key: str | None = None,
    check_name: str | None = None,
    level: LogLevel | None = None,
    service: str | None = None,
    limit: int = 100,
    store: str | None = None,
) -> LogQueryResult:
    """Read the log store with correlation filters, returning entries newest
    first and a has_more flag.

    Raises: BadInputError for unparsable start/end timestamps, BadGatewayError
    when the store answers with an error or unreadable response, and
    BackendUnavailableError when it cannot be reached or none is installed.
    """
    try:
        query = LogQuery(
            start=datetime.fromisoformat(start.replace("Z", "+00:00")),
            end=datetime.fromisoformat(end.replace("Z", "+00:00")),
            run_id=run_id,
            asset_key=asset_key,
            job_name=job,
            partition_key=partition_key,
            check_name=check_name,
            level=level,
            service=service,
            limit=limit,
        )
    except ValueError as exc:
        raise BadInputError("Invalid start or end timestamp.") from exc

    records = await _read(store, lambda reader: reader.read_logs(query))
    entries = sorted(
        (_entry(record) for record in records), key=lambda e: e.timestamp, reverse=True
    )
    return LogQueryResult(entries=entries, has_more=len(entries) == limit)


async def fetch_run_log_entries(
    run_id: str,
    level: LogLevel | None = None,
    limit: int = 500,
    query: str | None = None,
    regex: str | None = None,
    since: str | None = None,
    until: str | None = None,
    cursor: str | None = None,
    store: str | None = None,
) -> LogQueryResult:
    """Read the logs belonging to a run, returning
    paginated entries. Applies optional case-insensitive and regular-expression
    message filters after fetching.

    Raises: HTTPException with status 400 for an over-long or invalid regex,
    and 422 when regex evaluation exceeds its time budget.
    """
    if regex is not None and len(regex) > MAX_REGEX_PATTERN_LENGTH:
        raise HTTPException(status_code=400, detail=_INVALID_REGEX_ERROR)

    try:
        end = datetime.fromisoformat(until.replace("Z", "+00:00")) if until else datetime.now(UTC)
        start = (
            datetime.fromisoformat(since.replace("Z", "+00:00"))
            if since
            else end - timedelta(hours=24)
        )
    except ValueError as exc:
        raise BadInputError("Invalid since or until timestamp.") from exc

    offset = decode_cursor(cursor)
    query_limit = min(offset + limit, 2000)
    result = await fetch_log_entries(
        start=start.isoformat(),
        end=end.isoformat(),
        run_id=run_id,
        level=level,
        limit=query_limit,
        store=store,
    )
    entries = result.entries
    if query:
        entries = [entry for entry in entries if query.lower() in entry.message.lower()]
    if regex:
        try:
            entries = await asyncio.to_thread(_filter_entries_with_regex, entries, regex)
        except _InvalidRegexError as exc:
            raise HTTPException(status_code=400, detail=_INVALID_REGEX_ERROR) from exc
        except _RegexEvaluationTimeoutError as exc:
            raise HTTPException(status_code=422, detail=_REGEX_EVALUATION_TIMEOUT_ERROR) from exc
    page, next_cursor = paginate_items(entries, limit=limit, cursor=cursor)
    return LogQueryResult(
        entries=page,
        has_more=result.has_more or next_cursor is not None,
        next_cursor=next_cursor,
    )


async def fetch_asset_log_entries(
    asset_key: str,
    partition_key: str | None = None,
    level: LogLevel | None = None,
    hours_back: int = 24,
    limit: int = 200,
    store: str | None = None,
) -> LogQueryResult:
    """Read the logs belonging to an asset over a lookback window ending now."""
    end = datetime.now(UTC)
    start = end - timedelta(hours=hours_back)

    return await fetch_log_entries(
        start=start.isoformat(),
        end=end.isoformat(),
        asset_key=asset_key,
        partition_key=partition_key,
        level=level,
        limit=limit,
        store=store,
    )


async def fetch_log_labels(store: str | None = None) -> LogLabelsResponse:
    """Fetch the names logs can be filtered on from the log store."""
    labels = await _read(store, lambda reader: reader.log_labels())
    return LogLabelsResponse(labels=[str(label) for label in labels])


# --- API Endpoints ---


@router.get("/connection", response_model=LogStoreConnectionStatus)
async def check_connection(store: StoreParam = None) -> LogStoreConnectionStatus:
    """Check whether the log store is reachable."""
    return await fetch_connection_status(store)


@router.get("/query", response_model=LogQueryResult)
async def query_logs(
    start: str,
    end: str,
    run_id: str | None = None,
    asset_key: str | None = None,
    job: str | None = None,
    partition_key: str | None = None,
    check_name: str | None = None,
    level: LogLevel | None = None,
    service: str | None = None,
    limit: int = Query(default=100, le=1000),
    store: StoreParam = None,
) -> LogQueryResult:
    """Query logs with correlation filters.

    Optional filters cover run_id, asset_key, job, partition_key, check_name,
    level and service. Returns entries newest first and a has_more flag.
    """
    return await fetch_log_entries(
        start=start,
        end=end,
        run_id=run_id,
        asset_key=asset_key,
        job=job,
        partition_key=partition_key,
        check_name=check_name,
        level=level,
        service=service,
        limit=limit,
        store=store,
    )


@router.get("/runs/{run_id}", response_model=LogQueryResult)
async def query_run_logs(
    run_id: str,
    level: LogLevel | None = None,
    limit: int = Query(default=500, le=2000),
    query: str | None = None,
    regex: str | None = None,
    since: str | None = None,
    until: str | None = None,
    cursor: str | None = None,
    store: StoreParam = None,
) -> LogQueryResult:
    """Query logs for a run, returning the paginated result."""
    return await fetch_run_log_entries(
        run_id=run_id,
        level=level,
        limit=limit,
        query=query,
        regex=regex,
        since=since,
        until=until,
        cursor=cursor,
        store=store,
    )


@router.get("/runs/{run_id}/stream")
async def stream_run_logs(
    run_id: str,
    timeout_seconds: int = Query(default=30, ge=1, le=120),
    interval_seconds: float = Query(default=2.0, ge=0.25, le=10.0),
    limit: int = Query(default=200, le=2000),
    store: StoreParam = None,
) -> StreamingResponse:
    """Stream bounded Server-Sent Events for run logs.

    Initial backend failures use HTTP status; later failures use SSE because
    headers have already been sent.
    """
    first_result = await fetch_run_log_entries(run_id=run_id, limit=limit, store=store)

    async def events() -> AsyncIterator[str]:
        """Yield log events until the deadline, then a done event."""
        deadline = datetime.now(UTC) + timedelta(seconds=timeout_seconds)
        # Polling re-reads the store from scratch each interval and log stores
        # offer no shared cursor, so entries are deduped by content identity
        # (timestamp, level, message) to emit each record once per stream.
        seen: set[str] = set()
        result = first_result
        while datetime.now(UTC) < deadline:
            for entry in result.entries:
                entry_id = f"{entry.timestamp}:{entry.level}:{entry.message}"
                if entry_id in seen:
                    continue
                seen.add(entry_id)
                yield f"event: log\ndata: {entry.model_dump_json()}\n\n"
            await asyncio.sleep(interval_seconds)
            if datetime.now(UTC) < deadline:
                try:
                    result = await fetch_run_log_entries(run_id=run_id, limit=limit, store=store)
                except PhloApiError as exc:
                    yield f"event: error\ndata: {json.dumps(error_envelope(exc))}\n\n"
                    return
        yield f"event: done\ndata: {json.dumps({'run_id': run_id})}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")


@router.get("/assets/{asset_key:path}", response_model=LogQueryResult)
async def query_asset_logs(
    asset_key: str,
    partition_key: str | None = None,
    level: LogLevel | None = None,
    hours_back: int = Query(default=24, le=168),
    limit: int = Query(default=200, le=1000),
    store: StoreParam = None,
) -> LogQueryResult:
    """Query logs for an asset over a lookback window ending now."""
    return await fetch_asset_log_entries(
        asset_key=asset_key,
        partition_key=partition_key,
        level=level,
        hours_back=hours_back,
        limit=limit,
        store=store,
    )


@router.get("/labels", response_model=LogLabelsResponse)
async def get_log_labels(store: StoreParam = None) -> LogLabelsResponse:
    """Get the names logs can be filtered on."""
    return await fetch_log_labels(store)
