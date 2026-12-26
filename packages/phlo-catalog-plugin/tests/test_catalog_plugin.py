"""Unit tests for phlo-catalog-plugin service, hooks, ADR 0072 schema, and CLI."""

from __future__ import annotations

import json

import httpx
import pytest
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
    assert [(step.version, step.name) for step in CATALOG.steps] == [
        (1, "initial_catalog"),
        (2, "column_human_tags"),
    ]
    assert CATALOG.steps[0].checksum.startswith("16d15a0de231afb3")
    assert CATALOG.steps[1].checksum.startswith("d265da7278ea357d")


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
    assert lin_events[0]["event_type"] == "catalog.lineage.replaced"
    assert lin_events[0]["data"] == {
        "downstream_urn": "phlo:acme:gold.orders",
        "source": "phlo",
        "upstreams": [{"urn": "phlo:acme:bronze.orders"}],
    }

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


@pytest.mark.parametrize("command", ["status", "sync", "export-yaml"])
def test_cli_says_in_one_line_why_the_catalogue_was_not_asked(monkeypatch, command) -> None:
    from phlo_catalog_plugin import cli as catalog_cli

    monkeypatch.setattr(catalog_cli, "_load_project_assets", dict)
    monkeypatch.setattr(catalog_cli, "_discover_table_store_assets", lambda **_: [])
    answers = {"refused": httpx.Response(401, text="no token"), "gone": httpx.ConnectError("down")}

    def answer(request: httpx.Request) -> httpx.Response:
        found = answers[request.url.host]
        if isinstance(found, Exception):
            raise found
        return found

    monkeypatch.setattr(
        catalog_cli,
        "_client_from_options",
        lambda url, token: CatalogClient(
            url, client=httpx.Client(transport=httpx.MockTransport(answer))
        ),
    )

    gone = CliRunner().invoke(catalog_group, [command, "--url", "http://gone"])
    refused = CliRunner().invoke(catalog_group, [command, "--url", "http://refused"])

    assert gone.exit_code == refused.exit_code == 1
    assert "phlo-catalog does not answer at http://gone: down" in gone.output
    assert "phlo-catalog at http://refused answered 401 Unauthorized" in refused.output
    assert "no token" in refused.output


def _table_store(monkeypatch, store: object) -> None:
    from types import SimpleNamespace

    from phlo_catalog_plugin import cli as catalog_cli

    monkeypatch.setattr(
        catalog_cli,
        "resolve_capability",
        lambda _kind: SimpleNamespace(name="somestore", provider=store),
    )
    monkeypatch.setattr(catalog_cli, "_observe_table_columns", lambda *_, **__: [])


def test_sync_finds_the_tables_of_any_store(monkeypatch) -> None:
    from phlo_catalog_plugin.cli import _discover_table_store_assets

    class Store:
        def list_table_names(self, *, override_ref: str | None = None) -> list[str]:
            return ["raw.events", "gold.totals"]

    _table_store(monkeypatch, Store())

    found = _discover_table_store_assets(project="shop")

    assert [(item["namespace"], item["name"], item["store"]) for item in found] == [
        ("raw", "events", "somestore"),
        ("gold", "totals", "somestore"),
    ]


def test_sync_stops_when_the_store_cannot_be_asked(monkeypatch) -> None:
    """An empty answer would make --prune hide every table in the catalogue."""
    from phlo_catalog_plugin import cli as catalog_cli

    class Store:
        def list_table_names(self, *, override_ref: str | None = None) -> list[str]:
            raise ConnectionError("store is down")

    _table_store(monkeypatch, Store())
    monkeypatch.setattr(catalog_cli, "_load_project_assets", dict)

    result = CliRunner().invoke(catalog_group, ["sync", "--prune", "--url", "http://unused"])

    assert result.exit_code == 1
    assert "could not list the tables of somestore: store is down" in result.output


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


def test_cli_plugin_and_client_helpers(monkeypatch, tmp_path) -> None:
    from phlo_catalog_plugin.cli import _client_from_options
    from phlo_catalog_plugin.cli_plugin import CatalogCliPlugin
    from phlo_catalog_plugin.client import catalog_base_url, catalog_ingest_token

    cli_plugin = CatalogCliPlugin()
    assert cli_plugin.metadata.name == "catalog"
    assert [cmd.name for cmd in cli_plugin.get_cli_commands()] == ["catalog"]

    # The address in the stack stands for the published port on this computer.
    monkeypatch.setenv("PHLO_CATALOG_URL", "http://catalog.invalid:8085")
    monkeypatch.setenv("PHLO_CATALOG_PORT", "18085")
    assert catalog_base_url() == "http://localhost:18085"

    monkeypatch.setenv("PHLO_CATALOG_URL", "http://127.0.0.1:8085/")
    monkeypatch.setenv("PHLO_CATALOG_INGEST_TOKEN", "  tok-123  ")
    assert catalog_base_url() == "http://127.0.0.1:8085"
    assert catalog_ingest_token() == "tok-123"

    built = _client_from_options(None, None)
    assert built.base_url == "http://127.0.0.1:8085"
    assert built.token == "tok-123"

    # Empty push_events short-circuits without network I/O.
    assert built.push_events([]) == {"accepted": 0}

    # Sync payload includes optional lineage, signals, and prune flags.
    seen_payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/catalog/sync":
            seen_payloads.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(200, json={"upserted": 1, "pruned": 0})
        if request.url.path == "/api/v1/catalog/export/yaml":
            return httpx.Response(200, text="version: 1\nassets: []\n")
        return httpx.Response(404)

    mock_client = CatalogClient(
        "http://catalog:8085", client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    sync_res = mock_client.sync(
        assets=[{"urn": "phlo:acme:gold.orders"}],
        lineage=[
            {"upstream_urn": "phlo:acme:bronze.orders", "downstream_urn": "phlo:acme:gold.orders"}
        ],
        signals=[{"urn": "phlo:acme:gold.orders", "kind": "last_run", "status": "success"}],
        prune_missing=True,
    )
    assert sync_res["upserted"] == 1
    assert seen_payloads[0]["prune_missing"] is True
    assert len(seen_payloads[0]["lineage"]) == 1
    assert len(seen_payloads[0]["signals"]) == 1

    # export-yaml -o writes file to disk.
    monkeypatch.setattr("phlo_catalog_plugin.cli._client_from_options", lambda u, t: mock_client)
    out_file = tmp_path / "nested" / "catalog.yaml"
    res = CliRunner().invoke(catalog_group, ["export-yaml", "-o", str(out_file)])
    assert res.exit_code == 0
    assert out_file.read_text(encoding="utf-8") == "version: 1\nassets: []\n"


def test_cli_sync_discovers_table_store_assets(monkeypatch) -> None:
    from types import SimpleNamespace

    class FakeTableStoreProvider:
        ref = "main"

        def list_table_names(self, *, override_ref=None):
            return ["bronze.orders", "gold.revenue"]

    monkeypatch.setattr(
        "phlo_catalog_plugin.cli.resolve_capability",
        lambda kind: SimpleNamespace(name="iceberg", provider=FakeTableStoreProvider()),
    )
    monkeypatch.setattr(
        "phlo_catalog_plugin.cli._observe_table_columns",
        lambda table, branch_name=None: [{"name": "id", "data_type": "int64", "nullable": False}],
    )

    synced: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        synced.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={"upserted": 2})

    mock_client = CatalogClient(
        "http://catalog:8085", client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    monkeypatch.setattr("phlo_catalog_plugin.cli._client_from_options", lambda u, t: mock_client)

    res = CliRunner().invoke(catalog_group, ["sync", "--project", "acme", "--prune"])
    assert res.exit_code == 0
    assert '"upserted": 2' in res.output
    urns = [a["urn"] for a in synced[0]["assets"]]
    assert urns == ["phlo:acme:bronze.orders", "phlo:acme:gold.revenue"]
    assert {a["store"] for a in synced[0]["assets"]} == {"iceberg"}
    assert synced[0]["lineage"] == []
    assert synced[0]["prune_missing"] is True


def test_hooks_plugin_edge_cases_and_column_observation(monkeypatch) -> None:
    from types import SimpleNamespace

    from phlo_catalog_plugin.hooks_plugin import (
        _default_project_name,
        _observe_table_columns,
        _split_namespace_name,
    )

    monkeypatch.setenv("PHLO_PROJECT_NAME", "demo_proj")
    assert _default_project_name() == "demo_proj"
    assert _split_namespace_name("orders") == ("", "orders")

    # Observe columns from mock table_store capability.
    fake_schema = [
        SimpleNamespace(name="id", type="int64", nullable=False, metadata={b"doc": b"Primary key"}),
        SimpleNamespace(name="amt", type="double", nullable=True, metadata={"doc": "Amount"}),
    ]
    fake_cap = SimpleNamespace(
        provider=SimpleNamespace(
            observe_table_schema=lambda table_name, override_ref=None: fake_schema
        )
    )
    monkeypatch.setattr("phlo.capabilities.resolve_capability", lambda kind: fake_cap)
    cols = _observe_table_columns("bronze.orders", branch_name="main")
    assert len(cols) == 2
    assert cols[0]["description"] == "Primary key"
    assert cols[1]["description"] == "Amount"

    # Inline quality checks on IngestionEvent emit an additional quality signal.
    ing_with_checks = IngestionEvent(
        event_type="ingestion.end",
        asset_key="bronze.orders",
        table_name="bronze.orders",
        group_name="bronze",
        status="success",
        metrics={
            "quality_checks": [
                {"check_name": "not_null_id", "passed": True},
                {"check_name": "positive_amt", "passed": False},
            ]
        },
    )
    evts = translate_hook_event(ing_with_checks, project="acme", columns=cols)
    assert len(evts) == 3
    assert evts[0]["data"]["columns"] == cols
    assert evts[2]["data"]["kind"] == "quality"
    assert evts[2]["data"]["status"] == "failing"

    # Empty targets and __pipeline__ synthetic checks are ignored.
    assert (
        translate_hook_event(
            IngestionEvent(event_type="ingestion.end", asset_key="", table_name="", group_name="")
        )
        == []
    )
    assert translate_hook_event(TransformEvent(event_type="transform.end", tool="dbt")) == []
    assert (
        translate_hook_event(
            QualityResultEvent(
                event_type="quality.result",
                asset_key="__pipeline__",
                check_name="synthetic",
                passed=True,
            )
        )
        == []
    )
    assert (
        translate_hook_event(
            IngestionEvent(
                event_type="ingestion.start",
                asset_key="bronze.orders",
                table_name="bronze.orders",
                group_name="bronze",
            )
        )
        == []
    )

    # CatalogHookPlugin metadata, hooks, and fail-open when PHLO_CATALOG_URL is unset.
    monkeypatch.delenv("PHLO_CATALOG_URL", raising=False)
    plugin = CatalogHookPlugin()
    assert plugin.metadata.name == "catalog"
    assert len(plugin.get_hooks()) == 1
    assert plugin._resolve_client() is None
    plugin._handle(ing_with_checks)

    monkeypatch.setenv("PHLO_CATALOG_URL", "http://catalog:8085")
    monkeypatch.setattr("phlo.config.network.inside_container", lambda: True)
    resolved = plugin._resolve_client()
    assert resolved is not None and resolved.base_url == "http://catalog:8085"


def _recording_client(status_for):
    """Client whose responses come from ``status_for(events)``; records each request."""
    sent: list[list[dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        events = json.loads(request.content.decode("utf-8"))["events"]
        sent.append(events)
        code = status_for(events)
        return httpx.Response(code, json={"accepted": len(events)} if code < 400 else {})

    return CatalogClient(
        "http://catalog:8085", client=httpx.Client(transport=httpx.MockTransport(handler))
    ), sent


def test_engine_and_store_come_from_the_event_and_capability_not_constants() -> None:
    ing = IngestionEvent(
        event_type="ingestion.end",
        producer="phlo-sling",
        asset_key="orders",
        table_name="bronze.orders",
        group_name="bronze",
        status="success",
    )
    upsert = translate_hook_event(ing, project="acme", store="delta")[0]["data"]
    assert (upsert["engine"], upsert["store"]) == ("sling", "delta")

    tx = TransformEvent(
        event_type="transform.end", tool="sqlmesh", target="dev", model_names=["gold.x"]
    )
    upsert = translate_hook_event(tx, project="acme", store="ducklake")[0]["data"]
    assert (upsert["engine"], upsert["store"]) == ("sqlmesh", "ducklake")
    assert upsert["metadata"]["target"] == "dev"


def test_upsert_without_observed_columns_never_wipes_known_columns() -> None:
    tx = TransformEvent(
        event_type="transform.end", tool="dbt", model_names=["gold.a", "gold.b"], status="ok"
    )
    payloads = translate_hook_event(
        tx,
        project="acme",
        store="iceberg",
        columns={"gold.b": [{"name": "id"}]},
        masks=lambda relation: {},
    )
    assert "columns" not in payloads[0]["data"]
    assert payloads[2]["data"]["columns"] == [{"name": "id"}]

    # One batch per hook event; events the catalogue could not apply are logged.
    client, sent = _recording_client(lambda events: 207)
    from phlo_catalog_plugin.hooks_plugin import push_translated_events

    push_translated_events(client, payloads)
    assert [[e["event_type"] for e in batch] for batch in sent] == [
        [
            "catalog.asset.upserted",
            "catalog.signal.recorded",
            "catalog.asset.upserted",
            "catalog.signal.recorded",
        ]
    ]


def test_refused_events_are_logged_not_raised(caplog) -> None:
    from phlo_catalog_plugin.hooks_plugin import push_translated_events

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            207, json={"accepted": 2, "errors": [{"index": 1, "message": "bad signal"}]}
        )

    client = CatalogClient(
        "http://catalog:8085", client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    with caplog.at_level("WARNING"):
        push_translated_events(
            client,
            [
                {"event_type": "catalog.asset.upserted", "data": {}},
                {"event_type": "catalog.signal.recorded", "data": {}},
            ],
        )
    assert "catalog.signal.recorded not applied: bad signal" in caplog.text


def test_declared_metadata_reaches_the_upsert_and_columns() -> None:
    from phlo.capabilities.specs import AssetSpec

    from phlo_catalog_plugin.asset_facts import facts_from_specs

    specs = [
        AssetSpec(
            key="dlt_customers",
            group="crm",
            description="Customers from the CRM.",
            tags={"asset_type": "ingestion"},
            metadata={
                "phlo/relation": "raw.customers",
                "owner": "crm-team",
                "pii": {"email": "hash"},
                "sla": {"freshness_hours": 24},
                "phlo/layer": "bronze",
            },
        ),
        AssetSpec(
            key="stg_customers",
            group="staging",
            description="",
            tags={"asset_type": "transform"},
            metadata={
                "schema": "staging",
                "table": "stg_customers",
                "phlo/column_schema": [{"name": "id", "type": "int", "description": "Row id"}],
            },
            deps=["dlt_customers"],
        ),
        AssetSpec(key="report", group=None, description="no table"),
    ]
    facts = facts_from_specs(specs)
    assert set(facts) == {
        "raw.customers",
        "dlt_customers",
        "staging.stg_customers",
        "stg_customers",
    }
    assert facts["stg_customers"].deps == ("raw.customers",)
    assert facts["stg_customers"].kind == "model"

    ing = IngestionEvent(
        event_type="ingestion.end",
        asset_key="dlt_customers",
        table_name="raw.customers",
        group_name="crm",
        status="success",
    )
    upsert = translate_hook_event(
        ing,
        project="acme",
        store="iceberg",
        columns=[{"name": "email", "data_type": "string"}, {"name": "id", "data_type": "int"}],
        facts=facts,
        masks=lambda relation: {"email": "'***'"} if relation == "raw.customers" else {},
    )[0]["data"]
    assert upsert["description"] == "Customers from the CRM."
    assert upsert["metadata"]["owner"] == "crm-team"
    assert upsert["metadata"]["layer"] == "bronze"
    assert upsert["metadata"]["group_name"] == "crm"
    email, other = upsert["columns"]
    assert (email["classification"], email["tags"], email["masked_by"]) == (
        "pii",
        ["pii:hash"],
        "'***'",
    )
    assert "classification" not in other and "masked_by" not in other

    tx = TransformEvent(
        event_type="transform.end",
        tool="dbt",
        model_names=["stg_customers"],
        status="ok",
        metrics={"relations": {"stg_customers": "staging.stg_customers"}},
    )
    model = translate_hook_event(
        tx,
        project="acme",
        store="iceberg",
        columns={"stg_customers": [{"name": "id", "data_type": "int"}]},
        facts=facts,
        masks=lambda relation: {},
    )[0]["data"]
    assert "description" not in model
    assert model["columns"][0]["description"] == "Row id"


def test_column_masks_come_from_access_policies() -> None:
    from phlo_catalog_plugin.asset_facts import column_masks

    config = {
        "access_policies": [
            {"table": "raw.customers", "users": ["analyst"], "column_masks": {"email": "'***'"}}
        ]
    }
    assert column_masks("raw.customers", config) == {"email": "'***'"}
    assert column_masks("iceberg.raw.customers", config) == {"email": "'***'"}
    assert column_masks("raw.orders", config) == {}


def test_sync_sends_declared_lineage_between_catalogued_tables() -> None:
    from phlo.capabilities.specs import AssetSpec

    from phlo_catalog_plugin.asset_facts import facts_from_specs
    from phlo_catalog_plugin.cli import _declared_lineage

    facts = facts_from_specs(
        [
            AssetSpec(key="a", group=None, description=None, metadata={"phlo/relation": "raw.a"}),
            AssetSpec(
                key="b",
                group=None,
                description=None,
                metadata={"phlo/relation": "stg.b"},
                deps=["a", "dbt_source_x"],
            ),
        ]
    )
    edges = _declared_lineage(facts, {"phlo:acme:raw.a", "phlo:acme:stg.b"}, "acme")
    assert edges == [
        {"upstream_urn": "phlo:acme:raw.a", "downstream_urn": "phlo:acme:stg.b", "source": "phlo"},
        {
            "upstream_urn": "phlo:acme:dbt_source_x",
            "downstream_urn": "phlo:acme:stg.b",
            "source": "phlo",
        },
    ]


def test_dlt_lineage_goes_through_staged_objects_to_an_external_source() -> None:
    from phlo_catalog_plugin.hooks_plugin import push_translated_events

    lin = LineageEvent(
        event_type="lineage.edges",
        producer="phlo-dlt",
        edges=[
            ("sha256:aaa", "bronze.events"),
            ("sha256:bbb", "bronze.events"),
            ("https://api.example.com/events", "sha256:aaa"),
            ("https://api.example.com/events", "sha256:bbb"),
        ],
    )
    payloads = translate_hook_event(lin, project="acme")
    assert [p["event_type"] for p in payloads] == [
        "catalog.asset.upserted",
        "catalog.lineage.replaced",
    ]
    assert payloads[0]["data"]["urn"] == "ext:source:https://api.example.com/events"
    assert payloads[0]["data"]["kind"] == "source"
    assert payloads[0]["data"]["engine"] == "dlt"
    assert payloads[1]["data"] == {
        "downstream_urn": "phlo:acme:bronze.events",
        "source": "phlo",
        "upstreams": [{"urn": "ext:source:https://api.example.com/events"}],
    }

    # Every upstream of a downstream goes in one replace, in one request.
    dbt = LineageEvent(
        event_type="lineage.edges", edges=[("missing.a", "gold.x"), ("silver.y", "gold.x")]
    )
    client, sent = _recording_client(lambda events: 202)
    push_translated_events(client, translate_hook_event(dbt, project="acme"))
    assert len(sent) == 1
    assert [u["urn"] for u in sent[0][0]["data"]["upstreams"]] == [
        "phlo:acme:missing.a",
        "phlo:acme:silver.y",
    ]


def test_quality_signal_is_the_worst_check_of_the_run() -> None:
    from phlo_catalog_plugin.hooks_plugin import _QualityLedger

    ledger = _QualityLedger()

    def check(name: str, passed: bool, run_id: str) -> dict:
        event = QualityResultEvent(
            event_type="quality.result",
            asset_key="gold.orders",
            check_name=name,
            passed=passed,
            correlation=HookCorrelation(asset_key="gold.orders", run_id=run_id),
        )
        return translate_hook_event(event, project="acme", quality_ledger=ledger)[0]["data"]

    assert check("not_null", False, "r1")["status"] == "failing"
    later = check("unique", True, "r1")
    assert later["status"] == "failing"
    assert later["payload"]["failed_checks"] == ["not_null"]
    assert later["payload"]["check_count"] == 2
    # A new run starts from its own checks.
    assert check("unique", True, "r2")["status"] == "passing"


def test_transform_columns_are_read_from_the_relation_each_model_builds(monkeypatch) -> None:
    looked_up: list[str] = []

    def observe(table_name: str, branch_name: str | None = None) -> list[dict]:
        looked_up.append(table_name)
        return [{"name": "id", "data_type": "int64"}]

    monkeypatch.setattr("phlo_catalog_plugin.hooks_plugin._observe_table_columns", observe)
    client, sent = _recording_client(lambda events: 202)
    CatalogHookPlugin(client=client)._handle(
        TransformEvent(
            event_type="transform.end",
            tool="dbt",
            model_names=["stg_events"],
            status="success",
            metrics={"relations": {"stg_events": "raw.stg_events"}},
        )
    )
    assert looked_up == ["raw.stg_events"]
    assert sent[0][0]["data"]["urn"].endswith(":raw.stg_events")
    upsert, signal = sent[0]
    assert upsert["data"]["columns"] == [{"name": "id", "data_type": "int64"}]
    assert "relations" not in signal["data"]["payload"]


def test_models_and_lineage_are_named_by_the_tables_behind_them() -> None:
    relations = {"stg_events": "raw.stg_events", "dlt_events": "raw.events"}
    tx = TransformEvent(
        event_type="transform.end",
        tool="dbt",
        model_names=["stg_events"],
        status="success",
        metrics={"relations": relations},
    )
    upsert = translate_hook_event(tx, project="acme", store="iceberg")[0]["data"]
    assert upsert["urn"] == "phlo:acme:raw.stg_events"
    assert (upsert["namespace"], upsert["name"], upsert["kind"]) == ("raw", "stg_events", "model")
    assert upsert["metadata"]["asset_key"] == "stg_events"

    lin = LineageEvent(
        event_type="lineage.edges",
        edges=[("dlt_events", "stg_events")],
        metadata={"source": "dbt", "relations": relations},
    )
    edge = translate_hook_event(lin, project="acme")[0]["data"]
    assert edge["upstreams"] == [{"urn": "phlo:acme:raw.events"}]
    assert edge["downstream_urn"] == "phlo:acme:raw.stg_events"


def test_a_model_declared_to_read_nothing_clears_its_lineage() -> None:
    from phlo.capabilities.specs import AssetSpec

    from phlo_catalog_plugin.asset_facts import facts_from_specs

    facts = facts_from_specs(
        [
            AssetSpec(
                key="seeded",
                group=None,
                description=None,
                tags={"asset_type": "transform"},
                metadata={"phlo/relation": "gold.seeded"},
            )
        ]
    )
    tx = TransformEvent(
        event_type="transform.end",
        tool="dbt",
        model_names=["seeded"],
        status="ok",
        metrics={"relations": {"seeded": "gold.seeded"}},
    )
    payloads = translate_hook_event(tx, project="acme", store="iceberg", facts=facts)
    assert payloads[-1] == {
        "event_type": "catalog.lineage.replaced",
        "data": {"downstream_urn": "phlo:acme:gold.seeded", "source": "phlo", "upstreams": []},
    }


def test_events_the_catalogue_ignores_never_resolve_a_client(monkeypatch) -> None:
    # Log events reach every hook; resolving the client builds settings, which
    # cost tens of milliseconds per log line in the API before this check.
    from phlo.hooks.events import LogEvent

    plugin = CatalogHookPlugin()
    resolved: list[bool] = []
    monkeypatch.setattr(plugin, "_resolve_client", lambda: resolved.append(True))

    plugin._handle(
        LogEvent(event_type="log.record", logger="phlo", level="warning", message="hello")
    )
    assert resolved == []

    plugin._handle(
        QualityResultEvent(event_type="quality.result", asset_key="a", check_name="c", passed=True)
    )
    assert resolved == [True]


def test_lineage_names_the_table_each_model_read_from_a_load_of_several():
    event = LineageEvent(
        event_type="lineage.edges",
        edges=[("fivetran_crm", "accounts"), ("fivetran_crm", "deals")],
        metadata={
            "relations": {"accounts": "gold.accounts", "deals": "gold.deals"},
            "tables_read": {
                "accounts": {"fivetran_crm": ["crm.account"]},
                "deals": {"fivetran_crm": ["crm.deal", "crm.owner"]},
            },
        },
    )

    replaced = {
        item["data"]["downstream_urn"].rsplit(":", 1)[-1]: [
            upstream["urn"].rsplit(":", 1)[-1] for upstream in item["data"]["upstreams"]
        ]
        for item in translate_hook_event(event, project="shop")
    }

    assert replaced == {"gold.accounts": ["crm.account"], "gold.deals": ["crm.deal", "crm.owner"]}


def test_an_asset_that_the_event_names_only_by_key_is_found_by_its_declared_table() -> None:
    # A run of one model knows the models it reads by key alone. Without their
    # tables, the catalogue listed each of them a second time under that key.
    from phlo.capabilities.specs import AssetSpec

    from phlo_catalog_plugin.asset_facts import facts_from_specs

    facts = facts_from_specs(
        AssetSpec(
            key=key,
            group=None,
            description=None,
            tags={"asset_type": "transform"},
            metadata={"phlo/relation": f"gold.{key}"},
        )
        for key in ("orders", "sales")
    )
    lineage = LineageEvent(event_type="lineage.edges", edges=[("orders", "sales")])
    [replaced] = translate_hook_event(lineage, project="shop", facts=facts)
    assert replaced["data"]["downstream_urn"] == "phlo:shop:gold.sales"
    assert replaced["data"]["upstreams"] == [{"urn": "phlo:shop:gold.orders"}]

    # The load reads an outside table that happens to have the name of a model.
    loaded = LineageEvent(
        event_type="lineage.edges",
        edges=[("orders", "sha256:1"), ("sha256:1", "raw.orders")],
    )
    source, replaced = translate_hook_event(loaded, project="shop", facts=facts)
    assert source["data"]["urn"] == "ext:source:orders"
    assert replaced["data"]["upstreams"] == [{"urn": "ext:source:orders"}]

    failed = TransformEvent(
        event_type="transform.end", tool="dbt", model_names=["sales"], status="failure"
    )
    upsert = translate_hook_event(failed, project="shop", store="", facts=facts)[0]
    assert upsert["data"]["urn"] == "phlo:shop:gold.sales"


def test_the_checks_of_a_model_reach_its_table() -> None:
    event = TransformEvent(
        event_type="transform.end",
        tool="dbt",
        model_names=["sales"],
        status="failure",
        metrics={
            "relations": {"sales": "gold.sales"},
            "quality_checks": {
                "sales": [
                    {"check_name": "unique_id", "passed": True},
                    {"check_name": "no_refunds", "passed": False},
                ]
            },
        },
    )
    payloads = translate_hook_event(event, project="shop", store="")
    last_run, quality = (
        item["data"] for item in payloads if item["event_type"] == "catalog.signal.recorded"
    )
    assert "quality_checks" not in last_run["payload"]
    assert (quality["urn"], quality["kind"], quality["status"]) == (
        "phlo:shop:gold.sales",
        "quality",
        "failing",
    )
    assert quality["payload"]["failed_checks"] == ["no_refunds"]
