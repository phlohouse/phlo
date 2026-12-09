"""Unit tests for phlo-catalog-plugin service, hooks, ADR 0072 schema, and CLI."""

from __future__ import annotations

import json

import httpx
from click.testing import CliRunner
from phlo.hooks.events import (
    HookCorrelation,
    IngestionEvent,
    LineageEvent,
    QualityResultEvent,
    SchemaMigrationEvent,
    TransformEvent,
)

from phlo_catalog_plugin.cli import catalog_group
from phlo_catalog_plugin.client import CatalogClient
from phlo_catalog_plugin.hooks_plugin import (
    CatalogHookPlugin,
    build_asset_urn,
    translate_hook_event,
)
from phlo_catalog_plugin.metadata_schema import CATALOG
from phlo_catalog_plugin.plugin import PhloCatalogServicePlugin


def test_service_plugin_declares_catalog_service_and_backup_label() -> None:
    plugin = PhloCatalogServicePlugin()
    assert plugin.metadata.name == "catalog"
    defn = plugin.service_definition
    assert defn["name"] == "catalog"
    assert defn["compose"]["labels"]["phlo.backup.postgres_schemas"] == "catalog"
    assert "postgres" in defn["depends_on"]


def test_adr_0072_schema_component_checksum_matches_rust_service() -> None:
    assert CATALOG.name == "phlo-catalog"
    assert len(CATALOG.steps) == 1
    step = CATALOG.steps[0]
    assert step.version == 1
    assert step.name == "initial_catalog"
    assert step.checksum.startswith("16d15a0de231afb3")


def test_hook_event_translation_covers_ingestion_transform_quality_lineage_and_schema() -> None:
    ing = IngestionEvent(
        event_type="ingestion.end",
        asset_key="bronze.orders",
        table_name="bronze.orders",
        group_name="bronze",
        status="success",
        metrics={"rows_loaded": 42},
    )
    ing_events = translate_hook_event(ing, project="acme")
    assert len(ing_events) == 2
    assert ing_events[0]["event_type"] == "catalog.asset.upserted"
    assert ing_events[0]["data"]["urn"] == "phlo:acme:bronze.orders"
    assert ing_events[1]["event_type"] == "catalog.signal.recorded"
    assert ing_events[1]["data"]["kind"] == "last_run"
    assert ing_events[1]["data"]["status"] == "success"

    tx = TransformEvent(
        event_type="transform.end",
        tool="dbt",
        model_names=["gold.orders"],
        target="iceberg",
        status="ok",
    )
    tx_events = translate_hook_event(tx, project="acme")
    assert tx_events[0]["data"]["urn"] == "phlo:acme:gold.orders"
    assert tx_events[0]["data"]["kind"] == "model"

    qual = QualityResultEvent(
        event_type="quality.result",
        asset_key="gold.orders",
        check_name="not_null_order_id",
        passed=True,
        correlation=HookCorrelation(asset_key="gold.orders"),
    )
    qual_events = translate_hook_event(qual, project="acme")
    assert qual_events[0]["data"]["kind"] == "quality"
    assert qual_events[0]["data"]["status"] == "passing"

    lin = LineageEvent(
        event_type="lineage.edges",
        edges=[("bronze.orders", "gold.orders")],
    )
    lin_events = translate_hook_event(lin, project="acme")
    assert lin_events[0]["event_type"] == "catalog.lineage.recorded"
    assert lin_events[0]["data"]["upstream_urn"] == "phlo:acme:bronze.orders"
    assert lin_events[0]["data"]["downstream_urn"] == "phlo:acme:gold.orders"

    mig = SchemaMigrationEvent(
        event_type="schema.migration",
        table_name="gold.orders",
        classification="safe",
        change_count=1,
        status="applied",
    )
    mig_events = translate_hook_event(mig, project="acme")
    assert mig_events[0]["data"]["kind"] == "contract"
    assert mig_events[0]["data"]["status"] == "passing"


def test_hook_plugin_pushes_via_client_with_bearer_token() -> None:
    captured: list[tuple[str, str, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(
            (request.method, str(request.url), json.loads(request.content.decode("utf-8")))
        )
        assert request.headers.get("authorization") == "Bearer svc-tok"
        return httpx.Response(202, json={"accepted": 1})

    transport = httpx.MockTransport(handler)
    client = CatalogClient(
        "http://catalog:8085",
        token="svc-tok",
        client=httpx.Client(transport=transport),
    )
    plugin = CatalogHookPlugin(client=client)
    plugin._handle(
        QualityResultEvent(
            event_type="quality.result",
            asset_key="gold.orders",
            check_name="freshness",
            passed=True,
        )
    )

    assert len(captured) == 1
    assert captured[0][0] == "POST"
    assert captured[0][1] == "http://catalog:8085/api/v1/catalog/events"
    assert len(captured[0][2]["events"]) == 1


def test_build_asset_urn_preserves_existing_prefixes() -> None:
    assert build_asset_urn("phlo:proj:gold.orders") == "phlo:proj:gold.orders"
    assert build_asset_urn("ext:s3:bucket/key") == "ext:s3:bucket/key"
    assert build_asset_urn("gold/orders", project="acme") == "phlo:acme:gold.orders"


def test_cli_export_yaml_and_status(monkeypatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/healthz":
            return httpx.Response(200, json={"status": "ok", "service": "phlo-catalog"})
        if request.url.path == "/api/v1/catalog/export/yaml":
            return httpx.Response(200, text="version: 1\nassets: []\n")
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    mock_client = CatalogClient("http://catalog:8085", client=httpx.Client(transport=transport))
    monkeypatch.setattr("phlo_catalog_plugin.cli._client_from_options", lambda u, t: mock_client)

    runner = CliRunner()
    res_status = runner.invoke(catalog_group, ["status"])
    assert res_status.exit_code == 0
    assert '"status": "ok"' in res_status.output

    res_yaml = runner.invoke(catalog_group, ["export-yaml"])
    assert res_yaml.exit_code == 0
    assert "version: 1" in res_yaml.output


def test_observatory_extension_declares_nav_route_and_packaged_asset() -> None:
    from phlo_catalog_plugin.observatory_plugin import CatalogObservatoryExtension

    ext = CatalogObservatoryExtension()
    assert ext.metadata.name == "catalog"
    manifest = ext.manifest
    assert manifest.ui.nav[0].title == "Catalogue"
    assert manifest.ui.nav[0].to == "/extensions/catalog"
    assert manifest.ui.routes[0].module == "/catalog.js"
    assert manifest.ui.routes[0].export == "CatalogExtensionPage"
    asset = ext.asset_root.joinpath("catalog.js")
    assert asset.is_file()
    assert "CatalogExtensionPage" in asset.read_text(encoding="utf-8")
