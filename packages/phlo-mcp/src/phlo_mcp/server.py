"""MCP server exposing curated Phlo observability tools and package sections from docs/reference/packages.md."""

from __future__ import annotations

import ipaddress
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from phlo_mcp._server_prompts import _register_prompts
from phlo_mcp._server_resources import _register_resources
from phlo_mcp._tools_lakehouse import _register_lakehouse_change_tools, _register_lakehouse_tools
from phlo_mcp._tools_operations import _register_write_tools
from phlo_mcp._tools_platform import _register_platform_tools
from phlo_mcp._tools_project import _register_project_tools
from phlo_mcp._tools_query import _register_query_tools
from phlo_mcp._tools_runs import _register_run_tools
from phlo_mcp._tools_traces import _register_materialization_tools, _register_trace_tools
from phlo_mcp.api_client import PhloApiClient
from phlo_mcp.config import McpConfig, config_from_env
from phlo_mcp.tracing import get_tracer

_PROJECT_WRITE_TOOLS = frozenset(
    {
        "ask_for_model_review",
        "create_workflow",
        "lint_project",
        "save_model_change",
        "try_model_change",
        "validate_schema",
        "validate_workflow",
    }
)
_OPERATE_TOOLS = frozenset(
    {
        "backfill_asset",
        "cancel_run",
        "create_branch",
        "create_incident",
        "decide_held_run",
        "delete_branch",
        "materialize_asset",
        "retry_failed_run",
        "set_schedule",
        "undrop_table",
        "update_incident",
    }
)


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
                "Phlo MCP has no inbound authentication; PHLO_MCP_API_TOKEN only authenticates "
                "outbound API requests. Bind to 127.0.0.1 (or ::1) and use an authenticated "
                "reverse proxy for remote access."
            )
    mcp = MCPServer("phlo")

    tracer = get_tracer()
    client = PhloApiClient(resolved)

    def _write_audit_context(
        operation: str, target: dict[str, Any], dry_run: bool
    ) -> dict[str, Any]:
        return {
            "operation": operation,
            "target": target,
            "dry_run": dry_run,
            "authenticated": bool(resolved.api_token),
            "api_base_url": client.api_base_url,
        }

    def _append_audit_record(audit_context: dict[str, Any]) -> None:
        try:
            audit_dir = Path.cwd() / ".phlo" / "audit"
            audit_dir.mkdir(parents=True, exist_ok=True)
            record = {"timestamp": datetime.now(UTC).isoformat(), **audit_context}
            with (audit_dir / "operations.jsonl").open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, sort_keys=True) + "\n")
        except OSError:
            # Audit logging is best-effort: a read-only or missing workspace
            # must never fail the tool call that produced the record.
            return

    def _required_scope_for_tool(tool_name: str) -> str | None:
        if tool_name in _PROJECT_WRITE_TOOLS:
            return "project:write"
        if tool_name == "install_plugin":
            return "admin"
        return "lakehouse:operate" if tool_name in _OPERATE_TOOLS else "lakehouse:read"

    _register_resources(client, mcp, _required_scope_for_tool)

    _register_prompts(mcp)

    _register_platform_tools(client, tracer, mcp)

    _register_run_tools(client, tracer, mcp)

    _register_query_tools(client, tracer, mcp)

    _register_trace_tools(client, tracer, mcp)

    _register_materialization_tools(client, tracer, mcp)

    _register_project_tools(client, mcp)

    _register_lakehouse_tools(client, tracer, mcp)

    # Off unless asked for. The API still decides what the caller may do.
    if resolved.enable_write_tools:
        _register_write_tools(_write_audit_context, _append_audit_record, client, tracer, mcp)
        _register_lakehouse_change_tools(_write_audit_context, _append_audit_record, client, mcp)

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
