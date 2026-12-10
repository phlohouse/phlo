"""Hook plugin pushing Phlo asset, lineage, and signal events to phlo-catalog.

Fail-open by design (``FailurePolicy.LOG``): if ``PHLO_CATALOG_URL`` is unset or
the catalogue service is unreachable, pipeline execution continues unaffected.
"""

from __future__ import annotations

from typing import Any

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
from phlo_catalog_plugin.settings import get_catalog_settings


def _default_project_name() -> str:
    cfg_settings = get_catalog_settings()
    env_name = (cfg_settings.phlo_project_name or cfg_settings.phlo_project or "").strip()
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


def translate_hook_event(
    event: HookEvent,
    *,
    project: str | None = None,
    columns: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Translate one Phlo hook event into zero or more phlo-catalog push events."""
    corr = getattr(event, "correlation", None)
    asset_key = getattr(corr, "asset_key", None) or getattr(event, "asset_key", None)

    if isinstance(event, IngestionEvent) and event.event_type == "ingestion.end":
        target = event.table_name or asset_key
        if not target:
            return []
        urn = build_asset_urn(str(target), project=project)
        namespace, name = _split_namespace_name(str(target))
        status = (
            "success"
            if str(event.status or "").lower() in {"success", "ok", "succeeded"}
            else "failed"
        )
        events_out: list[dict[str, Any]] = [
            {
                "event_type": "catalog.asset.upserted",
                "data": {
                    "urn": urn,
                    "kind": "table",
                    "name": name,
                    "namespace": namespace or (event.group_name or ""),
                    "engine": "dlt",
                    "store": "iceberg",
                    "metadata": {"group_name": event.group_name, "branch_name": event.branch_name},
                    "columns": list(columns) if columns else [],
                },
            },
            {
                "event_type": "catalog.signal.recorded",
                "data": {
                    "urn": urn,
                    "kind": "last_run",
                    "status": status,
                    "payload": {"status": event.status, **(event.metrics or {})},
                },
            },
        ]
        inline_checks = (
            (event.metrics or {}).get("quality_checks") if isinstance(event.metrics, dict) else None
        )
        if isinstance(inline_checks, list) and inline_checks:
            all_passed = all(
                bool(item.get("passed")) for item in inline_checks if isinstance(item, dict)
            )
            first_name = (
                inline_checks[0].get("check_name") if isinstance(inline_checks[0], dict) else None
            )
            events_out.append(
                {
                    "event_type": "catalog.signal.recorded",
                    "data": {
                        "urn": urn,
                        "kind": "quality",
                        "status": "passing" if all_passed else "failing",
                        "payload": {"check_name": first_name, "checks": inline_checks},
                    },
                }
            )
        return events_out

    if isinstance(event, TransformEvent) and event.event_type == "transform.end":
        models = (
            list(event.model_names)
            if event.model_names
            else ([str(asset_key)] if asset_key else [])
        )
        if not models:
            return []
        status = (
            "success"
            if str(event.status or "").lower() in {"success", "ok", "succeeded"}
            else "failed"
        )
        out: list[dict[str, Any]] = []
        for model in models:
            urn = build_asset_urn(model, project=project)
            namespace, name = _split_namespace_name(model)
            out.append(
                {
                    "event_type": "catalog.asset.upserted",
                    "data": {
                        "urn": urn,
                        "kind": "model",
                        "name": name,
                        "namespace": namespace,
                        "engine": event.tool or "dbt",
                        "store": event.target or "",
                    },
                }
            )
            out.append(
                {
                    "event_type": "catalog.signal.recorded",
                    "data": {
                        "urn": urn,
                        "kind": "last_run",
                        "status": status,
                        "payload": {
                            "tool": event.tool,
                            "status": event.status,
                            **(event.metrics or {}),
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
        return [
            {
                "event_type": "catalog.signal.recorded",
                "data": {
                    "urn": urn,
                    "kind": "quality",
                    "status": "passing" if event.passed else "failing",
                    "payload": {
                        "check_name": event.check_name,
                        "check_type": event.check_type,
                        "passed": event.passed,
                        "severity": event.severity,
                        **(event.metadata or {}),
                    },
                },
            }
        ]

    if isinstance(event, LineageEvent) and event.edges:
        out = []
        for upstream, downstream in event.edges:
            out.append(
                {
                    "event_type": "catalog.lineage.recorded",
                    "data": {
                        "upstream_urn": build_asset_urn(str(upstream), project=project),
                        "downstream_urn": build_asset_urn(str(downstream), project=project),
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


class CatalogHookPlugin(HookPlugin):
    """Push Phlo pipeline lifecycle events to phlo-catalog."""

    def __init__(self, client: CatalogClient | None = None) -> None:
        self._client = client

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
        observed_columns: list[dict[str, Any]] | None = None
        if (
            isinstance(event, IngestionEvent)
            and event.event_type == "ingestion.end"
            and event.table_name
        ):
            observed_columns = _observe_table_columns(event.table_name, event.branch_name)
        payloads = translate_hook_event(event, columns=observed_columns)
        if payloads:
            client.push_events(payloads)
