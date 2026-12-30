"""Structured logging configuration for phlo.

This module provides centralized logging infrastructure with structured output
via structlog. It configures both standard library logging and structlog for
consistent, queryable log output across the framework.

Key Features:
    - Structured JSON logging for production environments
    - Human-readable console output for development
    - Automatic sensitive data redaction (passwords, tokens, secrets)
    - Correlation context propagation (trace IDs, run IDs, asset keys)
    - Hook-based log routing for centralized log aggregation
    - Configurable log levels, formats, and output destinations

Main Components:
    - :class:`LoggingSettings`: Configuration dataclass for logging
    - :func:`setup_logging`: Initialize logging with custom configuration
    - :func:`get_logger`: Get a configured structlog logger instance
    - :func:`bind_context`: Add context fields to current scope
    - :func:`clear_context`: Remove all context fields
    - :func:`suppress_log_routing`: Temporarily disable hook bus routing
    - :class:`LogRouterHandler`: Routes log records to hook bus

Configuration:
    Logging is configured through the :class:`~phlo.config.settings.Settings`
    class with the following options:
    - ``phlo_log_level``: Console and log-file level (DEBUG, INFO, WARNING, ERROR)
    - ``phlo_log_export_level``: Lowest level sent to log destinations
      (OpenTelemetry) when lower than ``phlo_log_level``; set by a telemetry
      service for its clients
    - ``phlo_log_format``: Output format (auto, json, console)
    - ``phlo_log_router_enabled``: Enable routing to hook bus
    - ``phlo_log_service_name``: Default service name in logs
    - ``phlo_log_file_template``: Optional file output path

Sensitive Data Redaction:
    The logging system automatically redacts sensitive fields including:
    - password, token, secret, authorization, api_key, apikey
    - credential, cookie, bearer

    Values are replaced with ``<redacted>`` before output.

Correlation Context:
    The system maintains correlation fields for distributed tracing:
    - request_id: HTTP request identifier
    - trace_id, span_id: OpenTelemetry trace context
    - run_id: Dagster run identifier
    - asset_key: Dagster asset key
    - job_name, partition_key, check_name: Dagster metadata

Example:
    ```python
    from phlo.logging import get_logger, bind_context, clear_context

    # Get a logger
    logger = get_logger(__name__)

    # Log with structured fields
    logger.info("data_loaded", rows=1000, table="users", duration_ms=452)

    # Bind context for multiple log entries
    bind_context(trace_id="abc-123", run_id="run-456")
    logger.info("processing_started")
    logger.info("processing_completed", records=100)
    clear_context()
    ```

See Also:
    - :mod:`phlo.config.settings`: Logging configuration settings
    - :mod:`phlo.hooks.events.LogEvent`: Log event for hook routing
    - structlog documentation: https://www.structlog.org/

"""

from __future__ import annotations

import logging
import sys
import traceback
from collections.abc import Mapping, MutableMapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import structlog

from phlo.config.process import get_process_settings
from phlo.config.settings import get_settings
from phlo.exceptions import redact_sensitive_text
from phlo.hooks.events import HookCorrelation, LogEvent
from phlo.logging_context import (
    _ROUTER_ACTIVE,
    _redact_sensitive_processor,
    redact_sensitive_fields,
)
from phlo.logging_context import log_event as log_event
from phlo.logging_context import suppress_log_routing as suppress_log_routing

if TYPE_CHECKING:
    from io import TextIOWrapper

_STANDARD_LOG_RECORD_FIELDS = set(
    logging.LogRecord(
        name="", level=0, pathname="", lineno=0, msg="", args=(), exc_info=None
    ).__dict__.keys()
)
_CORRELATION_FIELDS = (
    "request_id",
    "trace_id",
    "span_id",
    "trace_flags",
    "project_id",
    "run_id",
    "attempt",
    "asset_key",
    "job_name",
    "partition_key",
    "check_name",
)
_LOGGING_CONFIGURED = False
_STREAM_METADATA_FIELDS = {
    "timestamp",
    "logger",
    "level",
    "service",
    "environment",
}


@dataclass(frozen=True)
class LoggingSettings:
    """Configuration values for logging initialization."""

    level: str = "INFO"
    export_level: str | None = None
    log_format: str = "auto"
    router_enabled: bool = True
    service_name: str = "phlo"
    log_file_template: str | None = None
    environment: str = "dev"

    @classmethod
    def from_settings(cls) -> LoggingSettings:
        """Build logging settings resolved from global application settings."""
        settings = get_settings()
        return cls(
            level=settings.phlo_log_level,
            export_level=settings.phlo_log_export_level,
            log_format=settings.phlo_log_format,
            router_enabled=settings.phlo_log_router_enabled,
            service_name=settings.phlo_log_service_name,
            log_file_template=settings.phlo_log_file_template,
            environment=settings.phlo_environment,
        )


# Configuration runs once per process; force=True re-runs it, first detaching
# handlers this module attached previously so they are not duplicated.
def setup_logging(settings: LoggingSettings | None = None, *, force: bool = False) -> None:
    """Configure structlog + stdlib logging with configurable output and routing."""
    global _LOGGING_CONFIGURED
    if _LOGGING_CONFIGURED and not force:
        return

    resolved = settings or LoggingSettings.from_settings()
    level = _coerce_log_level(resolved.level)
    # Log destinations (OpenTelemetry) receive records from the export level
    # even when the console shows only warnings.
    export_level = (
        min(level, _coerce_log_level(resolved.export_level))
        if resolved.export_level and resolved.router_enabled
        else level
    )
    log_format = resolved.log_format.lower()
    service_name = resolved.service_name
    environment_name = resolved.environment

    def add_service(
        _: Any, __: str, event_dict: MutableMapping[str, Any]
    ) -> MutableMapping[str, Any]:
        """Attach default service metadata to each structured log event."""
        event_dict.setdefault("service", service_name)
        return event_dict

    def add_environment(
        _: Any, __: str, event_dict: MutableMapping[str, Any]
    ) -> MutableMapping[str, Any]:
        """Attach runtime environment metadata to each structured log event."""
        event_dict.setdefault("environment", environment_name)
        return event_dict

    processors = [
        # Drop events the stdlib logger would drop anyway before any work:
        # most debug and info events are below the level, and redacting and
        # timestamping them first cost more than the events that are kept.
        structlog.stdlib.filter_by_level,
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_logger_name,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True, key="timestamp"),
        add_service,
        add_environment,
        _redact_sensitive_processor,
        structlog.stdlib.PositionalArgumentsFormatter(),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
    ]

    structlog.configure(
        processors=processors,
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    file_renderer = structlog.processors.JSONRenderer()

    foreign_pre_chain = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_logger_name,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True, key="timestamp"),
        add_service,
        add_environment,
        _redact_sensitive_processor,
    ]

    file_formatter = structlog.stdlib.ProcessorFormatter(
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            file_renderer,
        ],
        foreign_pre_chain=foreign_pre_chain,
    )

    root = logging.getLogger()
    root.setLevel(export_level)
    _remove_phlo_handlers(root)

    if log_format in {"console", "json"}:
        if log_format == "console":
            stream_renderer = PhloConsoleRenderer()
        else:
            stream_renderer = structlog.processors.JSONRenderer()
        stream_formatter = structlog.stdlib.ProcessorFormatter(
            processors=[
                structlog.stdlib.ProcessorFormatter.remove_processors_meta,
                stream_renderer,
            ],
            foreign_pre_chain=foreign_pre_chain,
        )
        stream_handler = logging.StreamHandler(sys.stderr)
        stream_handler.setLevel(level)
        stream_handler.setFormatter(stream_formatter)
        _mark_phlo_handler(stream_handler)
        root.addHandler(stream_handler)

    if resolved.log_file_template:
        file_handler = _build_file_handler(resolved.log_file_template, file_formatter)
        if file_handler is not None:
            file_handler.setLevel(level)
            _mark_phlo_handler(file_handler)
            root.addHandler(file_handler)

    if resolved.router_enabled:
        router_handler = LogRouterHandler(
            service_name=service_name, level=export_level, observe_level=level
        )
        _mark_phlo_handler(router_handler)
        # Route the original record before framework handlers can format and
        # mutate its structured ``msg`` payload (Dagster does this in workers).
        root.handlers.insert(0, router_handler)

    logging.captureWarnings(True)
    _LOGGING_CONFIGURED = True


def get_logger(
    name: str | None = None, *, service: str | None = None
) -> structlog.stdlib.BoundLogger:
    """Return a structlog logger, configuring logging on first use."""
    if not _LOGGING_CONFIGURED:
        setup_logging()
    logger = structlog.get_logger(name)
    if service:
        return logger.bind(service=service)
    return logger


def bind_context(**fields: Any) -> None:
    """Bind fields to the current contextvars scope for structured logging."""
    structlog.contextvars.bind_contextvars(**fields)
    from phlo import telemetry

    telemetry.bind_logging_context(**fields)


def clear_context() -> None:
    """Clear all structlog contextvars fields for the current scope."""
    structlog.contextvars.clear_contextvars()
    from phlo import telemetry

    telemetry.clear_logging_context()


def get_bound_correlation_context() -> HookCorrelation:
    """Return current correlation, including a valid optional OTel context.

    OTel remains an optional projection: importing it or reading an invalid
    non-recording span must not change normal phlo logging or hook delivery.
    """
    from phlo import telemetry

    observed = telemetry.logging_correlation()
    values: dict[str, Any] = {
        "job_name" if key == "job_id" else key: value
        for key, value in observed.items()
        if ("job_name" if key == "job_id" else key) in _CORRELATION_FIELDS
    }
    for field in _CORRELATION_FIELDS:
        value = _coerce_optional_string(structlog.contextvars.get_contextvars().get(field))
        if value is not None:
            values[field] = value
    _merge_active_otel_context(values)
    return HookCorrelation(**values)


def _merge_active_otel_context(values: dict[str, Any]) -> None:
    """Fill missing trace fields from an active, valid OTel span only."""
    try:
        from opentelemetry import trace

        context = trace.get_current_span().get_span_context()
        if not context.is_valid:
            return
        values.setdefault("trace_id", f"{context.trace_id:032x}")
        values.setdefault("span_id", f"{context.span_id:016x}")
        values.setdefault("trace_flags", f"{int(context.trace_flags):02x}")
    except Exception:  # noqa: BLE001 - OTel is an optional projection
        return


class LogRouterHandler(logging.Handler):
    """Route log records to the hook bus as LogEvent payloads."""

    def __init__(
        self,
        *,
        service_name: str,
        level: int = logging.NOTSET,
        observe_level: int | None = None,
    ) -> None:
        """Initialize a router handler for hook-bus log forwarding with the
        given default service name and minimum accepted level. Records below
        ``observe_level`` (default: ``level``) reach the hook bus's log
        destinations but are not emitted as phlo telemetry events.
        """
        super().__init__(level=level)
        self._service_name = service_name
        self._observe_level = level if observe_level is None else observe_level

    def handle(self, record: logging.LogRecord) -> bool:
        """Filter and emit ``record`` without holding the handler's lock.

        The lock only serialises writes to a stream, and this handler has none.
        Holding it while the hook bus runs would deadlock: the bus may discover
        plugins (taking the plugin registry's lock), while another thread that
        holds the registry's lock logs and waits for this handler's lock.
        """
        result = self.filter(record)
        if isinstance(result, logging.LogRecord):
            record = result
        if result:
            self.emit(record)
        return bool(result)

    def emit(self, record: logging.LogRecord) -> None:
        """Emit a log record to the hook bus as a structured log event, skipping
        records produced while routing is already active.
        """
        if _ROUTER_ACTIVE.get():
            return
        token = _ROUTER_ACTIVE.set(True)
        # Routing is marked active while emitting so log records produced by
        # hook-bus subscribers cannot re-enter this handler and recurse.
        try:
            event = _record_to_event(record, self._service_name)
            if event is None:
                return
            if record.levelno >= self._observe_level:
                _emit_observed_log(event)
            from phlo.hooks.bus import get_hook_bus

            get_hook_bus().emit(event)
        except Exception:
            self.handleError(record)
        finally:
            _ROUTER_ACTIVE.reset(token)


def _emit_observed_log(event: LogEvent) -> None:
    """Emit a routed log as a canonical phlo-observe event."""
    from phlo import telemetry

    correlation = {
        "request_id": event.correlation.request_id,
        "trace_id": event.correlation.trace_id,
        "span_id": event.correlation.span_id,
        "run_id": event.correlation.run_id,
        "asset_key": event.correlation.asset_key,
        "job_id": event.correlation.job_name,
        "partition_key": event.correlation.partition_key,
    }
    telemetry.emit(
        "application.log",
        category="application",
        delivery="telemetry",
        severity={"warning": "warn", "fatal": "critical"}.get(event.level, event.level),
        outcome="failure" if event.level in {"error", "critical", "fatal"} else None,
        attributes={
            "logger": event.logger,
            "level": event.level.upper(),
            "message": event.message,
            "service": event.service,
            **event.metadata,
        },
        correlation={key: value for key, value in correlation.items() if value is not None},
        tags=event.tags,
    )


class PhloConsoleRenderer:
    """Render concise, stable diagnostics for humans at the terminal."""

    def __call__(self, _: Any, __: str, event_dict: MutableMapping[str, Any]) -> str:
        """Render a structured event as one readable terminal line."""
        event = str(event_dict.pop("event", "")).strip()
        level = str(event_dict.pop("level", "info")).lower()
        event_dict.pop("timestamp", None)
        event_dict.pop("logger", None)
        event_dict.pop("service", None)
        event_dict.pop("environment", None)

        fields = [
            f"{key}={_format_console_value(value)}"
            for key, value in sorted(event_dict.items())
            if key not in _STREAM_METADATA_FIELDS and value is not None
        ]
        prefix = _format_console_level(level)
        if fields:
            return f"{prefix} {event} {' '.join(fields)}"
        return f"{prefix} {event}" if event else prefix


def _record_to_event(record: logging.LogRecord, default_service: str) -> LogEvent | None:
    """Convert a log record into a hook `LogEvent`, using ``default_service``
    when the record extras omit one. Returns `None` when no message is available.
    """
    message, extra = _extract_message_and_extra(record)
    if message is None:
        return None

    service = _pop_value(extra, "service") or default_service
    tags = _pop_tags(extra)
    if service:
        tags.setdefault("service", service)

    bound_correlation = get_bound_correlation_context()
    correlation_values: dict[str, Any] = {
        field: _pop_value(extra, field) or getattr(bound_correlation, field)
        for field in _CORRELATION_FIELDS
    }
    correlation = HookCorrelation(**correlation_values)
    metadata = _build_metadata(record, extra)
    for field in ("request_id", "trace_id", "span_id", "trace_flags"):
        value = getattr(correlation, field)
        if value is not None:
            metadata[field] = value

    return LogEvent(
        event_type="log.record",
        timestamp=datetime.fromtimestamp(record.created, tz=UTC),
        logger=record.name,
        level=record.levelname.lower(),
        message=message,
        service=service,
        run_id=correlation.run_id,
        asset_key=correlation.asset_key,
        job_name=correlation.job_name,
        partition_key=correlation.partition_key,
        check_name=correlation.check_name,
        metadata=metadata,
        tags=tags,
        correlation=correlation,
    )


def _extract_message_and_extra(
    record: logging.LogRecord,
) -> tuple[str | None, dict[str, Any]]:
    """Extract normalized message text and custom extra fields (everything not
    a standard log record attribute) from a log record.
    """
    extra = {
        key: value
        for key, value in record.__dict__.items()
        if key not in _STANDARD_LOG_RECORD_FIELDS and not key.startswith("_")
    }

    event_dict: dict[str, Any] | None = None
    if isinstance(record.msg, Mapping):
        event_dict = {str(key): value for key, value in record.msg.items()}
    elif (
        isinstance(record.msg, (list, tuple))
        and len(record.msg) == 1
        and isinstance(record.msg[0], Mapping)
    ):
        event_dict = {str(key): value for key, value in record.msg[0].items()}

    if event_dict:
        extra.update(event_dict)
        message = str(event_dict.pop("event", ""))
    else:
        message = record.getMessage()

    message = redact_sensitive_text(message.strip())
    if not message:
        return None, extra
    extra.pop("event", None)
    extra.pop("level", None)
    extra.pop("timestamp", None)
    extra.pop("logger", None)
    return message, extra


def _build_metadata(record: logging.LogRecord, extra: dict[str, Any]) -> dict[str, Any]:
    """Build metadata payload for a `LogEvent`: record extras merged with the
    record's source context (module, function, line, pathname, process).
    """
    metadata = {
        **extra,
        "module": record.module,
        "function": record.funcName,
        "line": record.lineno,
        "pathname": record.pathname,
        "process": record.process,
        "thread": record.thread,
    }
    if record.exc_info:
        metadata["exception"] = redact_sensitive_text(
            "".join(traceback.format_exception(*record.exc_info))
        )
    redact_sensitive_fields(metadata)
    return metadata


def _build_file_handler(
    template: str,
    formatter: logging.Formatter,
) -> logging.Handler | None:
    """Create a file handler from a template path, or return `None` when the
    template cannot be rendered.
    """
    path = _render_log_file_path(template)
    if path is None:
        return None
    if not Path(template).is_absolute() and not _is_project_root(_log_base_path()):
        # Outside a phlo project (`phlo --help` in a home folder, `phlo init`
        # before the project exists) a relative log path would litter the
        # current directory with `.phlo/logs`.
        return None
    handler = _CreateOnWriteFileHandler(path, encoding="utf-8", delay=True)
    handler.setFormatter(formatter)
    return handler


class _CreateOnWriteFileHandler(logging.FileHandler):
    """Create the log file and its folder only when a record is first written."""

    def _open(self) -> TextIOWrapper:
        Path(self.baseFilename).parent.mkdir(parents=True, exist_ok=True)
        return super()._open()


def _log_base_path() -> Path:
    project_root = get_process_settings().phlo_project_path
    return Path(project_root) if project_root else Path.cwd()


def _is_project_root(path: Path) -> bool:
    return (path / "phlo.yaml").is_file() or (path / ".phlo").is_dir()


def _render_log_file_path(template: str) -> Path | None:
    """Render an absolute log file path from a template with date/time
    placeholders. Returns `None` when the template contains an unknown
    placeholder; relative paths resolve against the project root. Nothing is
    created on disk until a record is written.
    """
    now = datetime.now(UTC)
    tokens = {
        "YMD": now.strftime("%Y%m%d"),
        "YM": now.strftime("%Y%m"),
        "Y": now.strftime("%Y"),
        "YYYY": now.strftime("%Y"),
        "M": now.strftime("%m"),
        "MM": now.strftime("%m"),
        "D": now.strftime("%d"),
        "DD": now.strftime("%d"),
        "H": now.strftime("%H"),
        "HM": now.strftime("%H%M"),
        "HMS": now.strftime("%H%M%S"),
        "DATE": now.strftime("%Y-%m-%d"),
        "TIMESTAMP": now.strftime("%Y%m%d%H%M%S"),
    }
    try:
        rendered = template.format(**tokens)
    except KeyError as exc:
        logging.getLogger(__name__).warning(
            "log_file_template_placeholder_unknown",
            extra={"placeholder": str(exc), "template": template},
        )
        return None
    path = Path(rendered)
    if not path.is_absolute():
        path = _log_base_path() / path
    return path


def _pop_tags(extra: dict[str, Any]) -> dict[str, str]:
    """Extract and remove the string-valued ``tags`` mapping from record extras,
    returning an empty dict when absent or not a mapping.
    """
    tags_value = extra.pop("tags", None)
    if isinstance(tags_value, Mapping):
        return {str(key): str(value) for key, value in tags_value.items()}
    return {}


def _pop_value(extra: dict[str, Any], key: str) -> str | None:
    """Remove a field from extras and return it stringified, or `None` when absent."""
    value = extra.pop(key, None)
    if value is None:
        return None
    return str(value)


def _format_console_level(level: str) -> str:
    """Return a compact terminal prefix for a log level."""
    match level:
        case "debug":
            return "debug"
        case "info":
            return "info"
        case "warning" | "warn":
            return "warn"
        case "error":
            return "error"
        case "critical":
            return "critical"
        case _:
            return level


def _format_console_value(value: Any) -> str:
    """Render a structured field value without JSON noise."""
    if isinstance(value, str):
        if not value:
            return '""'
        if any(char.isspace() for char in value):
            return repr(value)
        return value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, Mapping):
        inner = ", ".join(
            f"{key}: {_format_console_value(nested_value)}"
            for key, nested_value in sorted(value.items())
        )
        return f"{{{inner}}}"
    if isinstance(value, (list, tuple, set)):
        return "[" + ", ".join(_format_console_value(item) for item in value) + "]"
    return str(value)


def _coerce_optional_string(value: Any) -> str | None:
    """Normalize correlation values into optional strings."""
    if value is None:
        return None
    return str(value)


def _coerce_log_level(level: str) -> int:
    """Resolve a log level name to a stdlib numeric level, defaulting to INFO
    for unknown names.
    """
    return logging.getLevelNamesMapping().get(level.upper(), logging.INFO)


def _mark_phlo_handler(handler: logging.Handler) -> None:
    """Mark a handler as managed by phlo logging setup so later reconfiguration
    can find and detach it.
    """
    setattr(handler, "_phlo_handler", True)  # noqa: B010


def _remove_phlo_handlers(root: logging.Logger) -> None:
    """Remove handlers previously attached by phlo from a logger, identified by
    their management marker.
    """
    for handler in list(root.handlers):
        if getattr(handler, "_phlo_handler", False):
            root.removeHandler(handler)
            handler.close()
