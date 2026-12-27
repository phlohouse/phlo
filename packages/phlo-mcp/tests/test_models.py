"""Contract tests for MCP typed tool schemas.

Every registered tool must carry input and output schemas, the tools resource
must expose required scopes, and API errors must preserve their detail and hint.
"""

from __future__ import annotations

import httpx

from phlo_mcp.config import McpConfig
from phlo_mcp.errors import map_httpx_error
from phlo_mcp.models import ToolContract, ToolEnvelope
from phlo_mcp.server import create_server


def test_response_models_export_json_schema() -> None:
    assert ToolEnvelope.model_json_schema()["type"] == "object"
    assert ToolContract.model_json_schema()["properties"]["output_schema"]["anyOf"]


def test_every_registered_tool_has_input_and_output_schema() -> None:
    server = create_server(McpConfig(api_token="secret"))

    for tool in server._tool_manager.list_tools():
        assert tool.parameters, tool.name
        assert tool.output_schema, tool.name
        assert tool.output_schema.get("type") == "object", tool.name


def test_mcp_tools_resource_exposes_output_schema_and_required_scope() -> None:
    server = create_server(McpConfig(api_token="secret"))
    resource = server._resource_manager._resources["phlo://docs/mcp/tools"]

    contracts = resource.fn()

    scopes = {item["name"]: item["required_scope"] for item in contracts}

    assert all(item["output_schema"]["type"] == "object" for item in contracts)
    assert scopes["list_assets"] == "lakehouse:read"
    assert scopes["lint_project"] == "project:write"
    # Each action asks for its own.
    assert scopes["do_action"] is None


def test_http_status_errors_preserve_api_detail() -> None:
    request = httpx.Request("POST", "http://test/api/v1/authoring/workflows")
    response = httpx.Response(
        409,
        json={
            "detail": {
                "error": "workflow_already_exists",
                "message": "Files already exist:\n  - workflows/ingestion/demo/orders.py",
            }
        },
        request=request,
    )

    error = map_httpx_error(httpx.HTTPStatusError("conflict", request=request, response=response))

    assert error.code == "phlo.api.conflict"
    assert error.message == "Files already exist:\n  - workflows/ingestion/demo/orders.py"
    assert error.hint == "workflow_already_exists"


def test_a_refusal_for_every_agent_does_not_blame_the_environment() -> None:
    refused = {
        "error": {"code": "never_for_agents", "message": "This project never lets an agent."}
    }
    response = httpx.Response(403, json=refused, request=httpx.Request("POST", "http://api"))
    error = map_httpx_error(
        httpx.HTTPStatusError("403", request=response.request, response=response)
    )
    assert "What agents may do" in error.hint
    assert "list_environments" not in error.hint
