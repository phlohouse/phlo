"""Hook plugin pushing Phlo asset, lineage, and signal events to phlo-catalog.

Fail-open by design (``FailurePolicy.LOG``): if ``PHLO_CATALOG_URL`` is unset or
the catalogue service is unreachable, pipeline execution continues unaffected.

Pushes are grouped per asset so one unknown asset never drops the rest of a
run's events. An asset upsert replaces the asset's column list, so it is only
sent with columns the active ``table_store`` observed; when none were observed
the asset is created only if the catalogue does not know it yet.
"""

from __future__ import annotations

import logging
import threading
from collections import OrderedDict
from typing import Any

import httpx

from phlo.config.process import CoreProcessSettings
from phlo.config.settings import Settings
from phlo.hooks.events import (
    HookEvent,
    IngestionEvent,
    LineageEvent,
    QualityResultEvent,
    SchemaMigrationEvent,
    TransformEvent,
)
from phlo.plugins.base import PluginMetadata
from phlo.plugins.hooks import FailurePolicy, HookPlugin, HookRegistration

from phlo_catalog_plugin.client import CatalogClient, catalog_base_url, catalog_ingest_token


def _default_project_name() -> str:
    env_name = (CoreProcessSettings().phlo_project_name or Settings().phlo_project or "").strip()
    if env_name:
        return env_name
    try:
        from phlo.config.project import load_project_config

        cfg = load_project_config()
        name = str(cfg.get("name") or "").strip() if isinstance(cfg, dict) else ""
        if name:
            return name
    except Exception:
        pass
    return "default"


def build_asset_urn(asset_key: str, *, project: str | None = None) -> str:
    """Build canonical ``phlo:<project>:<namespace>.<name>`` URN from a Phlo asset key."""
    key = asset_key.strip()
    if key.startswith(("phlo:", "ext:")):
        return key
    proj = (project or _default_project_name()).strip()
    normalized = key.replace("/", ".")
    return f"phlo:{proj}:{normalized}"


def _split_namespace_name(asset_key: str) -> tuple[str, str]:
    normalized = asset_key.strip().replace("/", ".")
    if "." in normalized:
        namespace, name = normalized.rsplit(".", 1)
        return namespace, name
    return "", normalized


_CONTENT_ADDRESSED_PREFIXES = ("sha256:",)
_SUCCESS_STATUSES = {"success", "ok", "succeeded"}

logger = logging.getLogger(__name__)


def _is_content_addressed(node: str) -> bool:
    """Return whether a lineage node is a content-addressed run object, not a dataset."""
    return str(node).startswith(_CONTENT_ADDRESSED_PREFIXES)


def _active_table_store_name() -> str:
    """Return the name of the active ``table_store`` capability, or ``""``."""
    try:
        from phlo.capabilities import resolve_capability

        cap = resolve_capability("table_store")
    except Exception:
        return ""
    return str(getattr(cap, "name", "") or "") if cap is not None else ""


def _engine_from_producer(producer: str | None) -> str:
    """Map an event producer (``phlo-dlt``, ``phlo-sling``) to its engine name."""
    name = str(producer or "").strip()
    if name.startswith("phlo-"):
        name = name[len("phlo-") :]
    return "" if name == "phlo" else name


def _external_source_urn(identity: str) -> str:
    return f"ext:source:{identity}"


def _collapse_content_addressed(edges: list[tuple[str, str]]) -> list[tuple[str, str, bool]]:
    """Route lineage through content-addressed run objects (staged files) directly.

    Returns ``(upstream, downstream, upstream_is_external)``: an upstream that
    only fed content-addressed objects is an external source, not a Phlo asset.
    """
    incoming: dict[str, list[str]] = {}
    for upstream, downstream in edges:
        incoming.setdefault(str(downstream), []).append(str(upstream))

    def roots(node: str, seen: frozenset[str]) -> set[str]:
        found: set[str] = set()
        for parent in incoming.get(node, []):
            if parent in seen:
                continue
            if _is_content_addressed(parent):
                found |= roots(parent, seen | {parent})
            else:
                found.add(parent)
        return found

    out: dict[tuple[str, str], bool] = {}
    for upstream, downstream in edges:
        up, down = str(upstream), str(downstream)
        if _is_content_addressed(down):
            continue
        if _is_content_addressed(up):
            for root in roots(up, frozenset({up})):
                out.setdefault((root, down), True)
        else:
            out[(up, down)] = False
    return [(up, down, external) for (up, down), external in out.items()]


class _QualityLedger:
    """Merge per-check results of one run so the asset quality is the worst check."""

    def __init__(self, max_entries: int = 512) -> None:
        self._lock = threading.Lock()
        self._max = max_entries
        self._runs: OrderedDict[str, tuple[str | None, dict[str, bool]]] = OrderedDict()

    def record(
        self, urn: str, run_id: str | None, check_name: str, passed: bool
    ) -> dict[str, bool]:
        with self._lock:
            previous = self._runs.pop(urn, None)
            checks: dict[str, bool] = {}
            if previous is not None and run_id is not None and previous[0] == run_id:
                checks = dict(previous[1])
            checks[check_name] = passed
            self._runs[urn] = (run_id, checks)
            while len(self._runs) > self._max:
                self._runs.popitem(last=False)
            return dict(checks)


def _observe_table_columns(
    table_name: str,
    branch_name: str | None = None,
) -> list[dict[str, Any]]:
    """Best-effort column schema introspection via the active ``table_store`` capability."""
    try:
        from phlo.capabilities import resolve_capability

        cap = resolve_capability("table_store")
        if cap is None:
            return []
        provider = cap.provider
        observer = getattr(provider, "observe_table_schema", None)
        if not callable(observer):
            return []
        schema = observer(table_name=table_name, override_ref=branch_name)
        if schema is None:
            return []
        columns: list[dict[str, Any]] = []
        for idx, field in enumerate(schema, start=1):
            raw_meta = getattr(field, "metadata", None) or {}
            raw_doc = raw_meta.get(b"doc") or raw_meta.get("doc")
            doc: str | None = None
            if isinstance(raw_doc, bytes):
                doc = raw_doc.decode("utf-8", errors="replace")
            elif isinstance(raw_doc, str):
                doc = raw_doc
            columns.append(
                {
                    "name": str(field.name),
                    "data_type": str(field.type),
                    "nullable": bool(getattr(field, "nullable", True)),
                    "ordinal_position": idx,
                    "description": doc,
                }
            )
        return columns
    except Exception:
        return []


def _relations(container: Any) -> dict[str, str]:
    """Return the asset-key -> ``schema.table`` map an event may carry."""
    raw = container.get("relations") if isinstance(container, dict) else None
    if not isinstance(raw, dict):
        return {}
    return {str(k): str(v) for k, v in raw.items() if isinstance(v, str) and v}


def _status(raw: str | None) -> str:
    return "success" if str(raw or "").lower() in _SUCCESS_STATUSES else "failed"


def _quality_signal(urn: str, checks: list[dict[str, Any]]) -> dict[str, Any]:
    failed = [c.get("check_name") for c in checks if not bool(c.get("passed"))]
    return {
        "event_type": "catalog.signal.recorded",
        "data": {
            "urn": urn,
            "kind": "quality",
            "status": "failing" if failed else "passing",
            "payload": {
                "checks": checks,
                "failed_checks": failed,
                "check_count": len(checks),
            },
        },
    }


def _asset_upsert(
    *,
    urn: str,
    kind: str,
    name: str,
    namespace: str,
    engine: str,
    store: str,
    metadata: dict[str, Any] | None,
    columns: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "urn": urn,
        "kind": kind,
        "name": name,
        "namespace": namespace,
        "engine": engine,
        "store": store,
        "metadata": {k: v for k, v in (metadata or {}).items() if v is not None},
    }
    # Omitting ``columns`` marks the column list as unknown: the push only
    # creates the asset when it is missing, so known columns are never wiped.
    if columns:
        data["columns"] = list(columns)
    return {"event_type": "catalog.asset.upserted", "data": data}


def translate_hook_event(
    event: HookEvent,
    *,
    project: str | None = None,
    columns: list[dict[str, Any]] | dict[str, list[dict[str, Any]]] | None = None,
    store: str | None = None,
    quality_ledger: _QualityLedger | None = None,
) -> list[dict[str, Any]]:
    """Translate one Phlo hook event into zero or more phlo-catalog push events.

    ``columns`` maps model or table names to observed columns for transform
    events; for ingestion events it may be the observed column list itself.
    """
    corr = getattr(event, "correlation", None)
    asset_key = getattr(corr, "asset_key", None) or getattr(event, "asset_key", None)
    store_name = _active_table_store_name() if store is None else store

    if isinstance(event, IngestionEvent) and event.event_type == "ingestion.end":
        target = event.table_name or asset_key
        if not target:
            return []
        urn = build_asset_urn(str(target), project=project)
        namespace, name = _split_namespace_name(str(target))
        events_out: list[dict[str, Any]] = [
            _asset_upsert(
                urn=urn,
                kind="table",
                name=name,
                namespace=namespace or (event.group_name or ""),
                engine=_engine_from_producer(event.producer),
                store=store_name,
                metadata={
                    "group_name": event.group_name,
                    "branch_name": event.branch_name,
                    "asset_key": event.asset_key or None,
                },
                columns=columns if isinstance(columns, list) else None,
            ),
            {
                "event_type": "catalog.signal.recorded",
                "data": {
                    "urn": urn,
                    "kind": "last_run",
                    "status": _status(event.status),
                    "payload": {"status": event.status, **(event.metrics or {})},
                },
            },
        ]
        inline_checks = (
            (event.metrics or {}).get("quality_checks") if isinstance(event.metrics, dict) else None
        )
        if isinstance(inline_checks, list) and inline_checks:
            checks = [item for item in inline_checks if isinstance(item, dict)]
            if checks:
                events_out.append(_quality_signal(urn, checks))
        return events_out

    if isinstance(event, TransformEvent) and event.event_type == "transform.end":
        models = (
            list(event.model_names)
            if event.model_names
            else ([str(asset_key)] if asset_key else [])
        )
        if not models:
            return []
        observed = columns if isinstance(columns, dict) else {}
        relations = _relations(event.metrics)
        out: list[dict[str, Any]] = []
        for model in models:
            # Name the model by the table it builds, as ingestion and sync do.
            relation = relations.get(model, model)
            urn = build_asset_urn(relation, project=project)
            namespace, name = _split_namespace_name(relation)
            out.append(
                _asset_upsert(
                    urn=urn,
                    kind="model",
                    name=name,
                    namespace=namespace,
                    engine=event.tool or "",
                    store=store_name,
                    metadata={
                        "target": event.target,
                        "project_dir": event.project_dir,
                        "asset_key": model if relation != model else None,
                    },
                    columns=observed.get(model),
                )
            )
            out.append(
                {
                    "event_type": "catalog.signal.recorded",
                    "data": {
                        "urn": urn,
                        "kind": "last_run",
                        "status": _status(event.status),
                        "payload": {
                            "tool": event.tool,
                            "status": event.status,
                            **{k: v for k, v in (event.metrics or {}).items() if k != "relations"},
                        },
                    },
                }
            )
        return out

    if isinstance(event, QualityResultEvent):
        meta_table = (
            (event.metadata or {}).get("table") if isinstance(event.metadata, dict) else None
        )
        target = meta_table or asset_key
        if not target or str(target) == "__pipeline__":
            return []
        urn = build_asset_urn(str(target), project=project)
        result = {
            "check_name": event.check_name,
            "check_type": event.check_type,
            "passed": event.passed,
            "severity": event.severity,
        }
        run_id = getattr(corr, "run_id", None)
        if quality_ledger is not None:
            merged = quality_ledger.record(urn, run_id, event.check_name, event.passed)
            checks = [{"check_name": n, "passed": p} for n, p in merged.items()]
            checks = [result if c["check_name"] == event.check_name else c for c in checks]
        else:
            checks = [result]
        signal = _quality_signal(urn, checks)
        signal["data"]["payload"].update(
            {"last_check": {**result, **(event.metadata or {})}, "run_id": run_id}
        )
        return [signal]

    if isinstance(event, LineageEvent) and event.edges:
        out = []
        relations = _relations(event.metadata)
        edges = [
            (relations.get(str(up), str(up)), relations.get(str(down), str(down)))
            for up, down in event.edges
        ]
        for upstream, downstream, external in _collapse_content_addressed(edges):
            upstream_urn = (
                _external_source_urn(upstream)
                if external
                else build_asset_urn(upstream, project=project)
            )
            if external:
                out.append(
                    _asset_upsert(
                        urn=upstream_urn,
                        kind="source",
                        name=upstream,
                        namespace="",
                        engine=_engine_from_producer(event.producer),
                        store="",
                        metadata=None,
                        columns=None,
                    )
                )
            out.append(
                {
                    "event_type": "catalog.lineage.recorded",
                    "data": {
                        "upstream_urn": upstream_urn,
                        "downstream_urn": build_asset_urn(downstream, project=project),
                        "source": "phlo",
                    },
                }
            )
        return out

    if isinstance(event, SchemaMigrationEvent) and event.table_name:
        urn = build_asset_urn(event.table_name, project=project)
        return [
            {
                "event_type": "catalog.signal.recorded",
                "data": {
                    "urn": urn,
                    "kind": "contract",
                    "status": "passing"
                    if str(event.status or "").lower() in {"applied", "ok", "success"}
                    else str(event.status or "unknown"),
                    "payload": {
                        "classification": event.classification,
                        "change_count": event.change_count,
                    },
                },
            }
        ]

    return []


def _event_urn(payload: dict[str, Any]) -> str | None:
    data = payload.get("data") or {}
    return data.get("urn") or data.get("downstream_urn")


def _is_not_found(exc: Exception) -> bool:
    return isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 404


def push_translated_events(client: CatalogClient, payloads: list[dict[str, Any]]) -> None:
    """Push translated events grouped per asset, isolating unknown assets.

    The catalogue applies a batch in order and stops at the first unknown
    asset, so each asset's events go in their own request. An upsert without
    ``columns`` is only sent when the catalogue answers 404 for that asset.
    Lineage to an asset the catalogue has not seen yet is skipped and logged.
    """
    groups: OrderedDict[str, list[dict[str, Any]]] = OrderedDict()
    lineage: list[dict[str, Any]] = []
    for payload in payloads:
        if payload.get("event_type") == "catalog.lineage.recorded":
            lineage.append(payload)
            continue
        groups.setdefault(str(_event_urn(payload)), []).append(payload)

    for group in groups.values():
        create_if_missing = [
            p
            for p in group
            if p["event_type"] == "catalog.asset.upserted" and "columns" not in p["data"]
        ]
        first_try = [p for p in group if p not in create_if_missing]
        if not first_try:
            first_try = create_if_missing
            create_if_missing = []
        try:
            client.push_events(first_try)
        except Exception as exc:
            if not (_is_not_found(exc) and create_if_missing):
                raise
            client.push_events(create_if_missing + first_try)

    for edge in lineage:
        try:
            client.push_events([edge])
        except Exception as exc:
            if not _is_not_found(exc):
                raise
            logger.info(
                "phlo-catalog: skipped lineage %s -> %s: %s",
                edge["data"].get("upstream_urn"),
                edge["data"].get("downstream_urn"),
                exc.response.text if isinstance(exc, httpx.HTTPStatusError) else exc,
            )


class CatalogHookPlugin(HookPlugin):
    """Push Phlo pipeline lifecycle events to phlo-catalog."""

    def __init__(self, client: CatalogClient | None = None) -> None:
        self._client = client
        self._quality = _QualityLedger()

    @property
    def metadata(self) -> PluginMetadata:
        return PluginMetadata(
            name="catalog",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Push Phlo asset, lineage, and signal events to phlo-catalog",
        )

    def get_hooks(self) -> list[HookRegistration]:
        return [
            HookRegistration(
                hook_name="catalog_events",
                handler=self._handle,
                failure_policy=FailurePolicy.LOG,
            )
        ]

    def _resolve_client(self) -> CatalogClient | None:
        if self._client is not None:
            return self._client
        base = catalog_base_url()
        if not base:
            return None
        return CatalogClient(base, token=catalog_ingest_token())

    def _handle(self, event: HookEvent) -> None:
        client = self._resolve_client()
        if client is None:
            return
        observed: list[dict[str, Any]] | dict[str, list[dict[str, Any]]] | None = None
        if (
            isinstance(event, IngestionEvent)
            and event.event_type == "ingestion.end"
            and event.table_name
        ):
            observed = _observe_table_columns(event.table_name, event.branch_name)
        elif isinstance(event, TransformEvent) and event.event_type == "transform.end":
            # A transform may report the ``schema.table`` each model builds;
            # otherwise only a qualified model name can be looked up.
            relations = _relations(event.metrics)
            observed = {}
            for model in event.model_names:
                relation = relations.get(model) or (model if "." in model else None)
                if isinstance(relation, str) and (cols := _observe_table_columns(relation)):
                    observed[model] = cols
        payloads = translate_hook_event(event, columns=observed, quality_ledger=self._quality)
        if payloads:
            push_translated_events(client, payloads)
