"""Provider-neutral Observatory API resources.

Reads the operations that phlo recorded, with their logs, and the project's
capability registry. Provider URLs never reach the browser, project read models
are cached for a while, and log tails read only the end of each file.
"""

from __future__ import annotations

import heapq
import importlib
import importlib.util
import json
import sys
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import asdict, is_dataclass
from itertools import islice
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from phlo.config.process import get_process_settings as get_core_process_settings
from phlo.orchestrators.workflows import workflows_folder

from phlo_api.observatory_api.observatory_cache import ReadModelCache
from phlo_api.observatory_api.observatory_metadata import safe_metadata as _safe_metadata
from phlo_api.observatory_api.observatory_models import (
    ObservatoryAction,
    ObservatoryHealth,
    ObservatoryLogEvent,
    ObservatoryOperation,
    ObservatoryOperationDetail,
    ObservatoryResourceRef,
)
from phlo_api.observatory_api.observatory_operation_journal import (
    load_operation_journal,
    sort_operations,
)

_READ_MODEL_CACHE = ReadModelCache(
    project_key=lambda: str(_project_root()),
    db_path=lambda: _observatory_state_dir() / "read_models.sqlite",
)


def _cached_read_model(name: str, ttl_seconds: float, loader: Any) -> Any:
    return _READ_MODEL_CACHE.cached(name, ttl_seconds, loader)


def _clear_read_model_cache() -> None:
    _READ_MODEL_CACHE.clear()


def _not_found(kind: str, resource_id: str) -> HTTPException:
    return HTTPException(status_code=404, detail=f"{kind} not found: {resource_id}")


def _coerce_str(value: Any, default: str = "") -> str:
    if value is None:
        return default
    return str(value)


def _dataclass_dict(value: Any) -> dict[str, Any]:
    if is_dataclass(value):
        return asdict(value)
    return {}


def _project_root() -> Path:
    return Path(get_core_process_settings().get("PHLO_PROJECT_PATH", Path.cwd())).resolve()


def _observatory_state_dir() -> Path:
    state_dir = _project_root() / ".phlo" / "observatory"
    state_dir.mkdir(parents=True, exist_ok=True)
    return state_dir


def _import_project_workflows(project_root: Path) -> None:
    """Import project workflow files so Phlo-native specs enter the registry."""
    workflows_path = workflows_folder(project_root)
    if not workflows_path.is_dir():
        return

    parent_dir = workflows_path.parent.resolve()
    if str(parent_dir) not in sys.path:
        sys.path.insert(0, str(parent_dir))

    # Workflows load under synthetic "phlo_observatory_..." module names so a
    # project file can never shadow a real package. A file that raises during
    # exec is removed from sys.modules again, leaving no half-initialized
    # import behind.
    for py_file in sorted(workflows_path.rglob("*.py")):
        if py_file.name == "__init__.py" or py_file.name.startswith("_"):
            continue
        module_name = "phlo_observatory_observatory_workflow_" + "_".join(
            py_file.relative_to(workflows_path).with_suffix("").parts
        )
        spec = importlib.util.spec_from_file_location(module_name, py_file)
        if spec is None or spec.loader is None:
            continue
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        try:
            spec.loader.exec_module(module)
        except Exception:
            sys.modules.pop(module_name, None)
            continue


def _load_capability_registry_uncached() -> Any | None:
    """Load the core capability registry if available."""
    try:
        from phlo.application.discovery import discover_capabilities
        from phlo.capabilities import get_capability_registry

        registry = get_capability_registry()
        with registry.rebuilding():
            _import_project_workflows(_project_root())
            discover_capabilities()
        return registry
    except Exception:
        return None


def _load_capability_registry() -> Any | None:
    return _cached_read_model(
        "capability-registry",
        30,
        _load_capability_registry_uncached,
    )


def _operation_from_maintenance_status(status: Any) -> ObservatoryOperation:
    payload = _dataclass_dict(status)
    operation = _coerce_str(payload.get("operation"), "operation")
    namespace = _coerce_str(payload.get("namespace"), "default")
    ref = _coerce_str(payload.get("ref"), "main")
    completed_at = payload.get("completed_at")
    state = "ok" if payload.get("status") == "succeeded" else "unknown"
    return ObservatoryOperation(
        id=":".join([operation, namespace, ref]),
        name=operation,
        kind="maintenance",
        status="succeeded" if payload.get("status") == "succeeded" else "unknown",
        health=ObservatoryHealth(state=state),
        target=ObservatoryResourceRef(kind="branch", id=ref, label=ref),
        completed_at=completed_at.isoformat() if hasattr(completed_at, "isoformat") else None,
        duration_seconds=payload.get("duration_seconds"),
        metadata=_safe_metadata(payload),
    )


def _load_wap_report_operations() -> list[ObservatoryOperation]:
    reports_dir = _project_root() / ".phlo" / "wap-reports"
    if not reports_dir.exists():
        return []

    operations: list[ObservatoryOperation] = []
    for path in reports_dir.glob("*.json"):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(payload, Mapping):
            continue
        run_id = _coerce_str(payload.get("run_id"), path.stem)
        branch = _coerce_str(payload.get("branch"), "unknown")
        status = _coerce_str(payload.get("status"), "unknown")
        succeeded = status in {"promoted", "cleanup_complete"}
        failed = status in {"failed", "cancelled", "promotion_blocked"} or status.endswith(
            "_failed"
        )
        operations.append(
            ObservatoryOperation(
                id=f"wap:{run_id}",
                name="WAP publish" if status == "promoted" else "WAP lifecycle",
                kind="wap",
                status="succeeded" if succeeded else "failed" if failed else "running",
                health=ObservatoryHealth(
                    state="ok" if succeeded else "error" if failed else "warning",
                    message=status.replace("_", " "),
                ),
                target=ObservatoryResourceRef(kind="branch", id=branch, label=branch),
                started_at=payload.get("created_at")
                if isinstance(payload.get("created_at"), str)
                else None,
                completed_at=payload.get("updated_at")
                if isinstance(payload.get("updated_at"), str)
                else None,
                metadata=_safe_metadata(payload),
            )
        )
    return operations


def _load_operations() -> list[ObservatoryOperation]:
    operations = [
        *list(load_operation_journal(_project_root())),
        *_load_wap_report_operations(),
    ]
    registry = _load_capability_registry()
    if registry is None:
        return sort_operations(operations)

    for spec in registry.list("maintenance_read_model"):
        provider = getattr(spec, "provider", None)
        loader = getattr(provider, "load_maintenance_status", None)
        if not callable(loader):
            continue
        try:
            snapshot = loader()
        except Exception:
            continue
        for status in getattr(snapshot, "operations", []):
            operations.append(_operation_from_maintenance_status(status))
    return sort_operations(operations)


def _filter_operations(
    operations: list[ObservatoryOperation],
    *,
    status: str | None = None,
    kind: str | None = None,
    q: str | None = None,
    limit: int | None = None,
) -> list[ObservatoryOperation]:
    status_filter = status.strip().lower() if status else None
    kind_filter = kind.strip().lower() if kind else None
    query = q.strip().lower() if q else None

    filtered: list[ObservatoryOperation] = []
    for operation in operations:
        if status_filter and operation.status.lower() != status_filter:
            continue
        if kind_filter and operation.kind.lower() != kind_filter:
            continue
        if query and query not in operation.model_dump_json().lower():
            continue
        filtered.append(operation)
        if limit is not None and len(filtered) >= limit:
            break
    return filtered


OPERATION_LOG_EVENT_LIMIT = 100
# How far back to look for the lines of one operation.
LOG_EVENTS_SCANNED = 5000
LOG_TAIL_CHUNK_BYTES = 64 * 1024
MAX_LOG_EVENT_BYTES = 64 * 1024
TRUNCATED_LOG_EVENT_MARKER = " [truncated]"
_RUN_NAMES = ("run_id", "logical_run_id", "orchestrator_run_id", "trace_id")


def _iter_reverse_log_lines(log_path: Path) -> Iterable[tuple[str, str]]:
    """Yield a regular log file's final lines without materializing its history."""
    try:
        file_size = log_path.stat().st_size
    except OSError:
        return

    try:
        with log_path.open("rb") as handle:
            if file_size <= LOG_TAIL_CHUNK_BYTES:
                lines = handle.read().splitlines()
                for line_number, line in reversed(list(enumerate(lines, start=1))):
                    yield str(line_number), line.decode("utf-8", errors="replace")
                return

            position = file_size
            pending = b""
            pending_truncated = False
            # Read backwards one chunk at a time. `pending` carries the leading
            # fragment of the oldest line in the chunk; it is prepended to the
            # next (earlier) chunk where that line begins. A single line longer
            # than MAX_LOG_EVENT_BYTES is clipped and flagged, and the flag
            # travels across chunks until the line is fully consumed.
            while position:
                chunk_size = min(LOG_TAIL_CHUNK_BYTES, position)
                position -= chunk_size
                handle.seek(position)
                chunk = handle.read(chunk_size)
                parts = (chunk + pending).split(b"\n")
                pending = parts[0]
                completed_truncated_line = pending_truncated and len(parts) > 1
                pending_truncated = False
                if len(pending) > MAX_LOG_EVENT_BYTES:
                    pending = pending[-MAX_LOG_EVENT_BYTES:]
                    pending_truncated = True

                offsets: list[int] = []
                line_offset = position
                for part in parts:
                    offsets.append(line_offset)
                    line_offset += len(part) + 1
                for index in range(len(parts) - 1, 0, -1):
                    part = parts[index]
                    if not part:
                        continue
                    text = part[-MAX_LOG_EVENT_BYTES:].decode("utf-8", errors="replace")
                    if len(part) > MAX_LOG_EVENT_BYTES or (completed_truncated_line and index == 1):
                        text += TRUNCATED_LOG_EVENT_MARKER
                    yield f"byte-{offsets[index]}", text

            if pending:
                text = pending.decode("utf-8", errors="replace")
                if pending_truncated:
                    text += TRUNCATED_LOG_EVENT_MARKER
                yield "byte-0", text
    except OSError:
        return


def _log_event_from_line(
    log_path: Path, line_identifier: str, line: str
) -> ObservatoryLogEvent | None:
    try:
        payload = json.loads(line)
    except json.JSONDecodeError:
        if not line.strip():
            return None
        payload = {"message": line.strip(), "level": "info"}
    if not isinstance(payload, Mapping):
        return None
    message = _coerce_str(
        payload.get("message") or payload.get("event") or payload.get("logger"),
        "log event",
    )
    return ObservatoryLogEvent(
        id=f"phlo:{log_path.name}:{line_identifier}",
        timestamp=_coerce_str(payload.get("timestamp"), "") or None,
        level=_coerce_str(payload.get("level"), "info").lower(),
        message=message,
        source=_coerce_str(payload.get("logger") or payload.get("service"), "") or "phlo",
        metadata=_safe_metadata(payload),
    )


def _iter_project_log_events(log_path: Path) -> Iterator[tuple[str, ObservatoryLogEvent]]:
    """Yield a file's events from its end, each with the moment that places it among others."""
    # A line without a time stays with the lines that it stands between.
    moment = "\uffff"
    for line_identifier, line in _iter_reverse_log_lines(log_path):
        event = _log_event_from_line(log_path, line_identifier, line)
        if event is not None:
            moment = event.timestamp or moment
            yield moment, event


def _project_log_events(project_root: Path) -> Iterator[ObservatoryLogEvent]:
    """Yield the lines of `.phlo/logs/*.log`, the newest first."""
    logs_dir = project_root / ".phlo" / "logs"
    files = sorted(logs_dir.glob("*.log"), reverse=True)
    merged = heapq.merge(
        *map(_iter_project_log_events, files), key=lambda item: item[0], reverse=True
    )
    return (event for _, event in merged)


def _run_names(metadata: Mapping[str, Any]) -> set[str]:
    """The runs and traces that an operation or a log line says it belongs to."""
    named = (metadata.get(key) for key in _RUN_NAMES)
    names = {name for name in named if isinstance(name, str) and name}
    traces = metadata.get("trace_ids")
    return names | {str(trace) for trace in traces} if isinstance(traces, list) else names


def _operation_logs(operation: ObservatoryOperation) -> list[ObservatoryLogEvent]:
    """The newest log lines of the operation's run."""
    names = _run_names(operation.metadata)
    if not names:
        return []
    recent = islice(_project_log_events(_project_root()), LOG_EVENTS_SCANNED)
    related = (event for event in recent if names & _run_names(event.metadata))
    return list(islice(related, OPERATION_LOG_EVENT_LIMIT))


def _operation_actions(operation: ObservatoryOperation) -> list[ObservatoryAction]:
    actions = []
    if operation.target is not None:
        actions.append(
            ObservatoryAction(
                id=f"{operation.id}:open-target",
                label="Open Target",
                kind="operation.open_target",
                enabled=True,
                requires_confirmation=False,
            )
        )
    return actions


def _load_operation_detail(operation_id: str) -> ObservatoryOperationDetail:
    operations = _load_operations()
    operation = next((item for item in operations if item.id == operation_id), None)
    if operation is None:
        raise _not_found("operation", operation_id)

    related = [operation.target] if operation.target is not None else []
    return ObservatoryOperationDetail(
        operation=operation,
        related=related,
        logs=_operation_logs(operation),
        actions=_operation_actions(operation),
    )
