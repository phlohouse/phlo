"""Provider-neutral Observatory API resources.

Exposes the Observatory read/write surface (overview, services, operations,
runs, assets, datasets, tables, quality, logs, branches, capabilities,
settings, search, actions) with provider-neutral payloads: provider URLs never
reach the browser. Project read models are TTL-cached, dataset workflow state
writes are lock-serialized, and log tails read only a bounded file suffix.
"""

from __future__ import annotations

import heapq
import importlib
import importlib.util
import json
import os
import re
import subprocess
import sys
from collections import Counter, deque
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import asdict, is_dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

from fastapi import HTTPException
from phlo.config.process import get_process_settings as get_core_process_settings
from phlo.orchestrators.workflows import workflows_folder
from pydantic import BaseModel

from phlo_api.observatory_api.observatory_cache import ReadModelCache
from phlo_api.observatory_api.observatory_capabilities import build_capability_inventory
from phlo_api.observatory_api.observatory_metadata import safe_metadata as _safe_metadata
from phlo_api.observatory_api.observatory_models import (
    ObservatoryAction,
    ObservatoryActionRequest,
    ObservatoryActionResult,
    ObservatoryCapabilities,
    ObservatoryCapabilityInventory,
    ObservatoryCapabilityPage,
    ObservatoryCapabilityProvider,
    ObservatoryExtension,
    ObservatoryHealth,
    ObservatoryLogEvent,
    ObservatoryOperation,
    ObservatoryOperationDetail,
    ObservatoryQueryRequest,
    ObservatoryQueryResult,
    ObservatoryResourceRef,
    ObservatoryRouteRequirement,
    ObservatoryService,
    ObservatorySettings,
    ObservatorySurfaceItem,
    ObservatoryTable,
    ObservatoryTablePreview,
)
from phlo_api.observatory_api.observatory_operation_journal import (
    load_operation_journal,
    sort_operations,
)
from phlo_api.observatory_api.observatory_services import load_project_docker_containers
from phlo_api.observatory_api.observatory_services import load_services as _load_services_impl
from phlo_api.observatory_api.run_action_contract import (
    CANCEL_RUN_ACTION,
    RETRY_RUN_ACTION,
    observatory_action,
)
from phlo_api.settings import get_process_settings

fcntl: ModuleType | None
try:
    import fcntl as _fcntl
except ImportError:  # pragma: no cover - POSIX is used in production
    fcntl = None
else:
    fcntl = _fcntl


_READ_QUERY_RE = re.compile(
    r"^\s*select\s+\*\s+from\s+(?P<table>[A-Za-z0-9_.:-]+)(?:\s+limit\s+(?P<limit>\d+))?\s*;?\s*$",
    re.IGNORECASE,
)


_TABLE_LIST_METADATA_PREFIX_DENYLIST = ("phlo/compiled_sql",)
_TABLE_LIST_METADATA_DENYLIST = {"preview_rows"}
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


def _coerce_int(value: Any, default: int = 0) -> int:
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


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


def _lakehouse_manifest_path() -> Path:
    return _observatory_state_dir() / "lakehouse_manifest.json"


def _load_lakehouse_manifest() -> Mapping[str, Any]:
    path = _lakehouse_manifest_path()
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, Mapping) else {}


def _manifest_records(key: str, model: type[BaseModel]) -> list[Any]:
    payload = _load_lakehouse_manifest()
    raw_items = payload.get(key)
    if not isinstance(raw_items, list):
        return []

    records: list[Any] = []
    for item in raw_items:
        if not isinstance(item, Mapping):
            continue
        normalized = dict(item)
        if key in {"operations", "runs", "logs"}:
            metadata = normalized.get("metadata")
            normalized["metadata"] = {
                **(dict(metadata) if isinstance(metadata, Mapping) else {}),
                "evidence_source": "lakehouse_manifest",
            }
        try:
            records.append(model.model_validate(normalized))
        except Exception:
            continue
    return records


def _merge_by_id(records: Iterable[Any]) -> list[Any]:
    merged: dict[str, Any] = {}
    for record in records:
        record_id = getattr(record, "id", None)
        if not isinstance(record_id, str) or not record_id:
            continue
        merged[record_id] = record
    return list(merged.values())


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


def _dataset_text(value: str) -> str:
    return value


def _dataset_value(value: Any) -> Any:
    if isinstance(value, str):
        return _dataset_text(value)
    if isinstance(value, list):
        return [_dataset_value(item) for item in value]
    if isinstance(value, tuple):
        return [_dataset_value(item) for item in value]
    if isinstance(value, Mapping):
        return {
            _dataset_text(str(key)): _dataset_value(item)
            for key, item in value.items()
            if item is not None
        }
    return value


def _dataset_resource_ref(ref: ObservatoryResourceRef | None) -> ObservatoryResourceRef | None:
    if ref is None:
        return None
    return ObservatoryResourceRef(
        kind=_dataset_text(ref.kind),
        id=_dataset_text(ref.id),
        label=_dataset_text(ref.label),
    )


def _dataset_operation(operation: ObservatoryOperation) -> ObservatoryOperation:
    return operation.model_copy(
        update={
            "name": _dataset_text(operation.name),
            "kind": _dataset_text(operation.kind),
            "health": operation.health.model_copy(
                update={
                    "message": _dataset_text(operation.health.message)
                    if operation.health.message
                    else None
                }
            ),
            "target": _dataset_resource_ref(operation.target),
            "metadata": _dataset_value(operation.metadata),
        }
    )


def _dataset_log_event(event: ObservatoryLogEvent) -> ObservatoryLogEvent:
    return event.model_copy(
        update={
            "message": _dataset_text(event.message),
            "source": _dataset_text(event.source) if event.source else None,
            "resource": _dataset_resource_ref(event.resource),
            "metadata": _dataset_value(event.metadata),
        }
    )


def _load_services() -> list[ObservatoryService]:
    project_root = _project_root()
    return _load_services_impl(
        project_root, containers=load_project_docker_containers(project_root)
    )


def _overview_health_from_services(services: Sequence[ObservatoryService]) -> ObservatoryHealth:
    if not services:
        return ObservatoryHealth(state="unknown", message="No services discovered")

    runtime_services = _runtime_services(services)
    if not runtime_services:
        return ObservatoryHealth(state="unknown", message="No runtime services found")

    status_counts = Counter(service.status for service in runtime_services)
    attention = sum(
        1
        for service in runtime_services
        if service.status in {"unhealthy", "starting"}
        or service.health.state in {"error", "warning"}
        or (service.status == "stopped" and service.health.state != "ok")
    )

    if attention:
        return ObservatoryHealth(
            state="warning",
            message=f"{attention} services need attention",
        )

    running = status_counts["running"]
    if running:
        return ObservatoryHealth(state="ok", message=f"{running} services running")

    unknown = status_counts["unknown"]
    if unknown == len(runtime_services):
        return ObservatoryHealth(state="unknown", message="Runtime service state unavailable")

    return ObservatoryHealth(state="unknown", message="Runtime status incomplete")


def _runtime_services(services: Sequence[ObservatoryService]) -> list[ObservatoryService]:
    return [service for service in services if service.in_stack]


def _table_name_from_asset(asset: Any) -> str | None:
    metadata = asset.metadata if isinstance(asset.metadata, Mapping) else {}
    for key in ("table", "table_name", "relation", "name"):
        value = metadata.get(key)
        if isinstance(value, str) and value:
            return value
    if "table" in asset.kinds or "dataset" in asset.kinds:
        return asset.key
    return None


def _load_tables(*, enrich_catalog: bool = True) -> list[ObservatoryTable]:
    registry = _load_capability_registry()
    if registry is None:
        catalog_tables = _catalog_tables() if enrich_catalog else None
        tables = _enrich_tables_with_catalog(
            list(_manifest_records("tables", ObservatoryTable)),
            catalog_tables,
        )
        return sorted(tables, key=lambda item: item.id)

    catalog_tables = _catalog_tables() if enrich_catalog else None
    tables: list[ObservatoryTable] = _enrich_tables_with_catalog(
        list(_manifest_records("tables", ObservatoryTable)),
        catalog_tables,
    )
    for asset in registry.list("asset"):
        table_name = _table_name_from_asset(asset)
        if not table_name:
            continue
        metadata = asset.metadata if isinstance(asset.metadata, Mapping) else {}
        namespace = metadata.get("namespace")
        table_metadata = _safe_metadata(metadata)
        namespace_name = str(namespace) if namespace else asset.group
        schema_name = _coerce_str(metadata.get("schema"), "") or None
        if catalog_tables is not None:
            present = (schema_name or namespace_name, str(table_name)) in catalog_tables
            table_metadata["catalog_present"] = present
            table_metadata["catalog_state"] = "queryable" if present else "model_only"
        else:
            table_metadata.setdefault("catalog_state", "unknown")
        tables.append(
            ObservatoryTable(
                id=str(table_name),
                name=str(table_name),
                namespace=namespace_name,
                asset_id=asset.key,
                format=_coerce_str(metadata.get("format"), "") or None,
                branch=_coerce_str(metadata.get("branch"), "") or None,
                schema_name=schema_name,
                metadata=table_metadata,
            )
        )
    return sorted(_merge_by_id(tables), key=lambda item: item.id)


def _enrich_tables_with_catalog(
    tables: list[ObservatoryTable],
    catalog_tables: set[tuple[str, str]] | None,
) -> list[ObservatoryTable]:
    if catalog_tables is None:
        return [_table_with_unknown_catalog_state(table) for table in tables]

    enriched: list[ObservatoryTable] = []
    for table in tables:
        schema = table.schema_name or table.namespace
        name = table.metadata.get("table_name") or table.metadata.get("table") or table.name
        present = (str(schema), str(name)) in catalog_tables if schema and name else False
        metadata = dict(table.metadata)
        metadata["catalog_present"] = present
        metadata["catalog_state"] = "queryable" if present else "model_only"
        enriched.append(table.model_copy(update={"metadata": metadata}))
    return enriched


def _table_with_unknown_catalog_state(table: ObservatoryTable) -> ObservatoryTable:
    metadata = dict(table.metadata)
    metadata.setdefault("catalog_state", "unknown")
    return table.model_copy(update={"metadata": metadata})


def _compact_table(table: ObservatoryTable) -> ObservatoryTable:
    """Return a table payload suitable for frequently refreshed UI surfaces."""
    metadata = {
        key: value
        for key, value in table.metadata.items()
        if key not in _TABLE_LIST_METADATA_DENYLIST
        and not any(key.startswith(prefix) for prefix in _TABLE_LIST_METADATA_PREFIX_DENYLIST)
    }
    return table.model_copy(update={"metadata": metadata})


def _load_tables_without_catalog() -> list[ObservatoryTable]:
    try:
        return _load_tables(enrich_catalog=False)
    except TypeError:
        # Tests and local tools sometimes monkeypatch _load_tables with the
        # historical no-argument shape.
        return _load_tables()


def _catalog_tables() -> set[tuple[str, str]] | None:
    """Avoid catalog-wide discovery; read-model relations carry their own identity."""
    return None


def _resource_ref_from_mapping(raw: Any, default_kind: str) -> ObservatoryResourceRef:
    if isinstance(raw, Mapping):
        ref_id = _coerce_str(raw.get("id"), default_kind)
        return ObservatoryResourceRef(
            kind=_coerce_str(raw.get("kind"), default_kind),
            id=ref_id,
            label=_coerce_str(raw.get("label") or raw.get("name"), ref_id),
        )
    ref_id = _coerce_str(raw, default_kind)
    return ObservatoryResourceRef(kind=default_kind, id=ref_id, label=ref_id)


def _production_actions(operation: ObservatoryOperation | None) -> list[ObservatoryAction]:
    run_id = operation.id if operation is not None else None
    is_failed = operation is not None and operation.status == "failed"
    is_running = operation is not None and operation.status == "running"
    return [
        observatory_action(RETRY_RUN_ACTION, enabled=is_failed, run_id=run_id),
        observatory_action(CANCEL_RUN_ACTION, enabled=is_running, run_id=run_id),
        ObservatoryAction(
            id="materialize",
            label="Materialize",
            kind="asset.materialize",
            enabled=False,
            reason="Materialization requires an orchestrator operation provider.",
            required_capability="orchestrator_operations",
            expected_evidence=["materialization run id"],
        ),
        ObservatoryAction(
            id="backfill",
            label="Backfill",
            kind="asset.backfill",
            enabled=False,
            reason="Backfill requires partition-aware orchestrator support.",
            required_capability="orchestrator_operations",
            expected_evidence=["backfill run id"],
        ),
    ]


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
        *_manifest_records("operations", ObservatoryOperation),
    ]
    registry = _load_capability_registry()
    if registry is None:
        return sort_operations([_dataset_operation(operation) for operation in operations])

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
    return sort_operations([_dataset_operation(operation) for operation in operations])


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


def _load_logs() -> list[ObservatoryLogEvent]:
    project_root = _project_root()
    events = [
        *_manifest_records("logs", ObservatoryLogEvent),
        *_load_project_log_events(project_root),
    ]
    try:
        from phlo.capabilities.telemetry import iter_telemetry_events
    except Exception:
        return [_dataset_log_event(event) for event in events]

    try:
        telemetry_path = project_root / ".phlo" / "telemetry" / "events.jsonl"
        raw_events = deque(iter_telemetry_events(telemetry_path), maxlen=50)
    except Exception:
        return [_dataset_log_event(event) for event in events]

    for index, event in enumerate(reversed(raw_events)):
        timestamp = event.get("timestamp")
        name = _coerce_str(event.get("name") or event.get("event_type"), "event")
        level = _coerce_str(event.get("level"), "info").lower()
        events.append(
            ObservatoryLogEvent(
                id=_coerce_str(event.get("id"), f"log-{index}"),
                timestamp=_coerce_str(timestamp, "") or None,
                level=level,
                message=name,
                source=_coerce_str(event.get("source"), "") or None,
                metadata=_safe_metadata(event),
            )
        )
    return [_dataset_log_event(event) for event in events[:100]]


FILE_LOG_EVENT_LIMIT = 100
LOG_TAIL_CHUNK_BYTES = 64 * 1024
MAX_LOG_EVENT_BYTES = 64 * 1024
TRUNCATED_LOG_EVENT_MARKER = " [truncated]"


class _ReverseTimestamp:
    """Invert lexical ISO timestamp ordering for ``heapq``."""

    def __init__(self, value: str) -> None:
        self.value = value

    def __lt__(self, other: _ReverseTimestamp) -> bool:
        return self.value > other.value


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


def _iter_project_log_events(log_path: Path) -> Iterator[ObservatoryLogEvent]:
    for line_identifier, line in _iter_reverse_log_lines(log_path):
        event = _log_event_from_line(log_path, line_identifier, line)
        if event is not None:
            yield event


def _load_project_log_events(project_root: Path) -> list[ObservatoryLogEvent]:
    """Load structured Phlo project logs from `.phlo/logs/*.log`."""
    logs_dir = project_root / ".phlo" / "logs"
    if not logs_dir.exists():
        return []

    iterators = [
        _iter_project_log_events(log_path)
        for log_path in sorted(logs_dir.glob("*.log"), reverse=True)
    ]
    heap: list[tuple[_ReverseTimestamp, int, ObservatoryLogEvent]] = []
    for index, iterator in enumerate(iterators):
        if event := next(iterator, None):
            heapq.heappush(heap, (_ReverseTimestamp(event.timestamp or ""), index, event))

    events: list[ObservatoryLogEvent] = []
    while heap and len(events) < FILE_LOG_EVENT_LIMIT:
        _, index, event = heapq.heappop(heap)
        events.append(event)
        if next_event := next(iterators[index], None):
            heapq.heappush(heap, (_ReverseTimestamp(next_event.timestamp or ""), index, next_event))
    return events


def _service_actions(service: ObservatoryService) -> list[ObservatoryAction]:
    if not service.in_stack:
        package_installed = service.metadata.get("package_installed") is not False
        package_name = _coerce_str(service.metadata.get("package"), service.name)
        return [
            ObservatoryAction(
                id=f"{service.id}:add",
                label="Add to stack",
                kind="service.add",
                enabled=package_installed,
                reason=None
                if package_installed
                else f"Install {package_name} before adding this service to the stack.",
                equivalent_cli_command=f"phlo services add {service.id}",
                expected_evidence=[
                    f"{service.id} appears in .phlo/docker-compose.yml",
                    f"{service.id} is present in phlo services status",
                ],
            )
        ]

    return [
        ObservatoryAction(
            id=f"{service.id}:start",
            label="Start",
            kind="service.start",
            enabled=service.status == "stopped",
            reason=None
            if service.status == "stopped"
            else "Service is already running, starting, or its runtime state is unknown.",
        ),
        ObservatoryAction(
            id=f"{service.id}:stop",
            label="Stop",
            kind="service.stop",
            enabled=service.status in {"running", "unhealthy", "starting"},
            reason=None
            if service.status in {"running", "unhealthy", "starting"}
            else "Service is not running.",
        ),
        ObservatoryAction(
            id=f"{service.id}:restart",
            label="Restart",
            kind="service.restart",
            enabled=service.status in {"running", "unhealthy", "starting"},
            reason=None
            if service.status in {"running", "unhealthy", "starting"}
            else "Service must be running or starting before restart.",
        ),
    ]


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


def _table_columns_from_metadata(table: ObservatoryTable) -> list[str]:
    columns = table.metadata.get("columns")
    if isinstance(columns, list):
        names: list[str] = []
        for column in columns:
            if isinstance(column, Mapping):
                name = column.get("name") or column.get("column_name")
                if name is not None:
                    names.append(str(name))
            elif column is not None:
                names.append(str(column))
        return names

    schema = table.metadata.get("schema")
    if isinstance(schema, Mapping):
        return [str(key) for key in schema]

    return []


def _table_column_types_from_metadata(table: ObservatoryTable, columns: list[str]) -> list[str]:
    by_name: dict[str, str] = {}
    metadata_columns = table.metadata.get("columns")
    if isinstance(metadata_columns, list):
        for column in metadata_columns:
            if not isinstance(column, Mapping):
                continue
            name = column.get("name") or column.get("column_name")
            column_type = column.get("type") or column.get("data_type")
            if name is not None and column_type is not None:
                by_name[str(name)] = str(column_type)

    schema = table.metadata.get("schema")
    if isinstance(schema, Mapping):
        for name, value in schema.items():
            if isinstance(value, str):
                by_name[str(name)] = value
            elif isinstance(value, Mapping):
                column_type = value.get("type") or value.get("data_type")
                if column_type is not None:
                    by_name[str(name)] = str(column_type)

    return [by_name.get(column, "unknown") for column in columns]


def _sample_value(table: ObservatoryTable, column: str, row_index: int) -> Any:
    column_l = column.lower()
    table_prefix = table.name.replace(".", "_").replace("-", "_")
    if column_l.endswith("_id") or column_l == "id":
        return f"{column_l.replace('_id', '')}-{row_index + 1:04d}"
    if "date" in column_l:
        return f"2026-04-{(row_index % 28) + 1:02d}"
    if column_l.endswith("_at") or "time" in column_l:
        return f"2026-04-{(row_index % 28) + 1:02d}T12:{row_index % 60:02d}:00Z"
    if "amount" in column_l or "revenue" in column_l or "total" in column_l:
        return round(100 + row_index * 7.35, 2)
    if "score" in column_l:
        return max(0, 92 - row_index)
    if "currency" in column_l:
        return "USD"
    if "region" in column_l:
        return ["us-east", "eu-west", "ap-south"][row_index % 3]
    if "tier" in column_l:
        return ["free", "growth", "enterprise"][row_index % 3]
    if "risk" in column_l:
        return ["low", "medium", "high"][row_index % 3]
    return f"{table_prefix}_{column}_{row_index + 1}"


def _table_rows(
    table: ObservatoryTable, columns: list[str], limit: int, offset: int
) -> list[dict[str, Any]]:
    preview_rows = table.metadata.get("preview_rows")
    if isinstance(preview_rows, list):
        rows = [dict(row) for row in preview_rows if isinstance(row, Mapping)]
        return rows[offset : offset + max(0, min(limit, 500))]

    # No stored preview rows but a record count exists: synthesize
    # deterministic placeholder rows from column names so the UI has something
    # to render. These are shaped samples, not real table contents.
    row_count_raw = table.metadata.get("records")
    if not isinstance(row_count_raw, int):
        return []
    row_count = row_count_raw
    effective_limit = max(0, min(limit, 500))
    available = max(0, min(effective_limit, row_count - offset))
    rows: list[dict[str, Any]] = []
    for index in range(available):
        absolute_index = offset + index
        row = {column: _sample_value(table, column, absolute_index) for column in columns}
        row.setdefault("_phlo_row_id", f"{table.id}:{absolute_index + 1}")
        rows.append(row)
    return rows


def _relation_from_metadata(table: ObservatoryTable) -> str | None:
    relation = table.metadata.get("relation")
    if isinstance(relation, str) and relation.strip():
        from phlo_api.observatory_api.trino import quote_qualified_table

        try:
            return quote_qualified_table(relation.strip())
        except ValueError:
            return None

    catalog = table.metadata.get("catalog") or table.metadata.get("database")
    schema = table.metadata.get("schema") or table.schema_name or table.namespace
    name = table.metadata.get("table_name") or table.metadata.get("table") or table.name
    if all(isinstance(value, str) and value.strip() for value in (catalog, schema, name)):
        from phlo_api.observatory_api.trino import qualify_table_name

        return qualify_table_name(
            *(str(value).strip().strip('"') for value in (catalog, schema, name))
        )
    return None


def _query_relation_for_table(table: ObservatoryTable) -> str | None:
    """Return the explicit relation identity; previews never scan a catalog to infer it."""
    return _relation_from_metadata(table)


def _select_sql_for_table(
    table: ObservatoryTable,
    *,
    limit: int,
    offset: int = 0,
    relation: str | None = None,
) -> str | None:
    if relation is None:
        relation = _query_relation_for_table(table)
    if relation is None:
        return None
    sql = f"select * from {relation}"
    if offset > 0:
        sql = f"{sql} offset {max(0, offset)}"
    return f"{sql} limit {max(1, min(limit, 500))}"


def _refuse_unmasked_preview(table: ObservatoryTable, provider: Any) -> None:
    """Refuse a raw page of a table ``access_policies`` protect.

    This page reads as the API's own identity, not as the person viewing it. Only
    an engine whose ``preview`` goes by who looks can leave out what is hidden
    from them; otherwise the asset page and notebooks, which do, are the way in.
    """
    if getattr(provider, "previews_apply_access_policies", False):
        return
    from phlo.security.access_policy import policy_for_table
    from phlo.security.policies_now import policies_for_reader
    from phlo.security.reader import current_reader

    try:
        policies = policies_for_reader()
    except ValueError as exc:
        raise HTTPException(status_code=503, detail="access_policies are invalid.") from exc
    schema = table.metadata.get("schema") or table.schema_name or table.namespace
    name = table.metadata.get("table_name") or table.metadata.get("table") or table.name
    catalog = table.metadata.get("catalog")
    if not isinstance(schema, str) or not isinstance(name, str):
        if policies is not None:
            raise HTTPException(
                status_code=403,
                detail="Access policies are configured and this table cannot be matched to them.",
            )
        return
    where = (schema, name.split(".")[-1], catalog if isinstance(catalog, str) else None)
    if policies is not None and policies.closed_to(current_reader(), *where):
        raise HTTPException(status_code=403, detail=f"You may not read {schema}.{where[1]}.")
    if policy_for_table(policies, *where):
        raise HTTPException(
            status_code=403,
            detail=(
                f"{schema}.{name.split('.')[-1]} has columns or rows that are hidden from you; preview it "
                "from its asset page or a notebook, where the masks apply."
            ),
        )


def _preview_from_query_engine(
    table: ObservatoryTable, limit: int, offset: int, *, relation: str | None = None
) -> ObservatoryTablePreview | None:
    """Fetch one page through the selected neutral query-engine capability."""
    effective_limit = max(1, min(limit, 500))
    relation = relation or _query_relation_for_table(table)
    if relation is None:
        return None
    from phlo.application.discovery import discover_capabilities
    from phlo.capabilities import QueryPreviewResult, resolve_capability

    discover_capabilities()
    resolution = resolve_capability("query_engine")
    if resolution is None or not hasattr(resolution.provider, "preview"):
        return None
    _refuse_unmasked_preview(table, resolution.provider)
    # Any query-engine failure degrades to None; the caller then serves a
    # metadata-derived preview instead of failing the endpoint.
    try:
        result = resolution.provider.preview(
            relation,
            limit=effective_limit,
            offset=max(0, offset),
            schema=table.schema_name or table.namespace,
        )
    except Exception:
        return None
    if not isinstance(result, QueryPreviewResult):
        return None
    columns = [str(column) for column in result.columns]
    column_types = [str(column_type) for column_type in result.column_types[: len(columns)]]
    if len(column_types) < len(columns):
        column_types.extend(["unknown"] * (len(columns) - len(column_types)))
    rows = [dict(row) for row in result.rows]
    metadata = dict(table.metadata)
    metadata["catalog_present"] = True
    metadata["catalog_state"] = "queryable"
    if table.metadata != metadata:
        table = table.model_copy(update={"metadata": metadata})

    return ObservatoryTablePreview(
        table=_compact_table(table),
        columns=columns,
        column_types=column_types,
        rows=rows,
        row_count=None,
        limit=effective_limit,
        offset=offset,
        has_more=result.has_more,
    )


def _find_table(
    table_id: str, tables: list[ObservatoryTable] | None = None
) -> ObservatoryTable | None:
    available = tables if tables is not None else _load_tables()
    return next(
        (
            item
            for item in available
            if item.id == table_id
            or item.name == table_id
            or f"{item.namespace}.{item.name}" == table_id
        ),
        None,
    )


def _load_extensions() -> list[ObservatoryExtension]:
    try:
        from phlo.plugins.observatory import discover_observatory_extensions
    except Exception:
        return []

    extensions: list[ObservatoryExtension] = []
    try:
        discovered = discover_observatory_extensions()
    except Exception:
        return []

    for plugin in discovered:
        try:
            manifest = plugin.get_manifest()
        except Exception:
            continue
        routes = [route.path for route in manifest.ui.routes]
        nav = [item.to for item in manifest.ui.nav]
        extensions.append(
            ObservatoryExtension(
                id=plugin.metadata.name,
                name=manifest.name,
                version=manifest.version,
                enabled=True,
                routes=sorted(routes),
                nav=sorted(nav),
                settings_scope=manifest.settings.scope if manifest.settings else None,
                metadata=_safe_metadata(
                    {
                        "plugin": plugin.metadata.name,
                    }
                ),
            )
        )
    return sorted(extensions, key=lambda item: item.id)


def _load_operation_detail(operation_id: str) -> ObservatoryOperationDetail:
    operations = _load_operations()
    operation = next((item for item in operations if item.id == operation_id), None)
    if operation is None:
        raise _not_found("operation", operation_id)

    related = [operation.target] if operation.target is not None else []
    logs = [
        event
        for event in _load_logs()
        if event.resource is not None
        and (
            event.resource.id == operation.id
            or (operation.target is not None and event.resource.id == operation.target.id)
        )
    ]
    return ObservatoryOperationDetail(
        operation=operation,
        related=related,
        logs=logs,
        actions=_operation_actions(operation),
    )


def _load_table_preview(table_id: str, limit: int, offset: int) -> ObservatoryTablePreview:
    tables = _load_tables_without_catalog()
    table = _find_table(table_id, tables)
    if table is None:
        raise _not_found("table", table_id)

    relation = _query_relation_for_table(table)
    query_preview = _preview_from_query_engine(
        table, limit=limit, offset=max(0, offset), relation=relation
    )
    if query_preview is not None:
        return query_preview

    relation_missing = relation is None

    row_count_raw = table.metadata.get("records")
    preview_rows = table.metadata.get("preview_rows")
    row_count = row_count_raw if isinstance(row_count_raw, int) else None
    if row_count is None and isinstance(preview_rows, list):
        row_count = len(preview_rows)
    available_preview_count = (
        len([row for row in preview_rows if isinstance(row, Mapping)])
        if isinstance(preview_rows, list)
        else None
    )
    columns = _table_columns_from_metadata(table)
    column_types = _table_column_types_from_metadata(table, columns)
    rows = _table_rows(table, columns, limit, max(0, offset))
    if not columns and rows:
        columns = [str(key) for key in rows[0]]
        column_types = ["unknown"] * len(columns)
    return ObservatoryTablePreview(
        table=_compact_table(table),
        columns=columns,
        column_types=column_types,
        rows=rows,
        row_count=row_count,
        limit=limit,
        offset=offset,
        has_more=(
            max(0, offset) + len(rows)
            < (available_preview_count if available_preview_count is not None else row_count or 0)
        ),
        state="relation_missing" if relation_missing else "unavailable",
        message=(
            "This table has no unambiguous query relation. Add catalog, schema, and table metadata."
            if relation_missing
            else "The configured query engine could not return a preview."
        ),
    )


def _run_read_query(request: ObservatoryQueryRequest) -> ObservatoryQueryResult:
    match = _READ_QUERY_RE.fullmatch(request.sql)
    if match is None:
        raise HTTPException(
            status_code=400,
            detail="Only read-only SELECT * FROM <known_table> [LIMIT n] queries are supported.",
        )

    table_id = match.group("table")
    requested_limit = int(match.group("limit") or request.limit)
    limit = max(1, min(requested_limit, 500))
    table = _find_table(table_id)
    if table is None:
        raise _not_found("table", table_id)

    preview = _load_table_preview(table_id, limit=limit, offset=max(0, request.offset))
    warnings = []
    if requested_limit > limit:
        warnings.append("Limit capped at 500 rows.")
    return ObservatoryQueryResult(
        columns=preview.columns,
        rows=preview.rows,
        row_count=preview.row_count,
        effective_sql=request.sql,
        limit=limit,
        offset=preview.offset,
        warnings=warnings,
    )


def _load_capabilities() -> ObservatoryCapabilities:
    inventory = build_capability_inventory(_load_capability_registry())
    _add_orchestrator_plugin_providers(inventory)
    services = _load_services()
    _filter_capabilities_to_project_services(inventory, services)
    _add_runtime_capability_providers(inventory, services)
    pages = _pages_from_inventory(inventory)
    pages = _apply_manifest_capability_overrides(pages, inventory=inventory)
    features = {page.id: page.available for page in pages}
    providers = {page.id: page.providers for page in pages if page.providers}

    return ObservatoryCapabilities(
        pages=pages,
        features=features,
        providers=providers,
    )


_DATASET_SURFACE_METADATA: dict[str, dict[str, object]] = {
    "datasets": {
        "domain": "datasets",
        "profile_sections": ["overview", "source_objects"],
        "read_models": ["datasets", "dataset-profile"],
        "actions": ["open-profile"],
        "contribution_policy": "shared_surface",
    },
    "governance": {
        "domain": "datasets",
        "profile_sections": ["governance"],
        "read_models": ["governance-matrix", "dataset-profile"],
        "actions": ["review-evidence", "open-profile"],
        "contribution_policy": "shared_surface",
    },
    "publishing": {
        "domain": "datasets",
        "profile_sections": ["publishing"],
        "read_models": ["datasets", "dataset-profile"],
        "actions": ["publish", "retire"],
        "contribution_policy": "shared_surface",
    },
    "pipelines": {
        "domain": "datasets",
        "profile_sections": ["production"],
        "read_models": ["dataset-production", "dataset-profile"],
        "actions": ["retry", "cancel", "materialize", "backfill"],
        "contribution_policy": "shared_surface",
    },
}


def _apply_manifest_capability_overrides(
    pages: list[ObservatoryCapabilityPage],
    *,
    inventory: ObservatoryCapabilityInventory,
) -> list[ObservatoryCapabilityPage]:
    manifest = _load_lakehouse_manifest()

    route_providers: dict[str, str] = {}
    if manifest and manifest.get("tables"):
        route_providers["tables"] = "lakehouse-manifest"
        route_providers["lineage"] = "lakehouse-manifest"
    if manifest and manifest.get("assets"):
        route_providers["lineage"] = "lakehouse-manifest"
    if manifest and (manifest.get("assets") or manifest.get("tables")):
        route_providers["datasets"] = "lakehouse-manifest"
        route_providers["governance"] = "lakehouse-manifest"
        route_providers["publishing"] = "lakehouse-manifest"
        route_providers["pipelines"] = "lakehouse-manifest"
    if manifest and manifest.get("quality"):
        route_providers["quality"] = "lakehouse-manifest"
    if manifest and manifest.get("branches"):
        route_providers["branches"] = "lakehouse-manifest"
    if manifest and manifest.get("runs"):
        route_providers["runs"] = "lakehouse-manifest"
    if manifest and manifest.get("operations"):
        route_providers["operations"] = "lakehouse-manifest"
    if manifest and any(
        str(asset.get("metadata", {}).get("stage", "")).lower() == "serving"
        or str(asset.get("group", "")).lower() == "serving"
        for asset in manifest.get("assets", [])
        if isinstance(asset, Mapping)
    ):
        route_providers["apis"] = "lakehouse-manifest"
    for provider in _raw_provider_names("api_backend"):
        route_providers.setdefault("apis", provider)
    for provider in _raw_provider_names("publish_target", "query_engine"):
        route_providers.setdefault("bi", provider)
    for provider in _raw_provider_names("observability_backend", "alert_sink"):
        route_providers.setdefault("observability", provider)

    overridden: list[ObservatoryCapabilityPage] = []
    for page in pages:
        provider = route_providers.get(page.id)
        if provider is None:
            overridden.append(page)
            continue
        providers = [*page.providers]
        if provider not in providers:
            providers.append(provider)
        overridden.append(
            page.model_copy(
                update={
                    "available": True,
                    "nav": bool(page.metadata.get("nav", page.nav)),
                    "reason": None,
                    "providers": providers,
                }
            )
        )
    return overridden


def _raw_provider_names(*capability_types: str) -> list[str]:
    return [
        item.name for item in _surface_items_from_inventory(*capability_types, kind="capability")
    ]


_RUNTIME_SERVICE_CAPABILITIES: dict[str, tuple[str, ...]] = {
    "dagster": ("orchestrator",),
    "trino": ("query_engine",),
    "nessie": ("catalog", "catalog_scanner"),
    "minio": ("object_store", "table_store"),
    "rustfs": ("object_store", "table_store"),
    "seaweedfs": ("object_store", "table_store"),
    "loki": ("observability_backend",),
    "prometheus": ("observability_backend",),
    "grafana": ("observability_backend",),
    "clickstack": ("observability_backend",),
    "alloy": ("observability_backend",),
    "phlo-api": ("api_backend", "maintenance_read_model"),
    "postgrest": ("api_backend",),
    "hasura": ("api_backend",),
    "superset": ("publish_target",),
}


_PROVIDER_SERVICE_DEPENDENCIES: dict[tuple[str, str], tuple[str, ...]] = {
    ("api_backend", "hasura"): ("hasura",),
    ("api_backend", "postgrest"): ("postgrest",),
    ("alert_sink", "alerting"): ("prometheus",),
    ("catalog", "nessie"): ("nessie",),
    ("catalog_scanner", "nessie"): ("nessie",),
    ("lineage_sink", "phlo-lineage"): ("trino", "minio", "nessie"),
    ("maintenance_read_model", "default"): ("phlo-api",),
    ("metadata_catalog", "openmetadata"): ("openmetadata",),
    ("object_store", "minio"): ("minio",),
    ("object_store", "rustfs"): ("rustfs",),
    ("object_store", "seaweedfs"): ("seaweedfs",),
    ("observability_backend", "default"): ("clickstack",),
    ("observability_backend", "clickstack"): ("clickstack",),
    ("observability_backend", "grafana"): ("grafana",),
    ("observability_backend", "loki"): ("loki",),
    ("observability_backend", "prometheus"): ("prometheus",),
    ("orchestrator", "dagster"): ("dagster", "dagster-daemon"),
    ("publish_target", "clickhouse"): ("clickhouse",),
    ("publish_target", "postgres"): ("postgres",),
    ("publish_target", "trino"): ("trino",),
    ("query_engine", "clickhouse"): ("clickhouse",),
    ("query_engine", "trino"): ("trino",),
    ("table_store", "clickhouse"): ("clickhouse",),
    ("table_store", "delta"): ("trino", "minio"),
    ("table_store", "iceberg"): ("trino", "minio", "nessie"),
}


def _add_orchestrator_plugin_providers(inventory: ObservatoryCapabilityInventory) -> None:
    """Expose installed orchestrator plugins as route-gating capabilities."""
    from phlo.plugins.discovery import discover_plugins, list_plugins

    discover_plugins(plugin_type="orchestrator", auto_register=True)
    orchestrators = list_plugins("orchestrator").get("orchestrator", [])

    providers = inventory.providers.setdefault("orchestrator", [])
    for orchestrator in orchestrators:
        if any(provider.name == orchestrator for provider in providers):
            continue
        providers.append(
            ObservatoryCapabilityProvider(
                capability_type="orchestrator",
                name=orchestrator,
                display_name=orchestrator,
                metadata=_safe_metadata(
                    {
                        "source": "plugin",
                        "service": orchestrator,
                    }
                ),
            )
        )


def _filter_capabilities_to_project_services(
    inventory: ObservatoryCapabilityInventory,
    services: Sequence[ObservatoryService],
) -> None:
    """Keep service-backed providers aligned with the current project stack."""
    project_service_ids = {
        service.id
        for service in services
        if service.in_stack or service.definition_state == "configured"
    }

    for capability_type, providers in list(inventory.providers.items()):
        filtered: list[ObservatoryCapabilityProvider] = []
        for provider in providers:
            dependencies = _provider_service_dependencies(capability_type, provider)
            if not dependencies or any(
                service_id in project_service_ids for service_id in dependencies
            ):
                filtered.append(provider)
        inventory.providers[capability_type] = filtered


def _provider_service_dependencies(
    capability_type: str,
    provider: ObservatoryCapabilityProvider,
) -> tuple[str, ...]:
    metadata = provider.metadata
    service_name = metadata.get("service_name") or metadata.get("service")
    if isinstance(service_name, str) and service_name:
        return (service_name,)

    dependencies = metadata.get("service_dependencies") or metadata.get("default_stack")
    if isinstance(dependencies, list):
        return tuple(str(item) for item in dependencies if str(item))

    return _PROVIDER_SERVICE_DEPENDENCIES.get((capability_type, provider.name), ())


def _add_runtime_capability_providers(
    inventory: ObservatoryCapabilityInventory, services: Sequence[ObservatoryService]
) -> None:
    """Expose running service-backed capabilities even when provider packages are absent."""
    runtime_services = [service for service in services if service.in_stack]
    for service in runtime_services:
        for capability_type in _RUNTIME_SERVICE_CAPABILITIES.get(service.id, ()):
            providers = inventory.providers.setdefault(capability_type, [])
            if any(provider.name == service.id for provider in providers):
                continue
            providers.append(
                ObservatoryCapabilityProvider(
                    capability_type=capability_type,
                    name=service.id,
                    display_name=service.name,
                    package=None,
                    health=service.health,
                    metadata=_safe_metadata(
                        {
                            "source": "runtime-service",
                            "service": service.id,
                            "status": service.status,
                        }
                    ),
                )
            )


def _pages_from_inventory(
    inventory: ObservatoryCapabilityInventory,
) -> list[ObservatoryCapabilityPage]:
    """Derive Observatory page availability from capability requirements."""
    pages: list[ObservatoryCapabilityPage] = []
    for requirement in inventory.requirements:
        required_all_available = all(
            inventory.providers.get(capability_type) for capability_type in requirement.required_all
        )
        required_any_available = not requirement.required_any or any(
            inventory.providers.get(capability_type) for capability_type in requirement.required_any
        )
        available = required_all_available and required_any_available
        pages.append(
            ObservatoryCapabilityPage(
                id=requirement.route_id,
                label=requirement.label,
                path=requirement.path,
                available=available,
                nav=requirement.nav and available,
                reason=None if available else requirement.reason,
                providers=_provider_names_for_requirement(inventory, requirement),
                metadata={
                    "required_any": list(requirement.required_any),
                    "required_all": list(requirement.required_all),
                    "optional": list(requirement.optional),
                    "nav": requirement.nav,
                    **_DATASET_SURFACE_METADATA.get(requirement.route_id, {}),
                },
            )
        )
    return pages


def _provider_names_for_requirement(
    inventory: ObservatoryCapabilityInventory,
    requirement: ObservatoryRouteRequirement,
) -> list[str]:
    """Return installed provider names relevant to a route requirement."""
    names: list[str] = []
    seen: set[str] = set()
    capability_types = [
        *requirement.required_any,
        *requirement.required_all,
        *requirement.optional,
    ]
    for capability_type in capability_types:
        for provider in inventory.providers.get(capability_type, []):
            if provider.name in seen:
                continue
            seen.add(provider.name)
            names.append(provider.name)
    return names


def _surface_items_from_inventory(
    *capability_types: str,
    kind: str,
) -> list[ObservatorySurfaceItem]:
    """Return provider-backed surface summaries from the capability inventory."""
    inventory = build_capability_inventory(_load_capability_registry())
    items: list[ObservatorySurfaceItem] = []
    seen: set[tuple[str, str]] = set()
    for capability_type in capability_types:
        for provider in inventory.providers.get(capability_type, []):
            key = (capability_type, provider.name)
            if key in seen:
                continue
            seen.add(key)
            items.append(
                ObservatorySurfaceItem(
                    id=f"{capability_type}:{provider.name}",
                    name=provider.display_name or provider.name,
                    kind=kind,
                    health=provider.health,
                    summary=f"{capability_type.replace('_', ' ')} provider",
                    metadata={
                        "capability_type": capability_type,
                        "provider": provider.name,
                        **provider.metadata,
                    },
                )
            )
    return items


def _load_settings() -> ObservatorySettings:
    defaults: dict[str, str] = {"branch": "main"}
    try:
        from phlo.infrastructure import get_capability_defaults_from_config

        defaults.update(
            {
                str(key): str(value)
                for key, value in get_capability_defaults_from_config().items()
                if value is not None
            }
        )
    except Exception:
        pass

    capabilities = _load_capabilities()
    project_root = _project_root()
    compose_project = get_process_settings().phlo_compose_project or os.environ.get(
        "COMPOSE_PROJECT_NAME"
    )
    return ObservatorySettings(
        defaults=defaults,
        features=capabilities.features,
        storage={"settings": "core"},
        metadata={
            "providers": capabilities.providers,
            "runtime": {
                "project_path": str(project_root),
                "compose_project": compose_project or None,
                "api_source": "phlo-api",
            },
        },
    )


def _execute_action(request: ObservatoryActionRequest) -> ObservatoryActionResult:
    parts = request.action_id.rsplit(":", 1)
    if len(parts) != 2:
        raise HTTPException(status_code=400, detail="Invalid action id.")

    resource_id, action_name = parts
    services = _load_services()
    service = next((item for item in services if item.id == resource_id), None)
    if service is None or action_name not in {"add", "start", "stop", "restart"}:
        raise HTTPException(status_code=400, detail="Unsupported action.")

    action = next(
        (item for item in _service_actions(service) if item.id == request.action_id),
        None,
    )
    if action is None:
        raise HTTPException(status_code=400, detail="Unsupported action.")

    if not action.enabled:
        message = action.reason or f"{action.label} action is disabled."
        return ObservatoryActionResult(
            action=action,
            status="skipped",
            message=message,
        )

    if action_name == "add":
        command = ["phlo", "services", "add", service.id]
    else:
        command = ["phlo", "services", action_name, "--service", service.id]
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        message = str(exc)
        return ObservatoryActionResult(
            action=action,
            status="failed",
            message=message,
            operation=ObservatoryOperation(
                id=request.action_id,
                name=action.label,
                kind=action.kind,
                status="failed",
                health=ObservatoryHealth(state="error", message=message),
                target=ObservatoryResourceRef(kind="service", id=service.id, label=service.name),
            ),
        )

    succeeded = result.returncode == 0
    message = (result.stdout or result.stderr or "").strip() or (
        f"{action.label} requested" if succeeded else f"{action.label} failed"
    )
    return ObservatoryActionResult(
        action=action,
        status="succeeded" if succeeded else "failed",
        message=message[-500:],
        operation=ObservatoryOperation(
            id=request.action_id,
            name=action.label,
            kind=action.kind,
            status="succeeded" if succeeded else "failed",
            health=ObservatoryHealth(state="ok" if succeeded else "error", message=message[-200:]),
            target=ObservatoryResourceRef(kind="service", id=service.id, label=service.name),
        ),
    )
