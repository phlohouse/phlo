"""Hook plugin pushing phlo asset, lineage, and signal events to phlo-catalog.

Fail-open by design (``FailurePolicy.LOG``): if ``PHLO_CATALOG_URL`` is unset or
the catalogue service is unreachable, pipeline execution continues unaffected.

Each hook event goes to the catalogue as one batch; the catalogue applies every
event on its own and reports the ones it could not apply, which are logged.
A field an upsert leaves out keeps its stored value, so columns are only sent
when the active ``table_store`` observed them. Descriptions, owners, ``pii``
columns, column docs and masks come from the project's asset declarations
(see :mod:`phlo_catalog_plugin.asset_facts`). Lineage is sent as the complete
upstream set of each downstream asset, so an input a model stops reading
disappears from the catalogue.
"""

from __future__ import annotations

import logging
import threading
from collections import OrderedDict
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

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

from phlo_catalog_plugin.asset_facts import (
    AssetFacts,
    column_masks,
    enrich_columns,
    registered_asset_facts,
)
from phlo_catalog_plugin.client import CatalogClient, catalog_base_url, catalog_ingest_token

if TYPE_CHECKING:
    from collections.abc import Callable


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
    """Build canonical ``phlo:<project>:<namespace>.<name>`` URN from a phlo asset key."""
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
    only fed content-addressed objects is an external source, not a phlo asset.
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


def _tables_read(metadata: Any, upstream: str, downstream: str) -> list[str]:
    """Return the tables ``downstream`` read from what ``upstream`` wrote, when the event says.

    One load can write several tables, so the asset alone does not name the table.
    """
    readers = metadata.get("tables_read") if isinstance(metadata, dict) else None
    tables = (readers or {}).get(downstream, {}).get(upstream)
    return [str(table) for table in tables or ()]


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
    facts: AssetFacts | None = None,
    masks: dict[str, str] | None = None,
) -> dict[str, Any]:
    merged = {k: v for k, v in (metadata or {}).items() if v is not None}
    if facts is not None:
        merged.update(facts.metadata)
        if facts.group and "group_name" not in merged:
            merged["group_name"] = facts.group
        merged.setdefault("asset_key", facts.asset_key)
    data: dict[str, Any] = {"urn": urn, "kind": facts.kind if facts else kind, "name": name}
    # A field left out keeps what the catalogue has, so an engine or store
    # this process cannot name never blanks one another process reported.
    for field_name, value in (("namespace", namespace), ("engine", engine), ("store", store)):
        if value:
            data[field_name] = value
    if facts is not None and facts.description:
        data["description"] = facts.description
    if merged:
        data["metadata"] = merged
    if columns:
        data["columns"] = enrich_columns(list(columns), facts, masks or {})
    return {"event_type": "catalog.asset.upserted", "data": data}


@dataclass
class _Translation:
    """What translating one hook event needs besides the event."""

    project: str | None
    columns: Any
    store_name: str
    quality_ledger: _QualityLedger | None
    facts: dict[str, AssetFacts]
    mask_for: Callable[[str], dict[str, str]]
    corr: Any
    asset_key: str | None

    def facts_for(self, *names: Any) -> AssetFacts | None:
        for item in names:
            if item and (found := self.facts.get(str(item))) is not None:
                return found
        return None

    def relation_of(self, asset_key: Any, relations: dict[str, str]) -> str:
        """The table of an asset: as the event says, or else as its declaration does."""
        key = str(asset_key)
        found = self.facts.get(key)
        return relations.get(key) or (found.relation if found is not None else key)


def _ingestion_events(event: IngestionEvent, ctx: _Translation) -> list[dict[str, Any]]:
    project = ctx.project
    columns = ctx.columns
    store_name = ctx.store_name
    asset_key = ctx.asset_key
    facts_for = ctx.facts_for
    mask_for = ctx.mask_for
    target = event.table_name or asset_key
    if not target:
        return []
    urn = build_asset_urn(str(target), project=project)
    namespace, name = _split_namespace_name(str(target))
    asset_facts = facts_for(target, event.asset_key, asset_key)
    observed_columns = columns if isinstance(columns, list) else None
    events_out: list[dict[str, Any]] = [
        _asset_upsert(
            urn=urn,
            kind="table",
            name=name,
            namespace=namespace or (event.group_name or ""),
            engine=_engine_from_producer(event.producer),
            store=store_name,
            # Run context (such as the branch) goes on the run signal, so
            # the asset's own fields match what `phlo catalog sync` sends.
            metadata={
                "group_name": event.group_name,
                "asset_key": event.asset_key or None,
            },
            columns=observed_columns,
            facts=asset_facts,
            masks=mask_for(str(target)) if observed_columns else None,
        ),
        {
            "event_type": "catalog.signal.recorded",
            "data": {
                "urn": urn,
                "kind": "last_run",
                "status": _status(event.status),
                "payload": {
                    "status": event.status,
                    **({"branch_name": event.branch_name} if event.branch_name else {}),
                    **(event.metrics or {}),
                },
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


def _transform_events(event: TransformEvent, ctx: _Translation) -> list[dict[str, Any]]:
    project = ctx.project
    columns = ctx.columns
    store_name = ctx.store_name
    asset_key = ctx.asset_key
    facts_for = ctx.facts_for
    mask_for = ctx.mask_for
    models = (
        list(event.model_names) if event.model_names else ([str(asset_key)] if asset_key else [])
    )
    if not models:
        return []
    observed = columns if isinstance(columns, dict) else {}
    relations = _relations(event.metrics)
    out: list[dict[str, Any]] = []
    for model in models:
        # Name the model by the table it builds, as ingestion and sync do.
        relation = ctx.relation_of(model, relations)
        urn = build_asset_urn(relation, project=project)
        namespace, name = _split_namespace_name(relation)
        model_facts = facts_for(relation, model)
        model_columns = observed.get(model)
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
                columns=model_columns,
                facts=model_facts,
                masks=mask_for(relation) if model_columns else None,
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
                        **{
                            k: v
                            for k, v in (event.metrics or {}).items()
                            if k not in {"relations", "quality_checks"}
                        },
                    },
                },
            }
        )
        if model_facts is not None and not model_facts.deps:
            # A lineage event names only models that read something, so a
            # model declared to read nothing clears its lineage here.
            out.append(
                {
                    "event_type": "catalog.lineage.replaced",
                    "data": {"downstream_urn": urn, "source": "phlo", "upstreams": []},
                }
            )
    checks_of = (event.metrics or {}).get("quality_checks")
    for key, checks in (checks_of if isinstance(checks_of, dict) else {}).items():
        urn = build_asset_urn(ctx.relation_of(key, relations), project=project)
        out.append(_quality_signal(urn, [check for check in checks if isinstance(check, dict)]))
    return out


def _quality_events(event: QualityResultEvent, ctx: _Translation) -> list[dict[str, Any]]:
    project = ctx.project
    corr = ctx.corr
    asset_key = ctx.asset_key
    quality_ledger = ctx.quality_ledger
    meta_table = (event.metadata or {}).get("table") if isinstance(event.metadata, dict) else None
    target = meta_table or asset_key
    if not target or str(target) == "__pipeline__":
        return []
    urn = build_asset_urn(ctx.relation_of(target, {}), project=project)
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


def _lineage_events(event: LineageEvent, ctx: _Translation) -> list[dict[str, Any]]:
    project = ctx.project
    corr = ctx.corr
    out = []
    relations = _relations(event.metadata)
    edges = [
        (table, relations.get(str(down), str(down)))
        for up, down in event.edges
        for table in _tables_read(event.metadata, str(up), str(down))
        or [relations.get(str(up), str(up))]
    ]
    upstreams: OrderedDict[str, list[str]] = OrderedDict()
    for upstream, downstream, external in _collapse_content_addressed(edges):
        upstream_urn = (
            _external_source_urn(upstream)
            if external
            else build_asset_urn(ctx.relation_of(upstream, {}), project=project)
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
        # An outside source can share its name with an asset, so only the ends that
        # are assets are looked up among the declarations.
        table = ctx.relation_of(downstream, {})
        found = upstreams.setdefault(build_asset_urn(table, project=project), [])
        if upstream_urn not in found:
            found.append(upstream_urn)
    run_id = getattr(corr, "run_id", None)
    for downstream_urn, upstream_urns in upstreams.items():
        data: dict[str, Any] = {
            "downstream_urn": downstream_urn,
            "source": "phlo",
            "upstreams": [{"urn": urn} for urn in upstream_urns],
        }
        if run_id:
            data["run_id"] = str(run_id)
        out.append({"event_type": "catalog.lineage.replaced", "data": data})
    return out


def _schema_events(event: SchemaMigrationEvent, ctx: _Translation) -> list[dict[str, Any]]:
    project = ctx.project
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


def translate_hook_event(
    event: HookEvent,
    *,
    project: str | None = None,
    columns: list[dict[str, Any]] | dict[str, list[dict[str, Any]]] | None = None,
    store: str | None = None,
    quality_ledger: _QualityLedger | None = None,
    facts: dict[str, AssetFacts] | None = None,
    masks: Any = None,
) -> list[dict[str, Any]]:
    """Translate one phlo hook event into zero or more phlo-catalog push events.

    ``columns`` maps model or table names to observed columns for transform
    events; for ingestion events it may be the observed column list itself.
    ``facts`` indexes asset declarations by relation and asset key; ``masks``
    maps a relation to its masked columns (defaults to ``access_policies``).
    """
    if not _is_catalogued(event):
        return []
    corr = getattr(event, "correlation", None)
    ctx = _Translation(
        project=project,
        columns=columns,
        store_name=_active_table_store_name() if store is None else store,
        quality_ledger=quality_ledger,
        facts=facts or {},
        mask_for=masks if callable(masks) else column_masks,
        corr=corr,
        asset_key=getattr(corr, "asset_key", None) or getattr(event, "asset_key", None),
    )

    if isinstance(event, IngestionEvent) and event.event_type == "ingestion.end":
        return _ingestion_events(event, ctx)
    if isinstance(event, TransformEvent) and event.event_type == "transform.end":
        return _transform_events(event, ctx)
    if isinstance(event, QualityResultEvent):
        return _quality_events(event, ctx)
    if isinstance(event, LineageEvent) and event.edges:
        return _lineage_events(event, ctx)
    if isinstance(event, SchemaMigrationEvent) and event.table_name:
        return _schema_events(event, ctx)
    return []


def _is_catalogued(event: HookEvent) -> bool:
    """Return whether ``translate_hook_event`` can turn this event into catalogue events."""
    if isinstance(event, IngestionEvent):
        return event.event_type == "ingestion.end"
    if isinstance(event, TransformEvent):
        return event.event_type == "transform.end"
    if isinstance(event, LineageEvent):
        return bool(event.edges)
    if isinstance(event, SchemaMigrationEvent):
        return bool(event.table_name)
    return isinstance(event, QualityResultEvent)


def push_translated_events(client: CatalogClient, payloads: list[dict[str, Any]]) -> None:
    """Push one hook event's catalogue events as one batch and log any it refused.

    The catalogue applies each event on its own (an unknown lineage end becomes
    a placeholder asset), so one bad event never drops the rest.
    """
    if not payloads:
        return
    result = client.push_events(payloads)
    for error in (result or {}).get("errors") or []:
        index = error.get("index") if isinstance(error, dict) else None
        event_type = (
            payloads[index].get("event_type")
            if isinstance(index, int) and 0 <= index < len(payloads)
            else "event"
        )
        logger.warning(
            "phlo-catalog: %s not applied: %s",
            event_type,
            error.get("message") if isinstance(error, dict) else error,
        )


class CatalogHookPlugin(HookPlugin):
    """Push phlo pipeline lifecycle events to phlo-catalog."""

    def __init__(self, client: CatalogClient | None = None) -> None:
        self._client = client
        self._quality = _QualityLedger()

    @property
    def metadata(self) -> PluginMetadata:
        return PluginMetadata(
            name="catalog",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Push phlo asset, lineage, and signal events to phlo-catalog",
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
        # Every hook event reaches this handler, log events included; only a
        # few kinds become catalogue events, and resolving the client builds
        # settings, so decide first.
        if not _is_catalogued(event):
            return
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
        payloads = translate_hook_event(
            event,
            columns=observed,
            quality_ledger=self._quality,
            facts=registered_asset_facts(),
        )
        if payloads:
            push_translated_events(client, payloads)
