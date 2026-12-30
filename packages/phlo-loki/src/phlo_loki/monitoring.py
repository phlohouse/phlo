"""Loki as a monitoring source: a link to its logs and LogQL-backed log reading.

The Loki address is server-side configuration only (``LOKI_URL``, else the
service's address on the project network). A caller never supplies it.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import httpx
from phlo.capabilities import (
    LogQuery,
    LogRecord,
    LogStoreResponseError,
    LogStoreStatus,
    LogStoreUnavailableError,
    MonitoringSourceSpec,
    ServiceWebAddress,
)
from phlo.config.env import project_env_value
from phlo.config.network import resolve_url
from phlo.plugins import PluginMetadata, ResourceProviderPlugin

if TYPE_CHECKING:
    from phlo.capabilities.interfaces import DashboardLink

DEFAULT_LOKI_URL = "http://loki:3100"
_WEB = ServiceWebAddress(service="loki", public_url_env="LOKI_PUBLIC_URL", port_env="LOKI_PORT")
_LOGS_PATH_ENV = "LOKI_LOGS_PATH"
_METADATA_FIELDS = (
    "run_id",
    "asset_key",
    "job_name",
    "partition_key",
    "check_name",
    "service",
    "module",
)


class LokiMonitoringSource:
    """A link to Loki's logs, and the logs it has collected."""

    def dashboard_links(self) -> list[DashboardLink]:
        """Loki has no dashboards."""
        return []

    def logs_query_link(self, service: str | None = None) -> str | None:
        """Return a link to the service's logs."""
        return _WEB.url(_WEB.setting(_LOGS_PATH_ENV) or "/logs", service=service)

    def metrics_query_link(self, metric: str | None = None) -> str | None:
        """Loki holds no metrics."""
        return None

    def log_store_status(self) -> LogStoreStatus:
        """Report whether Loki is ready, and its version when it says."""
        url = resolve_loki_url()
        _get(f"{url}/ready", timeout=5.0)
        try:
            version = _get(f"{url}/loki/api/v1/status/buildinfo", timeout=5.0).json().get("version")
        except (LogStoreUnavailableError, LogStoreResponseError, ValueError, AttributeError):
            version = None
        return LogStoreStatus(connected=True, version=str(version) if version else "unknown")

    def read_logs(self, query: LogQuery) -> list[LogRecord]:
        """Return the matching log records, newest first."""
        response = _get(
            f"{resolve_loki_url()}/loki/api/v1/query_range",
            params={
                "query": build_log_query(query),
                "start": str(int(query.start.timestamp() * 1_000_000_000)),
                "end": str(int(query.end.timestamp() * 1_000_000_000)),
                "limit": str(query.limit),
                "direction": "backward",
            },
            timeout=10.0,
        )
        try:
            return parse_loki_response(response.json())
        except Exception as exc:
            raise LogStoreResponseError("Loki returned an unreadable response.") from exc

    def log_labels(self) -> list[str]:
        """Return Loki's label keys."""
        response = _get(f"{resolve_loki_url()}/loki/api/v1/labels", timeout=5.0)
        try:
            payload = response.json()
        except ValueError as exc:
            raise LogStoreResponseError("Loki returned an unreadable response.") from exc
        labels = payload.get("data", []) if isinstance(payload, dict) else []
        return [str(label) for label in labels]


class LokiResourceProvider(ResourceProviderPlugin):
    """Expose Loki as a monitoring source."""

    @property
    def metadata(self) -> PluginMetadata:
        """Return the Loki provider metadata."""
        return PluginMetadata(
            name="loki",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Loki log links and log reading",
            tags=["observability", "logs"],
        )

    def get_resources(self) -> list:
        """Report no standalone resources."""
        return []

    def get_monitoring_sources(self) -> list[MonitoringSourceSpec]:
        """Return Loki as a monitoring source."""
        return [
            MonitoringSourceSpec(
                name="loki",
                provider=LokiMonitoringSource(),
                metadata={"links": ["logs"], "logs": True},
            )
        ]


def resolve_loki_url() -> str:
    """Resolve the Loki base URL from server-side configuration only."""
    try:
        return resolve_url(
            project_env_value("LOKI_URL", DEFAULT_LOKI_URL) or DEFAULT_LOKI_URL,
            port_env_var="LOKI_PORT",
        )
    except Exception as exc:
        raise LogStoreUnavailableError("Loki endpoint is not configured.") from exc


def build_log_query(query: LogQuery) -> str:
    """Build the LogQL statement for ``query``."""
    # Loki requires at least one label matcher.
    service = _logql_string(query.service) if query.service else None
    selector = f'container=~".*{service}.*"' if service else 'container=~".+"'

    # Orchestrator container logs carry the run id in the rendered message,
    # application logs as a JSON field. Filter the raw line so both match.
    line_filter = f' |= "{_logql_string(query.run_id)}"' if query.run_id else ""
    json_filters = [
        f'{field}="{_logql_string(value)}"'
        for field, value in (
            ("asset_key", query.asset_key),
            ("job_name", query.job_name),
            ("partition_key", query.partition_key),
            ("check_name", query.check_name),
            ("level", query.level),
        )
        if value
    ]
    json_pipeline = " | json" + "".join(f" | {item}" for item in json_filters)
    return "{" + selector + "}" + line_filter + json_pipeline


def parse_loki_response(response: dict[str, Any]) -> list[LogRecord]:
    """Parse a Loki query payload into log records, newest first."""
    records: list[LogRecord] = []
    for stream in response.get("data", {}).get("result", []):
        stream_labels = {str(k): str(v) for k, v in stream.get("stream", {}).items()}
        for timestamp_ns, line in stream.get("values", []):
            # Local wall-clock time without an offset, as the log views have always shown it.
            moment = datetime.fromtimestamp(int(timestamp_ns) / 1_000_000_000, tz=UTC)
            timestamp = moment.astimezone().replace(tzinfo=None).isoformat()
            records.append(_record(timestamp, line, stream_labels))
    records.sort(key=lambda record: record.timestamp, reverse=True)
    return records


def _record(timestamp: str, line: str, stream_labels: dict[str, str]) -> LogRecord:
    try:
        parsed = json.loads(line)
    except ValueError:
        parsed = None
    if not isinstance(parsed, dict):
        return LogRecord(timestamp=timestamp, level="info", message=line, metadata=stream_labels)
    function_name = parsed.get("function") or parsed.get("fn")
    candidates: dict[str, Any] = {field: parsed.get(field) for field in _METADATA_FIELDS}
    candidates.update(
        {
            "function": function_name,
            "fn": function_name,
            "line": parsed.get("line"),
            "trace_id": parsed.get("trace_id")
            or parsed.get("phlo.metadata.trace_id")
            or parsed.get("phlo_trace_id"),
            "span_id": parsed.get("span_id")
            or parsed.get("phlo.metadata.span_id")
            or parsed.get("phlo_span_id"),
            "trace_flags": parsed.get("trace_flags") or parsed.get("phlo.metadata.trace_flags"),
            "durationMs": parsed.get("durationMs"),
        }
    )
    return LogRecord(
        timestamp=timestamp,
        level=str(parsed.get("level", "info")),
        message=str(parsed.get("msg") or parsed.get("message") or line),
        metadata={key: str(value) for key, value in candidates.items() if value},
    )


def _logql_string(value: str | None) -> str:
    return (value or "").replace("\\", "\\\\").replace('"', '\\"')


def _get(url: str, *, timeout: float, params: dict[str, str] | None = None) -> httpx.Response:
    try:
        response = httpx.get(url, params=params, timeout=timeout)
    except httpx.HTTPError as exc:
        raise LogStoreUnavailableError("Loki could not be reached.") from exc
    if response.status_code >= 400:
        raise LogStoreResponseError(f"Loki answered {response.status_code}.")
    return response
