"""ClickStack as a monitoring source: links into its UI and its collected logs.

Links point at the ClickStack UI on its published port. Logs are read from
the OpenTelemetry log table over ClickStack's HTTP query endpoint, with the
read-only account the project generated.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import requests
from phlo.capabilities import (
    LogQuery,
    LogRecord,
    LogStoreResponseError,
    LogStoreStatus,
    LogStoreUnavailableError,
    MonitoringSourceSpec,
    ServiceWebAddress,
)
from phlo.capabilities.interfaces import DashboardLink

from phlo_clickstack.observability_backend import (
    _escape_clickhouse_string,
    clickstack_query_auth,
    clickstack_query_url,
)

if TYPE_CHECKING:
    from datetime import datetime

_WEB = ServiceWebAddress(
    service="clickstack",
    public_url_env="CLICKSTACK_PUBLIC_URL",
    port_env="CLICKSTACK_PORT",
)
_DASHBOARDS_PATH_ENV = "CLICKSTACK_DASHBOARDS_PATH"
_LOGS_PATH_ENV = "CLICKSTACK_LOGS_PATH"
_METRICS_PATH_ENV = "CLICKSTACK_METRICS_PATH"
_QUERY_TIMEOUT_SECONDS = 10
_MAX_LOG_ROWS = 5000
# Attribute names a correlation value can arrive under: the structured log
# field itself, or the same field under phlo's telemetry prefix.
_CORRELATION_PREFIXES = ("", "phlo.", "phlo.metadata.")
_LEVELS = {
    "debug": ("TRACE", "DEBUG"),
    "info": ("INFO",),
    "warn": ("WARN", "WARNING"),
    "error": ("ERROR", "FATAL", "CRITICAL"),
}
_METADATA_KEYS = (
    "run_id",
    "asset_key",
    "job_name",
    "partition_key",
    "check_name",
    "module",
    "function",
    "line",
)


class ClickStackMonitoringSource:
    """Links into ClickStack and the logs it has collected."""

    def dashboard_links(self) -> list[DashboardLink]:
        """Return the link to the ClickStack UI."""
        url = _WEB.url(_WEB.setting(_DASHBOARDS_PATH_ENV) or "/")
        if url is None:
            return []
        return [DashboardLink(title="ClickStack", url=url, category="overview")]

    def logs_query_link(self, service: str | None = None) -> str | None:
        """Return a link to the service's logs in the ClickStack UI."""
        return _WEB.url(_WEB.setting(_LOGS_PATH_ENV) or "/", service=service)

    def metrics_query_link(self, metric: str | None = None) -> str | None:
        """Return a link to the metric in the ClickStack UI."""
        return _WEB.url(_WEB.setting(_METRICS_PATH_ENV) or "/", metric=metric)

    def log_store_status(self) -> LogStoreStatus:
        """Report whether ClickStack answers queries, and its version."""
        rows = _run_query("SELECT version() AS version FORMAT JSONEachRow")
        version = str(rows[0].get("version")) if rows else None
        return LogStoreStatus(connected=True, version=version)

    def read_logs(self, query: LogQuery) -> list[LogRecord]:
        """Return the matching log records, newest first."""
        return [_log_record(row) for row in _run_query(build_logs_query(query))]

    def log_labels(self) -> list[str]:
        """Return the attribute names logs can be filtered on."""
        rows = _run_query(
            "SELECT DISTINCT arrayJoin(mapKeys(LogAttributes)) AS label "
            "FROM default.otel_logs ORDER BY label LIMIT 500 FORMAT JSONEachRow"
        )
        return ["service", "level", *[str(row["label"]) for row in rows if row.get("label")]]


def build_logs_query(query: LogQuery) -> str:
    """Build the ClickHouse statement that reads ``query`` from the log table."""
    clauses = [
        f"Timestamp >= {_timestamp_literal(query.start)}",
        f"Timestamp <= {_timestamp_literal(query.end)}",
    ]
    if query.run_id:
        # Orchestrator output carries the run id in the rendered line only.
        literal = _literal(query.run_id)
        clauses.append(
            f"({_attribute_matches('run_id', query.run_id)} OR position(Body, {literal}) > 0)"
        )
    for key, value in (
        ("asset_key", query.asset_key),
        ("job_name", query.job_name),
        ("partition_key", query.partition_key),
        ("check_name", query.check_name),
    ):
        if value:
            clauses.append(f"({_attribute_matches(key, value)})")
    if query.service:
        clauses.append(f"positionCaseInsensitive(ServiceName, {_literal(query.service)}) > 0")
    if query.level:
        severities = ", ".join(_literal(name) for name in _LEVELS.get(query.level, ()))
        if severities:
            clauses.append(f"upper(SeverityText) IN ({severities})")
    limit = min(max(query.limit, 1), _MAX_LOG_ROWS)
    return (
        "SELECT formatDateTime(Timestamp, '%Y-%m-%dT%H:%i:%S.%f', 'UTC') AS timestamp, "
        "SeverityText AS severity, Body AS body, ServiceName AS service, "
        "TraceId AS trace_id, SpanId AS span_id, LogAttributes AS attributes "
        "FROM default.otel_logs "
        f"WHERE {' AND '.join(clauses)} "
        f"ORDER BY Timestamp DESC LIMIT {limit} FORMAT JSONEachRow"
    )


def build_clickstack_monitoring_spec() -> MonitoringSourceSpec:
    """Build the ClickStack monitoring source spec."""
    return MonitoringSourceSpec(
        name="clickstack",
        provider=ClickStackMonitoringSource(),
        metadata={"links": ["dashboards", "logs", "metrics"], "logs": True},
    )


def _attribute_matches(key: str, value: str) -> str:
    literal = _literal(value)
    return " OR ".join(
        f"LogAttributes[{_literal(prefix + key)}] = {literal}" for prefix in _CORRELATION_PREFIXES
    )


def _literal(value: str) -> str:
    return f"'{_escape_clickhouse_string(value)}'"


def _timestamp_literal(moment: datetime) -> str:
    return f"fromUnixTimestamp64Micro({int(moment.timestamp() * 1_000_000)})"


def _run_query(sql: str) -> list[dict[str, object]]:
    try:
        response = requests.post(
            clickstack_query_url(),
            data=sql.encode("utf-8"),
            auth=clickstack_query_auth(),
            timeout=_QUERY_TIMEOUT_SECONDS,
        )
    except requests.RequestException as exc:
        raise LogStoreUnavailableError("ClickStack could not be reached.") from exc
    if response.status_code >= 400:
        raise LogStoreResponseError(f"ClickStack answered {response.status_code}.")
    try:
        return [json.loads(line) for line in response.text.splitlines() if line.strip()]
    except ValueError as exc:
        raise LogStoreResponseError("ClickStack returned an unreadable reply.") from exc


def _log_record(row: dict[str, object]) -> LogRecord:
    raw_attributes = row.get("attributes")
    attributes: dict[str, object] = (
        {str(key): value for key, value in raw_attributes.items()}
        if isinstance(raw_attributes, dict)
        else {}
    )
    metadata: dict[str, str] = {}
    for key in _METADATA_KEYS:
        for prefix in _CORRELATION_PREFIXES:
            value = attributes.get(prefix + key)
            if value not in (None, ""):
                metadata[key] = str(value)
                break
    for key in ("service", "trace_id", "span_id"):
        value = row.get(key)
        if value not in (None, ""):
            metadata[key] = str(value)
    return LogRecord(
        timestamp=str(row.get("timestamp", "")),
        level=_level(str(row.get("severity", ""))),
        message=str(row.get("body", "")),
        metadata=metadata,
    )


def _level(severity: str) -> str:
    upper = severity.upper()
    for level, names in _LEVELS.items():
        if upper in names:
            return level
    return "info"
