"""CLI commands for phlo-catalog (`phlo catalog sync`, `export-yaml`, `status`)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import click
from phlo.capabilities import resolve_capability

from phlo_catalog_plugin.client import CatalogClient, catalog_base_url, catalog_ingest_token
from phlo_catalog_plugin.hooks_plugin import _observe_table_columns, build_asset_urn


def _client_from_options(url: str | None, token: str | None) -> CatalogClient:
    resolved_url = (url or catalog_base_url() or "http://localhost:8085").rstrip("/")
    resolved_token = token or catalog_ingest_token()
    return CatalogClient(resolved_url, token=resolved_token)


def _discover_table_store_assets(
    project: str | None = None,
    seen_urns: set[str] | None = None,
    ref: str | None = None,
) -> list[dict[str, Any]]:
    """Discover live tables and columns from the active ``table_store`` capability."""
    try:
        from phlo.application.discovery import discover_capabilities

        discover_capabilities()
    except Exception:
        pass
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
                {
                    "urn": urn,
                    "kind": "table",
                    "name": full_name.rsplit(".", 1)[-1],
                    "namespace": full_name.rsplit(".", 1)[0] if "." in full_name else ns,
                    "engine": "",
                    "store": store_name,
                    "columns": columns,
                }
            )
    return discovered


@click.group(name="catalogue", help="Manage and synchronize the Phlo data catalogue.")
def catalog_group() -> None:
    """Phlo data catalogue CLI commands."""


@catalog_group.command("status")
@click.option("--url", default=None, help="Override PHLO_CATALOG_URL.")
@click.option("--token", default=None, help="Override PHLO_CATALOG_INGEST_TOKEN.")
def catalog_status(url: str | None, token: str | None) -> None:
    """Check phlo-catalog health."""
    client = _client_from_options(url, token)
    health = client.healthz()
    click.echo(json.dumps(health, indent=2))


@catalog_group.command("sync")
@click.option("--url", default=None, help="Override PHLO_CATALOG_URL.")
@click.option("--token", default=None, help="Override PHLO_CATALOG_INGEST_TOKEN.")
@click.option("--project", default=None, help="Project name used in phlo:<project>:... URNs.")
@click.option("--ref", default=None, help="Table-store branch/ref to inspect (defaults to main).")
@click.option("--prune/--no-prune", default=False, help="Soft-delete missing phlo:* assets.")
def catalog_sync(
    url: str | None, token: str | None, project: str | None, ref: str | None, prune: bool
) -> None:
    """Push every table the active table store lists to phlo-catalog (idempotent)."""
    client = _client_from_options(url, token)
    assets = _discover_table_store_assets(project=project, ref=ref)
    result = client.sync(assets=assets, prune_missing=prune)
    click.echo(json.dumps(result, indent=2))


@catalog_group.command("export-yaml")
@click.option("--url", default=None, help="Override PHLO_CATALOG_URL.")
@click.option("--token", default=None, help="Override PHLO_CATALOG_INGEST_TOKEN.")
@click.option(
    "-o", "--output", type=click.Path(path_type=Path), default=None, help="Output file path."
)
def catalog_export_yaml(url: str | None, token: str | None, output: Path | None) -> None:
    """Export human-owned catalogue metadata (descriptions, owners, tags, terms) as YAML."""
    client = _client_from_options(url, token)
    yaml_text = client.export_yaml()
    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(yaml_text, encoding="utf-8")
        click.echo(f"Wrote catalogue metadata YAML to {output}")
    else:
        click.echo(yaml_text, nl=False)
