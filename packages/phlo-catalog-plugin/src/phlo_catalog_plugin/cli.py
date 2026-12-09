"""CLI commands for phlo-catalog (`phlo catalog sync`, `export-yaml`, `status`)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import click
from phlo.capabilities import list_capabilities

from phlo_catalog_plugin.client import CatalogClient, catalog_base_url, catalog_ingest_token
from phlo_catalog_plugin.hooks_plugin import build_asset_urn


def _client_from_options(url: str | None, token: str | None) -> CatalogClient:
    resolved_url = (url or catalog_base_url() or "http://localhost:8085").rstrip("/")
    resolved_token = token or catalog_ingest_token()
    return CatalogClient(resolved_url, token=resolved_token)


def _discover_catalog_assets(
    project: str | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Discover assets from installed capability providers declaring `catalog_metadata`."""
    assets: list[dict[str, Any]] = []
    lineage: list[dict[str, Any]] = []

    for cap in list_capabilities("catalog_metadata"):
        provider = getattr(cap, "provider", None)
        if provider is None or not hasattr(provider, "list_catalog_assets"):
            continue
        for item in provider.list_catalog_assets():
            raw = dict(item)
            raw["urn"] = build_asset_urn(str(raw["urn"]), project=project)
            assets.append(raw)
        if hasattr(provider, "list_catalog_lineage"):
            for edge in provider.list_catalog_lineage():
                e = dict(edge)
                e["upstream_urn"] = build_asset_urn(str(e["upstream_urn"]), project=project)
                e["downstream_urn"] = build_asset_urn(str(e["downstream_urn"]), project=project)
                lineage.append(e)

    return assets, lineage


@click.group(name="catalog", help="Manage and synchronize the Phlo data catalogue.")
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
@click.option("--prune/--no-prune", default=False, help="Soft-delete missing phlo:* assets.")
def catalog_sync(url: str | None, token: str | None, project: str | None, prune: bool) -> None:
    """Push the full discovered asset graph to phlo-catalog (idempotent)."""
    client = _client_from_options(url, token)
    assets, lineage = _discover_catalog_assets(project=project)
    result = client.sync(assets=assets, lineage=lineage, prune_missing=prune)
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
