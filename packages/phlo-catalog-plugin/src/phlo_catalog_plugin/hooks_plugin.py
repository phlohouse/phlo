"""Hook plugin pushing Phlo asset, lineage, and signal events to phlo-catalog.

Fail-open by design (``FailurePolicy.LOG``): if ``PHLO_CATALOG_URL`` is unset or
the catalogue service is unreachable, pipeline execution continues unaffected.
"""

from __future__ import annotations

import os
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


def build_asset_urn(asset_key: str, *, project: str | None = None) -> str:
    """Build canonical ``phlo:<project>:<namespace>.<name>`` URN from a Phlo asset key."""
    key = asset_key.strip()
    if key.startswith(("phlo:", "ext:")):
        return key
    proj = (project or os.environ.get("PHLO_PROJECT_NAME") or "default").strip()
    normalized = key.replace("/", ".")
    return f"phlo:{proj}:{normalized}"


def _split_namespace_name(asset_key: str) -> tuple[str, str]:
    normalized = asset_key.strip().replace("/", ".")
    if "." in normalized:
        namespace, name = normalized.rsplit(".", 1)
        return namespace, name
    return "", normalized


def translate_hook_event(
    event: HookEvent,
    *,
    project: str | None = None,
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
        return [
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
        if not asset_key or str(asset_key) == "__pipeline__":
            return []
        urn = build_asset_urn(str(asset_key), project=project)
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
        payloads = translate_hook_event(event)
        if payloads:
            client.push_events(payloads)
