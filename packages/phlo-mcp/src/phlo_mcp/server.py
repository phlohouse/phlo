"""MCP server exposing curated phlo observability tools and package sections from docs/reference/packages.md."""

from __future__ import annotations

import ipaddress

from mcp.server.mcpserver import MCPServer

from phlo_mcp._server_prompts import _register_prompts
from phlo_mcp._server_resources import _register_resources
from phlo_mcp._tools_actions import _register_action_tools
from phlo_mcp._tools_lakehouse import _register_lakehouse_tools
from phlo_mcp._tools_platform import _register_platform_tools
from phlo_mcp._tools_project import _register_project_tools
from phlo_mcp._tools_query import _register_query_tools
from phlo_mcp._tools_runs import _register_run_tools
from phlo_mcp._tools_traces import _register_materialization_tools, _register_trace_tools
from phlo_mcp.api_client import PhloApiClient
from phlo_mcp.config import McpConfig, config_from_env
from phlo_mcp.tracing import get_tracer

# These do whatever is on the list, and each action on it asks for its own scope.
_ASKS_FOR_ITS_OWN = frozenset({"do_action", "do_plan", "read_with_action"})


def create_server(config: McpConfig | None = None) -> MCPServer:
    """Create a configured MCP server instance; start it with :func:`run_server`."""
    resolved = config or config_from_env()
    if resolved.transport in {"sse", "streamable-http"}:
        try:
            loopback = ipaddress.ip_address(resolved.host).is_loopback
        except ValueError:
            loopback = False
        if not loopback:
            raise ValueError(
                "MCP HTTP/SSE cannot bind to a non-loopback host without inbound authentication. "
                "phlo MCP has no inbound authentication; PHLO_MCP_API_TOKEN only authenticates "
                "outbound API requests. Bind to 127.0.0.1 (or ::1) and use an authenticated "
                "reverse proxy for remote access."
            )
    mcp = MCPServer("phlo")

    tracer = get_tracer()
    client = PhloApiClient(resolved)

    def _required_scope_for_tool(tool_name: str) -> str | None:
        if tool_name == "lint_project":
            return "project:write"
        return None if tool_name in _ASKS_FOR_ITS_OWN else "lakehouse:read"

    _register_resources(client, mcp, _required_scope_for_tool)

    _register_prompts(mcp)

    _register_platform_tools(client, tracer, mcp)

    _register_run_tools(client, tracer, mcp)

    _register_query_tools(client, tracer, mcp)

    _register_trace_tools(client, tracer, mcp)

    _register_materialization_tools(client, tracer, mcp)

    _register_project_tools(client, mcp)

    _register_lakehouse_tools(client, tracer, mcp)

    _register_action_tools(client, mcp, read_only=resolved.read_only)

    return mcp


def run_server(server: MCPServer, config: McpConfig) -> None:
    """Serve ``server`` over the configured transport, binding where ``config`` says."""
    if config.transport == "streamable-http":
        server.run(
            transport="streamable-http",
            host=config.host,
            port=config.port,
            streamable_http_path=config.streamable_http_path,
            json_response=True,
        )
    elif config.transport == "sse":
        server.run(transport="sse", host=config.host, port=config.port)
    else:
        server.run(transport="stdio")
