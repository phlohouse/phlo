"""Comprehensive integration tests for phlo-api.

Per TEST_STRATEGY.md Level 2 (Functional):
- API Endpoints: Spin up FastAPI test client, hit endpoints, verify 200 OK
- Route Definitions: Verify all expected routes exist
- Plugin/Service Discovery: Test plugin listing endpoints
"""

from types import SimpleNamespace
from unittest.mock import patch

from security_test_support import authenticated_client

# =============================================================================
# FastAPI App Tests
# =============================================================================


class TestFastAPIApp:
    """Test FastAPI app creation and configuration."""

    def test_app_creates(self):
        """Test that FastAPI app can be created with its published identity."""
        from phlo_api.main import app

        assert app.title == "Phlo API"
        assert app.version == "0.1.0"

    def test_cors_middleware_configured(self):
        """Test that CORS middleware allows local development origins."""
        from phlo_api.main import app

        cors = [m for m in app.user_middleware if m.cls.__name__ == "CORSMiddleware"]
        assert len(cors) == 1, "exactly one CORS middleware must be installed"
        options = cors[0].kwargs
        assert options["allow_methods"] == ["*"]
        assert options["allow_headers"] == ["*"]
        assert "localhost" in options["allow_origin_regex"]
        assert "127\\.0\\.0\\.1" in options["allow_origin_regex"]

    def test_routes_registered(self):
        """Test that expected routes are registered."""
        from phlo_api.main import app
        from phlo_api.route_table import app_routes

        route_paths = [entry.path for entry in app_routes(app)]

        # Core endpoints
        assert "/health" in route_paths
        assert "/api/v1/config" in route_paths
        assert "/api/v1/plugins" in route_paths
        assert "/api/v1/service-definitions" in route_paths
        assert "/api/v1/backends" in route_paths
        assert "/api/v1/backends/{name}" in route_paths
        assert "/api/v1/contracts" in route_paths
        assert "/api/v1/contracts/{table_name:path}" in route_paths


# =============================================================================
# Health Endpoint Tests
# =============================================================================


class TestHealthEndpoint:
    """Test health check endpoint."""

    def test_health_returns_200(self):
        """Test health endpoint returns 200 OK."""

        client = authenticated_client("admin")
        response = client.get("/health")

        assert response.status_code == 200
        assert response.json() == {"status": "healthy"}


# =============================================================================
# Config Endpoint Tests
# =============================================================================


class TestConfigEndpoint:
    """Test config endpoint."""

    def test_config_returns_dict(self, tmp_path):
        """Test config endpoint returns the parsed project configuration."""

        (tmp_path / "phlo.yaml").write_text(
            "name: demo-project\ndescription: demo description\n", encoding="utf-8"
        )
        with patch("phlo_api.main.get_project_path", return_value=tmp_path):
            response = authenticated_client("admin").get("/api/v1/config")

        assert response.status_code == 200
        data = response.json()
        assert data["name"] == "demo-project"
        assert data["description"] == "demo description"

    def test_config_with_missing_file(self):
        """Test config endpoint when phlo.yaml doesn't exist."""
        from pathlib import Path

        with patch("phlo_api.main.get_project_path", return_value=Path("/nonexistent")):
            client = authenticated_client("admin")
            response = client.get("/api/v1/config")

            assert response.status_code == 200
            assert response.json() == {"name": "unknown", "description": ""}

    def test_config_with_malformed_file_returns_clean_error(self, tmp_path):
        """Malformed phlo.yaml should not leak a server traceback."""

        (tmp_path / "phlo.yaml").write_text("name: [bad\n", encoding="utf-8")
        with patch("phlo_api.main.get_project_path", return_value=tmp_path):
            response = authenticated_client("admin").get("/api/v1/config")

        assert response.status_code == 500
        assert response.json()["error"]["message"] == "Failed to read phlo.yaml"

    def test_config_with_non_mapping_file_returns_clean_error(self, tmp_path):
        """Non-object phlo.yaml should not leak a server traceback."""

        (tmp_path / "phlo.yaml").write_text("- not\n- a\n- mapping\n", encoding="utf-8")
        with patch("phlo_api.main.get_project_path", return_value=tmp_path):
            response = authenticated_client("admin").get("/api/v1/config")

        assert response.status_code == 500
        assert response.json()["error"]["message"] == "Failed to read phlo.yaml"


# =============================================================================
# Plugins Endpoints Tests
# =============================================================================


class TestPluginsEndpoints:
    """Test plugin discovery endpoints."""

    def test_plugins_unknown_type_returns_404(self):
        """Test unknown plugin type returns 404."""

        client = authenticated_client("admin")
        response = client.get("/api/v1/plugins/unknown_type_that_does_not_exist")

        assert response.status_code == 404
        assert "Unknown plugin type" in response.json()["error"]["message"]

    def test_plugin_info_unknown_type_returns_404(self):
        """Test unknown plugin type in plugin detail returns 404."""

        client = authenticated_client("admin")
        response = client.get("/api/v1/plugins/unknown_type_that_does_not_exist/example")

        assert response.status_code == 404
        assert "Unknown plugin family" in response.json()["error"]["message"]


# =============================================================================
# Services Endpoints Tests
# =============================================================================


class TestServicesEndpoints:
    """Test service discovery endpoints."""

    def test_services_with_discovery(self):
        """Test services endpoint returns valid data structure."""
        from phlo.plugins.discovery import ServiceDiscovery

        with patch.object(ServiceDiscovery, "discover") as discover:
            discover.return_value = {
                "trino": SimpleNamespace(
                    name="trino",
                    description="Query engine",
                    category="query",
                    default=True,
                    profile="core",
                    core=True,
                )
            }
            response = authenticated_client("admin").get("/api/v1/service-definitions")

        assert response.status_code == 200
        assert response.json() == [
            {
                "name": "trino",
                "description": "Query engine",
                "category": "query",
                "default": True,
                "profile": "core",
                "core": True,
            }
        ]

    def test_service_info_endpoint(self):
        """Test getting specific service info returns valid response."""

        from phlo.plugins.discovery import ServiceDiscovery

        service = SimpleNamespace(
            name="trino",
            description="Query engine",
            category="query",
            default=True,
            profile="core",
            depends_on=[],
            env_vars={},
            core=True,
        )
        with patch.object(ServiceDiscovery, "get_service", return_value=service):
            response = authenticated_client("admin").get("/api/v1/service-definitions/trino")

        assert response.status_code == 200
        assert response.json() == {
            "name": "trino",
            "description": "Query engine",
            "category": "query",
            "default": True,
            "profile": "core",
            "depends_on": [],
            "env_vars": {},
            "core": True,
        }

    def test_service_not_found_returns_404(self):
        """Test unknown service returns 404."""

        client = authenticated_client("admin")
        response = client.get("/api/v1/service-definitions/nonexistent_service_xyz")

        assert response.status_code == 404
        assert "Service not found" in response.json()["error"]["message"]


# =============================================================================
# Contracts Endpoints Tests
# =============================================================================


class TestContractsEndpoints:
    """Test contract discovery endpoints."""

    def test_contracts_list_endpoint(self):
        """List contracts endpoint returns the helper payload unchanged."""

        payload = [
            {
                "table_name": "raw.contract_demo",
                "asset_key": "dlt_contract_demo",
                "contract_metadata": {"owner": "platform-team", "consumers": [], "sla": None},
            }
        ]
        with patch("phlo_api.main._list_contracts", return_value=payload) as list_contracts:
            client = authenticated_client("admin")
            response = client.get("/api/v1/contracts")

        assert response.status_code == 200
        assert response.json() == payload
        list_contracts.assert_called_once_with()

    def test_contract_detail_endpoint(self):
        """Detail endpoint resolves the dotted table name and returns its contract."""

        payload = {
            "table_name": "raw.contract_demo",
            "asset_key": "dlt_contract_demo",
            "contract_metadata": {"owner": "platform-team", "consumers": [], "sla": None},
        }
        with patch("phlo_api.main._get_contract_by_table", return_value=payload) as get_contract:
            client = authenticated_client("admin")
            response = client.get("/api/v1/contracts/raw.contract_demo")

        assert response.status_code == 200
        assert response.json() == payload
        get_contract.assert_called_once_with("raw.contract_demo")

    def test_contract_detail_endpoint_not_found(self):
        """Detail endpoint returns 404 when table has no contract."""

        with patch("phlo_api.main._get_contract_by_table", return_value=None):
            client = authenticated_client("admin")
            response = client.get("/api/v1/contracts/raw.unknown_table")

        assert response.status_code == 404
        assert "Contract not found" in response.json()["error"]["message"]


# =============================================================================
# Service Plugin Tests
# =============================================================================


class TestAPIServicePlugin:
    """Test API service plugin."""

    def test_plugin_metadata(self):
        """Test plugin metadata is defined."""
        from phlo_api.plugin import PhloApiServicePlugin

        plugin = PhloApiServicePlugin()
        assert plugin.metadata.name == "phlo-api"

    def test_service_definition_loads(self):
        """Test service definition can be loaded."""
        from phlo_api.plugin import PhloApiServicePlugin

        plugin = PhloApiServicePlugin()
        service_def = plugin.service_definition

        assert isinstance(service_def, dict)
        assert service_def["name"] == "phlo-api"
        assert "compose" in service_def


def test_list_contracts_covers_every_declared_ingestion_and_transform_engine(monkeypatch):
    """Contracts come from declared asset roles, so non-dlt/dbt engines are included."""
    from phlo.capabilities.specs import AssetSpec

    from phlo_api import main

    assets = [
        AssetSpec(
            key="sling_orders",
            group=None,
            description=None,
            kinds={"sling"},
            tags={"asset_type": "ingestion"},
            metadata={"table_name": "orders", "owner": "ops"},
        ),
        AssetSpec(
            key="kafka.events",
            group=None,
            description=None,
            kinds={"kafka"},
            tags={"asset_type": "ingestion"},
            metadata={"output_tables": ["bronze.events"]},
        ),
        AssetSpec(
            key="transform.orders_mart",
            group=None,
            description=None,
            kinds={"transform"},
            tags={"asset_type": "transform"},
            deps=["sling_orders"],
            metadata={
                "phlo/relation": "marts.orders",
                "phlo/contract": {"id": "bigint", "city": None},
                "owner": "sales",
            },
        ),
        AssetSpec(
            key="transform.top_orders",
            group=None,
            description=None,
            tags={"asset_type": "transform"},
            deps=["transform.orders_mart"],
        ),
        AssetSpec(key="dlt_untagged", group=None, description=None, kinds={"dlt"}),
        AssetSpec(
            key="second_orders_loader",
            group=None,
            description=None,
            tags={"asset_type": "ingestion"},
            metadata={"table_name": "orders", "owner": "someone-else"},
        ),
    ]

    class Registry:
        def list(self, family):
            return assets if family == "asset" else []

    monkeypatch.setattr("phlo.application.discovery.discover_capabilities", lambda: None)
    monkeypatch.setattr("phlo.capabilities.get_capability_registry", lambda: Registry())
    monkeypatch.setattr(main, "_default_table_store_name", lambda: "iceberg")
    monkeypatch.setattr(main, "_default_schema_migrator_name", lambda: None)
    monkeypatch.setattr(main, "_load_contract_artifacts", dict)

    contracts = {item["table_name"]: item for item in main._list_contracts()}

    # A model is there when the project promises its columns.
    assert set(contracts) == {"raw.orders", "bronze.events", "marts.orders"}
    model = contracts["marts.orders"]
    assert model["asset_key"] == "transform.orders_mart"
    assert model["columns"] == [{"name": "id", "type": "bigint"}, {"name": "city", "type": None}]
    assert model["contract_metadata"]["owner"] == "sales"
    assert model["transform_refs"] == ["transform.top_orders"]
    assert contracts["raw.orders"]["asset_key"] == "sling_orders"
    assert contracts["raw.orders"]["transform_refs"] == ["transform.orders_mart"]
    assert contracts["raw.orders"]["contract_metadata"]["owner"] == "ops"
    assert contracts["bronze.events"]["asset_key"] == "kafka.events"
