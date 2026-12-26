"""Tests for the OpenMetadata REST API client.

Covers the column and table dataclasses (dict rendering drops None values),
and OpenMetadataClient behaviour against mocked HTTP requests, including
table upserts and retry handling.
"""

import base64
import json
from datetime import UTC, datetime
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

import pytest
import requests
from phlo.logging import suppress_log_routing

from phlo_openmetadata.openmetadata import (
    OpenMetadataClient,
    OpenMetadataColumn,
    OpenMetadataTable,
)


@pytest.fixture
def om_client():
    """Create OpenMetadata client for testing."""
    client = OpenMetadataClient(
        base_url="http://openmetadata:8585/api",
        username="admin",
        password="admin",
        verify_ssl=False,
        timeout=10,
    )
    # HTTP failure logs must not start the unrelated telemetry delivery runtime.
    with suppress_log_routing():
        yield client
    client.close()


@pytest.fixture
def api(om_client):
    """Exercise prepared HTTP requests, including Requests' session authentication."""
    routes = {}
    received = []

    class Transport(requests.adapters.BaseAdapter):
        def send(self, request, **kwargs):
            received.append(request)
            key = (request.method, urlsplit(request.url).path)
            assert key in routes, f"Unexpected HTTP request: {key}"
            assert routes[key], f"Unexpected repeat HTTP request: {key}"
            status, payload = routes[key].pop(0)
            response = requests.Response()
            response.status_code = status
            response.url = request.url
            response.request = request
            response._content = json.dumps(payload).encode() if payload is not None else b""
            return response

        def close(self):
            pass

    om_client.session.mount("http://", Transport())
    return om_client, routes, received


class TestOpenMetadataColumn:
    """Tests for OpenMetadataColumn dataclass."""

    def test_column_to_dict(self):
        """Test converting column to dict."""
        col = OpenMetadataColumn(
            name="user_id",
            dataType="STRING",
            description="User ID",
            ordinalPosition=0,
        )

        col_dict = col.to_dict()

        assert col_dict["name"] == "user_id"
        assert col_dict["dataType"] == "STRING"
        assert col_dict["description"] == "User ID"
        assert col_dict["ordinalPosition"] == 0
        # None values should be excluded
        assert "displayName" not in col_dict

    def test_column_to_dict_excludes_none(self):
        """Test that None values are excluded from dict."""
        col = OpenMetadataColumn(
            name="col",
            dataType="INT",
            description=None,
        )

        col_dict = col.to_dict()

        assert "description" not in col_dict


class TestOpenMetadataTable:
    """Tests for OpenMetadataTable dataclass."""

    def test_table_to_dict(self):
        """Test converting table to dict."""
        col = OpenMetadataColumn(name="id", dataType="INT")
        table = OpenMetadataTable(
            name="users",
            description="User data",
            columns=[col],
        )

        table_dict = table.to_dict()

        assert table_dict["name"] == "users"
        assert table_dict["description"] == "User data"
        assert len(table_dict["columns"]) == 1
        assert table_dict["columns"][0]["name"] == "id"


class TestOpenMetadataClient:
    """Tests for OpenMetadataClient."""

    def test_base_url_trailing_slash_removed(self):
        """Test that trailing slash is removed from base URL."""
        client = OpenMetadataClient(
            base_url="http://openmetadata:8585/api/",
            username="admin",
            password="admin",
        )

        assert client.base_url == "http://openmetadata:8585/api"

    @patch("phlo_openmetadata.openmetadata.requests.Session.request")
    def test_health_check_success(self, mock_request, om_client):
        """Test successful health check."""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_request.return_value = mock_response

        assert om_client.health_check() is True

    @patch("phlo_openmetadata.openmetadata.requests.Session.request")
    def test_health_check_failure(self, mock_request, om_client):
        """Test failed health check."""
        mock_request.side_effect = requests.ConnectionError("Connection failed")

        assert om_client.health_check() is False

    @patch("phlo_openmetadata.openmetadata.requests.Session.request")
    def test_request_success(self, mock_request, om_client):
        """Test successful API request."""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"data": {"id": "123", "name": "test"}}
        mock_response.text = "data"
        mock_request.return_value = mock_response

        result = om_client._request("GET", "/v1/tables")

        assert result == {"data": {"id": "123", "name": "test"}}
        mock_request.assert_called_once()

    @patch("phlo_openmetadata.openmetadata.requests.Session.request")
    def test_request_empty_response(self, mock_request, om_client):
        """Test handling empty response."""
        mock_response = Mock()
        mock_response.status_code = 204
        mock_response.text = ""
        mock_request.return_value = mock_response

        result = om_client._request("DELETE", "/v1/tables/123")

        assert result == {}

    @patch("phlo_openmetadata.openmetadata.requests.Session.request")
    def test_request_http_error(self, mock_request, om_client):
        """Test handling HTTP error."""
        mock_response = Mock()
        mock_response.status_code = 404
        mock_response.raise_for_status.side_effect = requests.HTTPError("Not found")
        mock_request.return_value = mock_response

        with pytest.raises(requests.HTTPError):
            om_client._request("GET", "/v1/tables/nonexistent")

    @patch("phlo_openmetadata.openmetadata.requests.Session.request")
    def test_create_or_update_table_create(self, mock_request, om_client):
        """Test creating a new table."""
        mock_response = Mock()
        mock_response.status_code = 201
        mock_response.json.return_value = {"id": "123", "name": "users"}
        mock_response.text = "{}"
        mock_request.return_value = mock_response

        col = OpenMetadataColumn(name="id", dataType="INT")
        table = OpenMetadataTable(name="users", columns=[col])

        result = om_client.create_or_update_table("public", table)

        assert result == {"id": "123", "name": "users"}
        mock_request.assert_called_once()
        call = mock_request.call_args
        assert call.kwargs["method"] == "PUT"
        assert call.kwargs["url"] == "http://openmetadata:8585/api/v1/tables"
        body = call.kwargs["json"]
        assert body["name"] == "users"
        assert body["databaseSchema"] == "public"
        assert body["columns"][0]["name"] == "id"

    @patch("phlo_openmetadata.openmetadata.requests.Session.request")
    def test_get_table_found(self, mock_request, om_client):
        """Test getting an existing table."""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"id": "123", "name": "users"}
        mock_request.return_value = mock_response

        result = om_client.get_table("public.users")

        assert result == {"id": "123", "name": "users"}

    @patch("phlo_openmetadata.openmetadata.requests.Session.request")
    def test_get_table_not_found(self, mock_request, om_client):
        """Test getting a non-existent table."""
        mock_response = Mock()
        mock_response.status_code = 404
        http_error = requests.HTTPError("Not found")
        http_error.response = mock_response
        mock_response.raise_for_status.side_effect = http_error
        mock_request.return_value = mock_response

        result = om_client.get_table("public.nonexistent")

        assert result is None

    @patch("phlo_openmetadata.openmetadata.requests.Session.request")
    def test_create_lineage(self, mock_request, om_client):
        """Test creating a lineage edge."""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "edges": [{"fromEntity": "source", "toEntity": "target"}]
        }
        mock_response.text = "{}"
        mock_request.return_value = mock_response

        result = om_client.create_lineage(
            "public.source",
            "public.target",
            description="Data flows from source to target",
        )

        assert "edges" in result
        assert mock_request.call_count == 3
        assert mock_request.call_args_list[-1].kwargs["method"] == "PUT"

    @patch("phlo_openmetadata.openmetadata.requests.Session.request")
    def test_list_databases(self, mock_request, om_client):
        """Test listing databases."""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "data": [
                {"id": "1", "name": "postgres"},
                {"id": "2", "name": "iceberg"},
            ]
        }
        mock_response.text = "{}"
        mock_request.return_value = mock_response

        result = om_client.list_databases()

        assert len(result) == 2
        assert result[0]["name"] == "postgres"

    @patch("phlo_openmetadata.openmetadata.requests.Session.request")
    def test_list_databases_error_handling(self, mock_request, om_client):
        """Test error handling in list_databases."""
        mock_request.side_effect = requests.ConnectionError("Connection failed")

        result = om_client.list_databases()

        assert result == []

    @patch("phlo_openmetadata.openmetadata.requests.Session.request")
    def test_add_owner(self, mock_request, om_client):
        """Test adding an owner to an entity."""
        # First call gets the entity
        mock_response_get = Mock()
        mock_response_get.status_code = 200
        mock_response_get.json.return_value = {"id": "123", "name": "users"}
        mock_response_get.text = "{}"

        # Second call updates the entity
        mock_response_update = Mock()
        mock_response_update.status_code = 200
        mock_response_update.json.return_value = {
            "id": "123",
            "name": "users",
            "owner": {"name": "alice", "type": "user"},
        }
        mock_response_update.text = "{}"

        mock_request.side_effect = [mock_response_get, mock_response_update]

        result = om_client.add_owner("public.users", "alice")

        assert result["owner"]["name"] == "alice"
        assert mock_request.call_count == 2


@pytest.mark.parametrize("status", [403, 429, 500])
def test_table_lookup_does_not_hide_access_or_server_failures(api, status):
    client, routes, _ = api
    routes["GET", "/api/v1/tables/name/gold.orders"] = [(status, {"message": "refused"})]

    with pytest.raises(requests.HTTPError) as error:
        client.get_table("gold.orders")
    assert error.value.response.status_code == status


@pytest.mark.parametrize(
    "token_payload",
    [
        {"accessToken": "fresh"},
        {"data": {"token": "fresh"}},
        {"result": [{"ignored": "value"}, {"response": {"auth": {"jwtToken": "fresh"}}}]},
        {"idToken": "fresh"},
    ],
)
def test_expired_tokens_are_replaced_and_the_original_request_is_retried(api, token_payload):
    client, routes, received = api
    table_path = "/api/v1/tables/name/gold.orders"
    login_path = "/api/v1/users/login"
    routes["GET", table_path] = [
        (401, {}),
        (200, {"id": "orders-1"}),
        (401, {}),
        (200, {"id": "orders-2"}),
    ]
    routes["POST", login_path] = [(200, token_payload), (200, {"accessToken": "renewed"})]

    assert client.get_table("gold.orders") == {"id": "orders-1"}
    assert client.get_table("gold.orders") == {"id": "orders-2"}
    table_requests = [request for request in received if urlsplit(request.url).path == table_path]
    assert [request.headers["Authorization"] for request in table_requests] == [
        "Basic YWRtaW46YWRtaW4=",
        "Bearer fresh",
        "Bearer fresh",
        "Bearer renewed",
    ]
    logins = [request for request in received if request.method == "POST"]
    assert [json.loads(request.body) for request in logins] == [
        {"email": "admin", "password": base64.b64encode(b"admin").decode()},
        {"email": "admin", "password": base64.b64encode(b"admin").decode()},
    ]


def test_login_can_use_the_legacy_endpoint_and_default_email_domain(api):
    client, routes, received = api
    routes["GET", "/api/v1/tables/name/gold.orders"] = [(401, {}), (200, {"id": "orders"})]
    routes["POST", "/api/v1/users/login"] = [(404, {}), (404, {})]
    routes["POST", "/api/v1/auth/login"] = [(401, {}), (200, {"token": "legacy"})]

    assert client.get_table("gold.orders") == {"id": "orders"}
    login = json.loads(received[-2].body)
    assert login["email"] == "admin@open-metadata.org"
    assert received[-1].headers["Authorization"] == "Bearer legacy"


def test_login_without_a_token_preserves_the_original_unauthorized_error(api):
    client, routes, _ = api
    routes["GET", "/api/v1/tables/name/gold.orders"] = [(401, {"message": "expired"})]
    for endpoint in ("users", "auth"):
        routes["POST", f"/api/v1/{endpoint}/login"] = [(200, {}), (200, {})]

    with pytest.raises(requests.HTTPError) as error:
        client.get_table("gold.orders")
    assert error.value.response.status_code == 401
    assert error.value.response.json() == {"message": "expired"}


def test_an_unauthorized_retry_does_not_loop_forever(api):
    client, routes, _ = api
    routes["GET", "/api/v1/tables/name/gold.orders"] = [(401, {}), (401, {})]
    routes["POST", "/api/v1/users/login"] = [(200, {"token": "still-refused"})]

    with pytest.raises(requests.HTTPError) as error:
        client.get_table("gold.orders")
    assert error.value.response.status_code == 401


@pytest.mark.parametrize("status", [404, 405])
def test_quality_definition_falls_back_to_older_api_paths(api, status):
    client, routes, received = api
    routes["POST", "/api/v1/dataQuality/testDefinitions"] = [(status, {})]
    routes["POST", "/api/v1/testDefinitions"] = [(201, {"id": "unique-check"})]

    assert client.create_test_definition("unique orders") == {"id": "unique-check"}
    assert json.loads(received[-1].body)["name"] == "unique_orders"


def test_a_conflicting_definition_is_resolved_by_its_sanitized_name(api):
    client, routes, _ = api
    routes["POST", "/api/v1/dataQuality/testDefinitions"] = [(409, {})]
    routes["GET", "/api/v1/dataQuality/testDefinitions/name/unique_orders"] = [
        (404, {}),
    ]
    routes["GET", "/api/v1/testDefinitions/name/unique_orders"] = [
        (200, {"id": "existing-definition"}),
    ]
    assert client.create_test_definition("unique orders") == {"id": "existing-definition"}


@pytest.mark.parametrize("status", [403, 429, 500])
def test_quality_result_does_not_treat_real_failures_as_a_missing_endpoint(api, status):
    client, routes, _ = api
    routes["PUT", "/api/v1/dataQuality/testCases/orders.unique/testCaseResult"] = [
        (status, {"message": "storage unavailable"}),
    ]
    with pytest.raises(requests.HTTPError) as error:
        client.publish_test_result("orders.unique", "Failed", datetime(2026, 12, 20, tzinfo=UTC))
    assert error.value.response.status_code == status


@pytest.mark.parametrize("status", [404, 405])
def test_missing_result_endpoints_are_best_effort(api, status):
    client, routes, received = api
    routes["PUT", "/api/v1/dataQuality/testCases/orders.unique/testCaseResult"] = [(status, {})]
    for method in ("POST", "PUT"):
        routes[method, "/api/v1/testCases/orders.unique/testCaseResult"] = [(status, {})]

    assert (
        client.publish_test_result(
            "orders.unique", "Failed", datetime(2026, 12, 20, 1, 2, 3, 456000, tzinfo=UTC), "7"
        )
        == {}
    )
    assert json.loads(received[0].body) == {
        "result": "Failed",
        "testCaseStatus": "Failed",
        "timestamp": 1797728523456,
        "result_value": "7",
    }


def test_schema_creation_is_scoped_to_service_and_database_and_reused(api):
    client, routes, received = api
    for database, schema_id in (("warehouse", "schema-1"), ("archive", "schema-2")):
        routes["GET", f"/api/v1/databases/name/lake.{database}"] = [(404, {})]
        routes["POST", "/api/v1/databases"] = routes.get(("POST", "/api/v1/databases"), []) + [
            (201, {"name": database}),
        ]
        routes["GET", f"/api/v1/databaseSchemas/name/lake.{database}.gold"] = [(404, {})]
        routes["POST", "/api/v1/databaseSchemas"] = routes.get(
            ("POST", "/api/v1/databaseSchemas"), []
        ) + [(201, {"id": schema_id, "name": "gold"})]
    routes["GET", "/api/v1/services/databaseServices/name/lake"] = [(404, {})]
    routes["POST", "/api/v1/services/databaseServices"] = [(201, {"name": "lake"})]
    routes["PUT", "/api/v1/tables"] = [(200, {"name": "orders"})] * 3

    for database in ("warehouse", "warehouse", "archive"):
        assert client.create_or_update_table(
            "gold",
            OpenMetadataTable(name="orders"),
            service_name="lake",
            database_name=database,
            service_type="Trino",
        ) == {"name": "orders"}
    assert [
        json.loads(request.body)["databaseSchema"]
        for request in received
        if request.method == "PUT"
    ] == [
        "lake.warehouse.gold",
        "lake.warehouse.gold",
        "lake.archive.gold",
    ]
    assert [json.loads(request.body) for request in received if request.method == "POST"] == [
        {"name": "lake", "serviceType": "Trino"},
        {"name": "warehouse", "service": "lake"},
        {"name": "gold", "database": "lake.warehouse"},
        {"name": "archive", "service": "lake"},
        {"name": "gold", "database": "lake.archive"},
    ]


def test_a_server_error_that_says_not_found_is_a_missing_result_endpoint(api):
    client, routes, _ = api
    routes["PUT", "/api/v1/dataQuality/testCases/orders.unique/testCaseResult"] = [
        (500, {"message": "HTTP 404 Not Found"}),
    ]
    when = datetime(2026, 12, 20, tzinfo=UTC)

    assert client.publish_test_result("orders.unique", "Failed", when) == {}
