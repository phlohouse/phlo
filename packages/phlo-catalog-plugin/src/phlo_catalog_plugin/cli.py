"""CLI commands for phlo-catalog (`phlo catalog sync`, `export-yaml`, `status`)."""

from __future__ import annotations

import json
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import click
import httpx
from phlo.capabilities import resolve_capability
from phlo.cli.output import echo_json, json_option, user_error

from phlo_catalog_plugin.asset_facts import AssetFacts, column_masks, registered_asset_facts
from phlo_catalog_plugin.client import (
    CatalogClient,
    catalog_base_url,
    catalog_ingest_token,
    default_catalog_url,
)
from phlo_catalog_plugin.hooks_plugin import _asset_upsert, _observe_table_columns, build_asset_urn


def _client_from_options(url: str | None, token: str | None) -> CatalogClient:
    resolved_url = (url or catalog_base_url() or default_catalog_url()).rstrip("/")
    resolved_token = token or catalog_ingest_token()
    return CatalogClient(resolved_url, token=resolved_token)


@contextmanager
def _asking(client: CatalogClient) -> Generator[None]:
    """Say in one line why phlo-catalog could not be asked."""
    try:
        yield
    except httpx.HTTPStatusError as exc:
        raise user_error(
            f"phlo-catalog at {client.base_url} answered {exc.response.status_code} "
            f"{exc.response.reason_phrase}",
            details=[text] if (text := exc.response.text.strip()[:500]) else None,
            reason_code="catalog_refused",
        ) from exc
    except httpx.RequestError as exc:
        raise user_error(
            f"phlo-catalog does not answer at {client.base_url}: {exc}",
            details=["Start it, or name its address with --url or PHLO_CATALOG_URL."],
            reason_code="catalog_unreachable",
        ) from exc


def _load_project_assets() -> dict[str, AssetFacts]:
    """Register the installed capabilities and the project's workflows; return their facts."""
    try:
        from phlo.application.discovery import discover_capabilities

        discover_capabilities()
    except Exception:
        pass
    try:
        from phlo.orchestrators.selection import get_active_orchestrator

        get_active_orchestrator().load_user_workflows()
    except Exception as exc:
        click.echo(f"Project workflows not loaded ({exc}); declared metadata is skipped.", err=True)
    return registered_asset_facts()


def _discover_table_store_assets(
    project: str | None = None,
    seen_urns: set[str] | None = None,
    ref: str | None = None,
    facts: dict[str, AssetFacts] | None = None,
) -> list[dict[str, Any]]:
    """Discover live tables and columns from the active ``table_store`` capability.

    Each table is described by the asset that declares it, when one does.
    """
    facts = facts or {}
    cap = resolve_capability("table_store")
    if cap is None:
        return []
    provider = getattr(cap, "provider", None)
    if provider is None or not callable(getattr(provider, "list_namespaces", None)):
        return []
    discovered: list[dict[str, Any]] = []
    seen = seen_urns if seen_urns is not None else set()
    store_name = str(getattr(cap, "name", "") or "")
    resolved_ref = ref or getattr(provider, "ref", None) or "main"
    try:
        namespaces = list(provider.list_namespaces(ref=resolved_ref) or [])
    except TypeError:
        namespaces = list(provider.list_namespaces() or [])
    except Exception:
        return []
    for raw_ns in namespaces:
        ns = ".".join(raw_ns) if isinstance(raw_ns, (tuple, list)) else str(raw_ns)
        if not ns:
            continue
        try:
            tables = list(provider.list_tables(namespace=ns, ref=resolved_ref) or [])
        except TypeError:
            tables = list(provider.list_tables(namespace=ns) or [])
        except Exception:
            continue
        for raw_tbl in tables:
            tbl = raw_tbl[-1] if isinstance(raw_tbl, (tuple, list)) else str(raw_tbl)
            full_name = f"{ns}.{tbl}" if "." not in tbl else tbl
            urn = build_asset_urn(full_name, project=project)
            if urn in seen:
                continue
            seen.add(urn)
            columns = _observe_table_columns(full_name, branch_name=resolved_ref)
            discovered.append(
                _asset_upsert(
                    urn=urn,
                    kind="table",
                    name=full_name.rsplit(".", 1)[-1],
                    namespace=full_name.rsplit(".", 1)[0] if "." in full_name else ns,
                    engine="",
                    store=store_name,
                    metadata=None,
                    columns=columns,
                    facts=facts.get(full_name),
                    masks=column_masks(full_name) if columns else None,
                )["data"]
            )
    return discovered


def _declared_lineage(
    facts: dict[str, AssetFacts], known_urns: set[str], project: str | None
) -> list[dict[str, Any]]:
    """Edges from each catalogued asset to the assets it declares it reads."""
    edges: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for item in facts.values():
        downstream = build_asset_urn(item.relation, project=project)
        if downstream not in known_urns:
            continue
        for dep in item.deps:
            upstream = build_asset_urn(dep, project=project)
            if (upstream, downstream) in seen or upstream == downstream:
                continue
            seen.add((upstream, downstream))
            edges.append({"upstream_urn": upstream, "downstream_urn": downstream, "source": "phlo"})
    return edges


@click.group(name="catalog", help="Manage and synchronize the Phlo data catalogue.")
def catalog_group() -> None:
    """Phlo data catalogue CLI commands."""


@catalog_group.command("status")
@click.option("--url", default=None, help="Override PHLO_CATALOG_URL.")
@click.option("--token", default=None, help="Override PHLO_CATALOG_INGEST_TOKEN.")
@json_option
def catalog_status(output_json: bool, url: str | None, token: str | None) -> None:
    """Check phlo-catalog health."""
    client = _client_from_options(url, token)
    with _asking(client):
        health = client.healthz()
    if output_json:
        echo_json(health)
    else:
        click.echo(json.dumps(health, indent=2))


@catalog_group.command("sync")
@click.option("--url", default=None, help="Override PHLO_CATALOG_URL.")
@click.option("--token", default=None, help="Override PHLO_CATALOG_INGEST_TOKEN.")
@click.option("--project", default=None, help="Project name used in phlo:<project>:... URNs.")
@click.option("--ref", default=None, help="Table-store branch/ref to inspect (defaults to main).")
@click.option("--prune/--no-prune", default=False, help="Soft-delete missing phlo:* assets.")
@json_option
def catalog_sync(
    output_json: bool,
    url: str | None,
    token: str | None,
    project: str | None,
    ref: str | None,
    prune: bool,
) -> None:
    """Push every table the active table store lists to phlo-catalog (idempotent).

    Descriptions, owners, contracts, ``pii`` columns, column docs, masks and
    upstream assets come from the project's asset declarations.
    """
    client = _client_from_options(url, token)
    facts = _load_project_assets()
    assets = _discover_table_store_assets(project=project, ref=ref, facts=facts)
    lineage = _declared_lineage(facts, {asset["urn"] for asset in assets}, project)
    with _asking(client):
        result = client.sync(assets=assets, lineage=lineage, prune_missing=prune)
    if output_json:
        echo_json(result)
    else:
        click.echo(json.dumps(result, indent=2))
    if result.get("errors"):
        raise SystemExit(1)


@catalog_group.command("export-yaml")
@click.option("--url", default=None, help="Override PHLO_CATALOG_URL.")
@click.option("--token", default=None, help="Override PHLO_CATALOG_INGEST_TOKEN.")
@click.option(
    "-o", "--output", type=click.Path(path_type=Path), default=None, help="Output file path."
)
@json_option
def catalog_export_yaml(
    output_json: bool, url: str | None, token: str | None, output: Path | None
) -> None:
    """Export human-owned catalogue metadata (descriptions, owners, tags, terms) as YAML."""
    client = _client_from_options(url, token)
    with _asking(client):
        yaml_text = client.export_yaml()
    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(yaml_text, encoding="utf-8")
        if output_json:
            echo_json({"written": str(output)})
        else:
            click.echo(f"Wrote catalogue metadata YAML to {output}")
    elif output_json:
        echo_json({"yaml": yaml_text})
    else:
        click.echo(yaml_text, nl=False)
