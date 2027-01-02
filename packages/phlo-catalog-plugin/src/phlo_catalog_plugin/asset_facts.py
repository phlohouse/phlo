"""What the project's own asset declarations say about each catalogue asset.

Every engine registers its assets as ``asset`` capability specs (``AssetSpec``),
so the catalogue reads descriptions, owners, contracts, ``pii`` columns, column
docs and upstream assets from there instead of asking any one engine. The
table an asset builds comes from its declared relation (``phlo/relation``, or
``schema`` and ``table``); an asset that names no table is not catalogued.
Column masks come from ``access_policies`` in ``phlo.yaml``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from phlo.capabilities.asset_roles import is_transform

# Declared asset metadata the catalogue keeps as technical metadata.
_KEPT_METADATA = {
    "owner": "owner",
    "consumers": "consumers",
    "sla": "sla",
    "phlo/layer": "layer",
    "phlo/retention": "retention",
    "freshness_hours": "freshness_hours",
}
_MASK_LABEL_LENGTH = 40


@dataclass(frozen=True)
class AssetFacts:
    """One asset as its declaration describes it."""

    asset_key: str
    relation: str
    kind: str
    description: str | None
    group: str | None
    metadata: dict[str, Any]
    pii: dict[str, str] = field(default_factory=dict)
    column_descriptions: dict[str, str] = field(default_factory=dict)
    deps: tuple[str, ...] = ()


def _relation(metadata: Mapping[str, Any]) -> str | None:
    relation = metadata.get("phlo/relation")
    if isinstance(relation, str) and relation.strip():
        return relation.strip()
    schema = metadata.get("schema") or metadata.get("namespace")
    table = metadata.get("table") or metadata.get("table_name")
    if isinstance(schema, str) and isinstance(table, str) and schema and table:
        return table if "." in table else f"{schema}.{table}"
    return None


def _column_descriptions(metadata: Mapping[str, Any]) -> dict[str, str]:
    columns = metadata.get("phlo/column_schema")
    out: dict[str, str] = {}
    if isinstance(columns, list):
        for column in columns:
            if not isinstance(column, Mapping):
                continue
            name, text = column.get("name"), column.get("description")
            if isinstance(name, str) and isinstance(text, str) and text.strip():
                out[name] = text.strip()
    return out


def facts_from_specs(specs: Iterable[Any]) -> dict[str, AssetFacts]:
    """Index each table-building asset by its relation and by its asset key."""
    specs = list(specs)
    relation_of: dict[str, str] = {}
    for spec in specs:
        metadata = getattr(spec, "metadata", None)
        if isinstance(metadata, Mapping) and (relation := _relation(metadata)):
            relation_of[str(spec.key)] = relation

    out: dict[str, AssetFacts] = {}
    for spec in specs:
        key = str(spec.key)
        relation = relation_of.get(key)
        if relation is None:
            continue
        metadata = dict(spec.metadata)
        pii = metadata.get("pii")
        facts = AssetFacts(
            asset_key=key,
            relation=relation,
            kind="model" if is_transform(spec) else "table",
            description=(spec.description or "").strip() or None,
            group=spec.group,
            metadata={
                target: metadata[source]
                for source, target in _KEPT_METADATA.items()
                if metadata.get(source) not in (None, "", [], {})
            },
            pii={str(k): str(v) for k, v in pii.items()} if isinstance(pii, Mapping) else {},
            column_descriptions=_column_descriptions(metadata),
            deps=tuple(
                dict.fromkeys(
                    relation_of.get(str(dep), str(dep))
                    for dep in (spec.deps or [])
                    if str(dep) != key
                )
            ),
        )
        out[relation] = facts
        out.setdefault(key, facts)
    return out


def registered_asset_facts() -> dict[str, AssetFacts]:
    """Facts for the assets registered in this process, or ``{}``."""
    try:
        from phlo.capabilities.registry import get_capability_registry
        from phlo.config.env import resolve_project_root
        from phlo.descriptions import described
        from phlo.domains import domains_of_specs

        specs = list(get_capability_registry().list("asset"))
        found = facts_from_specs(specs)
        root = resolve_project_root()
        domains = domains_of_specs(root, specs)
        for facts in found.values():
            if domain := domains.get(facts.asset_key):
                facts.metadata["domain"] = domain
            # What a person named in Observatory wins over the code, there and here.
            said = described(root, facts.relation, facts.asset_key)
            if said is not None and said.owner:
                facts.metadata["owner"] = said.owner
            if said is not None and said.freshness_hours:
                facts.metadata["freshness_hours"] = said.freshness_hours
                if isinstance(sla := facts.metadata.get("sla"), Mapping):
                    facts.metadata["sla"] = {**sla, "freshness_hours": said.freshness_hours}
        return found
    except Exception:
        return {}


def column_masks(relation: str, project_config: Mapping[str, Any] | None = None) -> dict[str, str]:
    """Column name to a short label of the ``access_policies`` mask hiding it."""
    try:
        from phlo.security.access_policy import is_emptied, policy_for_table
        from phlo.security.labelled import parse_access_policies

        if project_config is None:
            from phlo.config.env import resolve_project_root
            from phlo.config.project import load_project_config

            project_config = load_project_config(resolve_project_root())
        policies = parse_access_policies(project_config or {})
    except Exception:
        return {}
    if "." not in relation:
        return {}
    schema, table = relation.rsplit(".", 1)
    schema = schema.rsplit(".", 1)[-1]
    entry = policy_for_table(policies, schema, table)
    if entry is None:
        return {}
    shown = {
        column: "NULL" if is_emptied(mask) else mask
        for column, mask in entry.column_masks.items()
        if column not in entry.because or entry.because[column].expected
    }
    return {
        column: (mask if len(mask) <= _MASK_LABEL_LENGTH else mask[: _MASK_LABEL_LENGTH - 1] + "…")
        for column, mask in shown.items()
    }


def enrich_columns(
    columns: list[dict[str, Any]],
    facts: AssetFacts | None,
    masks: Mapping[str, str],
) -> list[dict[str, Any]]:
    """Add declared column docs, ``pii`` classification and masks to observed columns."""
    out: list[dict[str, Any]] = []
    for column in columns:
        column = dict(column)
        name = str(column.get("name"))
        if facts is not None:
            if not column.get("description") and name in facts.column_descriptions:
                column["description"] = facts.column_descriptions[name]
            if name in facts.pii:
                column["classification"] = "pii"
                column["tags"] = sorted({*column.get("tags", []), f"pii:{facts.pii[name]}"})
        if name in masks:
            column["masked_by"] = masks[name]
        out.append(column)
    return out
