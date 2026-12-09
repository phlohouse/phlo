"""Loki Log Querying API Router.

Endpoints for querying logs from Loki.
Supports correlation by run_id, asset_key, job_name, and partition_key.

This module provides a unified interface to query structured logs from
the Loki log aggregation system. It supports filtering by various
correlation IDs to enable debugging of data pipelines and operations.

Key Endpoints:
    GET /connection: Check Loki connectivity.
    GET /query: Query logs with filters.
    GET /runs/{run_id}: Query logs for a specific Dagster run.
    GET /assets/{asset_key}: Query logs for a specific asset.
    GET /labels: Get available log label keys.

Environment Variables:
    LOKI_URL: URL for the Loki server.

Example:
    Querying logs for a Dagster run:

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
from datetime import datetime, timedelta
from multiprocessing.connection import Connection
from pathlib import Path
from typing import Any, Literal

import httpx
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from phlo.config.env import project_env_value
from phlo.config.network import resolve_url
from phlo.logging import get_logger
from phlo_api.errors import (
    BackendUnavailableError,
    BadGatewayError,
    BadInputError,
    PhloApiError,
    error_envelope,
)
from phlo_api.observatory_api.http_client import backend_client
from phlo_api.pagination import decode_cursor, paginate_items

logger = get_logger(__name__)

router = APIRouter(tags=["loki"])

DEFAULT_LOKI_URL = "http://loki:3100"
MAX_REGEX_PATTERN_LENGTH = 512
REGEX_EVALUATION_TIMEOUT_SECONDS = 0.1
# Starting the worker's interpreter is not regex evaluation: on a busy or slow
# host it alone can take longer than the evaluation budget.
REGEX_WORKER_STARTUP_TIMEOUT_SECONDS = 10.0

LogLevel = Literal["debug", "info", "warn", "error"]

_LOKI_URL_OVERRIDE_ERROR = {
    "error": "loki_url_override_not_allowed",
    "message": "Caller-supplied loki_url is not allowed; use the operator-configured Loki endpoint.",
}
_INVALID_REGEX_ERROR = {"error": "invalid_regex"}
_REGEX_EVALUATION_TIMEOUT_ERROR = {"error": "regex_evaluation_timeout"}


class _InvalidRegexError(Exception):
    """Raised when a message-filter regex is invalid."""


class _RegexEvaluationTimeoutError(Exception):
    """Raised when message-filter regex evaluation exceeds its budget."""


_REGEX_WORKER_PATH = Path(__file__).resolve().with_name("_loki_regex_worker.py")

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
    if reader is None or writer is None:  # pragma: no cover - worker always owns its pipes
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


def resolve_loki_url() -> str:
    """Resolve the Loki base URL from server-side configuration only, taking the
    value from the environment or falling back to the Docker-internal default.
    """
    return resolve_url(
        project_env_value("LOKI_URL", DEFAULT_LOKI_URL) or DEFAULT_LOKI_URL,
        port_env_var="LOKI_PORT",
    )


def reject_request_loki_url(loki_url: str | None) -> None:
    """Reject a caller-supplied Loki URL before any outbound work.

    Raises: HTTPException with status 422 when the caller supplies ``loki_url``.
    """
    if loki_url is not None:
        raise HTTPException(status_code=422, detail=_LOKI_URL_OVERRIDE_ERROR)


# --- Pydantic Models ---


class LogEntry(BaseModel):
    """Represents a normalized log record carrying correlation metadata
    extracted from the payload.
    """

    timestamp: str
    level: LogLevel
    message: str
    metadata: dict[str, str]


class LogQueryResult(BaseModel):
    """Contains query results from Loki: the parsed entries plus ``has_more``,
    which says whether additional entries may exist beyond the returned limit.
    """

    entries: list[LogEntry]
    has_more: bool
    next_cursor: str | None = None


class LokiConnectionStatus(BaseModel):
    """Describes Loki connectivity status, including the error message when the
    connection check fails and the Loki version string when available.
    """

    connected: bool
    error: str | None = None
    version: str | None = None


class LogLabelsResponse(BaseModel):
    """Available Loki label keys."""

    labels: list[str]


# --- Helper Functions ---


def build_log_query(
    run_id: str | None = None,
    asset_key: str | None = None,
    job: str | None = None,
    partition_key: str | None = None,
    check_name: str | None = None,
    level: LogLevel | None = None,
    service: str | None = None,
) -> str:
    """Build a LogQL query with optional filters for run ID, asset key, job,
    partition key, check name, level, and service.
    """
    label_matchers = []
    line_filters = []
    json_filters = []

    # Service filter - required by Loki
    if service:
        label_matchers.append(f'container=~".*{service}.*"')
    else:
        label_matchers.append('container=~".+"')

    # Dagster's container logs include the execution run ID in their rendered
    # message, whereas application logs may expose it as a JSON field.  Filter
    # the raw line first so both log formats remain queryable.
    if run_id:
        line_filters.append(f'|= "{run_id}"')
    if asset_key:
        json_filters.append(f'asset_key="{asset_key}"')
    if job:
        json_filters.append(f'job_name="{job}"')
    if partition_key:
        json_filters.append(f'partition_key="{partition_key}"')
    if check_name:
        json_filters.append(f'check_name="{check_name}"')
    if level:
        json_filters.append(f'level="{level}"')

    label_selector = ", ".join(label_matchers)
    line_pipeline = " " + " ".join(line_filters) if line_filters else ""
    json_pipeline = " | json | " + " | ".join(json_filters) if json_filters else " | json"

    return "{" + label_selector + "}" + line_pipeline + json_pipeline


def parse_loki_response(response: dict[str, Any]) -> list[LogEntry]:
    """Parse a Loki query API response payload into log entries sorted by
    timestamp descending.
    """
    entries = []

    for stream in response.get("data", {}).get("result", []):
        stream_labels = stream.get("stream", {})
        for timestamp_ns, line in stream.get("values", []):
            try:
                parsed = json.loads(line)
                function_name = parsed.get("function") or parsed.get("fn")
                entries.append(
                    LogEntry(
                        timestamp=datetime.fromtimestamp(
                            int(timestamp_ns) / 1_000_000_000
                        ).isoformat(),
                        level=parsed.get("level", "info"),
                        message=parsed.get("msg") or parsed.get("message") or line,
                        metadata={
                            k: v
                            for k, v in {
                                "run_id": parsed.get("run_id"),
                                "asset_key": parsed.get("asset_key"),
                                "job_name": parsed.get("job_name"),
                                "partition_key": parsed.get("partition_key"),
                                "check_name": parsed.get("check_name"),
                                "service": parsed.get("service"),
                                "module": parsed.get("module"),
                                "function": function_name,
                                "fn": function_name,
                                "line": str(parsed.get("line")) if parsed.get("line") else None,
                                "trace_id": parsed.get("trace_id")
                                or parsed.get("phlo.metadata.trace_id")
                                or parsed.get("phlo_trace_id"),
                                "span_id": parsed.get("span_id")
                                or parsed.get("phlo.metadata.span_id")
                                or parsed.get("phlo_span_id"),
                                "trace_flags": parsed.get("trace_flags")
                                or parsed.get("phlo.metadata.trace_flags"),
                                "durationMs": str(parsed.get("durationMs"))
                                if parsed.get("durationMs")
                                else None,
                            }.items()
                            if v
                        },
                    )
                )
            except Exception:
                # Non-JSON log line
                entries.append(
                    LogEntry(
                        timestamp=datetime.fromtimestamp(
                            int(timestamp_ns) / 1_000_000_000
                        ).isoformat(),
                        level="info",
                        message=line,
                        metadata=stream_labels,
                    )
                )

    # Sort by timestamp descending
    entries.sort(key=lambda e: e.timestamp, reverse=True)
    return entries


# --- Internal query helpers (no request-controlled destination) ---


async def fetch_connection_status() -> LokiConnectionStatus:
    """Check whether the configured Loki endpoint is reachable, returning the
    connection state and Loki version information.
    """
    try:
        url = resolve_loki_url()
        async with backend_client() as client:
            response = await client.get(f"{url}/ready", timeout=5.0)
            response.raise_for_status()
            if response.status_code != 200:
                logger.warning(
                    "Loki readiness check returned unexpected status", status=response.status_code
                )
                raise BadGatewayError("Loki returned an error response.")

            try:
                build_response = await client.get(
                    f"{url}/loki/api/v1/status/buildinfo", timeout=5.0
                )
                version = (
                    build_response.json().get("version", "unknown")
                    if build_response.status_code == 200
                    else "unknown"
                )
            except Exception:
                version = "unknown"

            return LokiConnectionStatus(connected=True, version=version)
    except httpx.HTTPStatusError as exc:
        logger.exception("Loki readiness check failed")
        raise BadGatewayError("Loki returned an error response.") from exc
    except PhloApiError:
        raise
    except Exception as exc:
        logger.exception("Loki connection check failed")
        raise BackendUnavailableError("Loki backend is unavailable.") from exc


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
) -> LogQueryResult:
    """Query the configured Loki endpoint with correlation filters, returning a
    result with entries and a has_more flag.

    Raises: BadInputError for unparsable start/end timestamps, BadGatewayError
    when Loki answers with an error or unreadable response, and
    BackendUnavailableError when Loki cannot be reached.
    """
    try:
        url = resolve_loki_url()
    except Exception as exc:
        raise BackendUnavailableError("Loki endpoint is not configured.") from exc

    try:
        start_ns = int(
            datetime.fromisoformat(start.replace("Z", "+00:00")).timestamp() * 1_000_000_000
        )
        end_ns = int(datetime.fromisoformat(end.replace("Z", "+00:00")).timestamp() * 1_000_000_000)
    except ValueError as exc:
        raise BadInputError("Invalid start or end timestamp.") from exc

    query = build_log_query(run_id, asset_key, job, partition_key, check_name, level, service)

    try:
        async with backend_client() as client:
            response = await client.get(
                f"{url}/loki/api/v1/query_range",
                params={
                    "query": query,
                    "start": str(start_ns),
                    "end": str(end_ns),
                    "limit": str(limit),
                    "direction": "backward",
                },
                timeout=10.0,
            )
            response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        logger.exception("Failed to query logs")
        raise BadGatewayError("Loki returned an error response.") from exc
    except Exception as exc:
        logger.exception("Failed to query logs")
        raise BackendUnavailableError("Loki backend is unavailable.") from exc

    try:
        result = response.json()
    except ValueError as exc:
        logger.exception("Failed to decode Loki response")
        raise BadGatewayError("Loki returned an unreadable response.") from exc

    try:
        entries = parse_loki_response(result)
    except Exception as exc:
        logger.exception("Failed to parse Loki response")
        raise BadGatewayError("Loki returned an unreadable response.") from exc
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
) -> LogQueryResult:
    """Query configured Loki for logs belonging to a Dagster run, returning
    paginated entries. Applies optional case-insensitive and regular-expression
    message filters after fetching.

    Raises: HTTPException with status 400 for an over-long or invalid regex,
    and 422 when regex evaluation exceeds its time budget.
    """
    if regex is not None and len(regex) > MAX_REGEX_PATTERN_LENGTH:
        raise HTTPException(status_code=400, detail=_INVALID_REGEX_ERROR)

    try:
        end = datetime.fromisoformat(until.replace("Z", "+00:00")) if until else datetime.now()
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
) -> LogQueryResult:
    """Query configured Loki for logs belonging to an asset over a lookback
    window ending now.
    """
    end = datetime.now()
    start = end - timedelta(hours=hours_back)

    return await fetch_log_entries(
        start=start.isoformat(),
        end=end.isoformat(),
        asset_key=asset_key,
        partition_key=partition_key,
        level=level,
        limit=limit,
    )


async def fetch_log_labels() -> LogLabelsResponse:
    """Fetch available label keys from the configured Loki endpoint.

    Raises: BadGatewayError when Loki answers with an error, and
    BackendUnavailableError when Loki cannot be reached.
    """
    try:
        url = resolve_loki_url()
    except Exception as exc:
        raise BackendUnavailableError("Loki endpoint is not configured.") from exc

    try:
        async with backend_client() as client:
            response = await client.get(f"{url}/loki/api/v1/labels", timeout=5.0)
            response.raise_for_status()
            result = response.json()
    except httpx.HTTPStatusError as exc:
        logger.exception("Failed to fetch Loki labels")
        raise BadGatewayError("Loki returned an error response.") from exc
    except Exception as exc:
        logger.exception("Failed to fetch Loki labels")
        raise BackendUnavailableError("Loki backend is unavailable.") from exc

    labels = result.get("data", []) if isinstance(result, dict) else []
    return LogLabelsResponse(labels=[str(label) for label in labels])


# --- API Endpoints ---


@router.get("/connection", response_model=LokiConnectionStatus)
async def check_connection(loki_url: str | None = None) -> LokiConnectionStatus:
    """Check whether Loki is reachable.

    Raises: HTTPException with status 422 when a ``loki_url`` query parameter is
    supplied; it is never honored and exists only for explicit request
    compatibility.
    """
    reject_request_loki_url(loki_url)
    return await fetch_connection_status()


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
    loki_url: str | None = None,
) -> LogQueryResult:
    """Query logs with correlation filters.

    Executes a LogQL query against Loki with optional filters for run_id,
    asset_key, job, partition_key, check_name, level, and service, returning a
    result with entries and a has_more flag.

    Raises: HTTPException with status 422 when a ``loki_url`` query parameter is
    supplied; it is never honored and exists only for explicit request
    compatibility.
    """
    reject_request_loki_url(loki_url)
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
    loki_url: str | None = None,
) -> LogQueryResult:
    """Query logs for a Dagster run, returning the paginated result.

    Raises: HTTPException with status 422 when a ``loki_url`` query parameter is
    supplied; it is never honored and exists only for explicit request
    compatibility.
    """
    reject_request_loki_url(loki_url)
    return await fetch_run_log_entries(
        run_id=run_id,
        level=level,
        limit=limit,
        query=query,
        regex=regex,
        since=since,
        until=until,
        cursor=cursor,
    )


@router.get("/runs/{run_id}/stream")
async def stream_run_logs(
    run_id: str,
    timeout_seconds: int = Query(default=30, ge=1, le=120),
    interval_seconds: float = Query(default=2.0, ge=0.25, le=10.0),
    limit: int = Query(default=200, le=2000),
    loki_url: str | None = None,
) -> StreamingResponse:
    """Stream bounded Server-Sent Events for run logs.

    Raises: HTTPException with status 422 when ``loki_url`` is supplied.
    Initial backend failures use HTTP status; later failures use SSE because
    headers have already been sent.
    """
    reject_request_loki_url(loki_url)
    first_result = await fetch_run_log_entries(run_id=run_id, limit=limit)

    async def events():  # noqa: ANN202
        """Yield log events until the deadline, then a done event."""
        deadline = datetime.now() + timedelta(seconds=timeout_seconds)
        # Polling re-queries Loki from scratch each interval and Loki offers no
        # cursor, so entries are deduped by content identity (timestamp, level,
        # message) to emit each record exactly once per stream.
        seen: set[str] = set()
        result = first_result
        while datetime.now() < deadline:
            for entry in result.entries:
                entry_id = f"{entry.timestamp}:{entry.level}:{entry.message}"
                if entry_id in seen:
                    continue
                seen.add(entry_id)
                yield f"event: log\ndata: {entry.model_dump_json()}\n\n"
            await asyncio.sleep(interval_seconds)
            if datetime.now() < deadline:
                try:
                    result = await fetch_run_log_entries(run_id=run_id, limit=limit)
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
    loki_url: str | None = None,
) -> LogQueryResult:
    """Query logs for an asset over a lookback window ending now.

    Raises: HTTPException with status 422 when a ``loki_url`` query parameter is
    supplied; it is never honored and exists only for explicit request
    compatibility.
    """
    reject_request_loki_url(loki_url)
    return await fetch_asset_log_entries(
        asset_key=asset_key,
        partition_key=partition_key,
        level=level,
        hours_back=hours_back,
        limit=limit,
    )


@router.get("/labels", response_model=LogLabelsResponse)
async def get_log_labels(loki_url: str | None = None) -> LogLabelsResponse:
    """Get available Loki label keys.

    Raises: HTTPException with status 422 when ``loki_url`` is supplied; it is
    never honored and exists only for explicit request compatibility.
    """
    reject_request_loki_url(loki_url)
    return await fetch_log_labels()
