"""Live test: the MCP server reads a fresh lakehouse through the Phlo API.

Starts a new project's default stack, runs the template pipeline, then
launches ``phlo mcp serve`` the way an MCP client would (over stdio) and
calls its tools. The assets and runs it returns are the ones the pipeline
just produced.
"""

from __future__ import annotations

import asyncio
import json
import sys
from collections.abc import Iterator
from typing import Any

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from phlo_testing.live import LiveProject, live_project

pytestmark = [pytest.mark.integration, pytest.mark.live]

ENVIRONMENT = "sandbox"


@pytest.fixture(scope="module")
def project() -> Iterator[LiveProject]:
    with live_project("mcp", template="csv-batch", dev=True) as project:
        project.start(ready_timeout=900)
        project.phlo("materialize", "--select", "*", timeout=900)
        yield project


def _call(project: LiveProject, tool: str | None, arguments: dict[str, Any] | None = None) -> Any:
    """Run one MCP session against the project: list tools, or call one."""
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "phlo", "mcp", "serve", "--api-base-url", project.url("phlo-api")],
        cwd=str(project.directory),
    )

    async def session() -> Any:
        async with stdio_client(server) as (read, write), ClientSession(read, write) as client:
            await client.initialize()
            if tool is None:
                return [item.name for item in (await client.list_tools()).tools]
            result = await client.call_tool(tool, arguments or {})
            assert not result.is_error, result.content
            return json.loads(result.content[0].text)

    return asyncio.run(session())


def test_server_offers_the_read_tools_and_no_write_tools(project: LiveProject) -> None:
    tools = _call(project, None)
    assert {"list_assets", "list_runs", "get_platform_health"} <= set(tools)
    assert "materialize_asset" not in tools


def test_list_assets_returns_the_pipeline_asset(project: LiveProject) -> None:
    payload = _call(project, "list_assets", {"env": ENVIRONMENT})["payload"]
    assert payload["env"] == ENVIRONMENT
    assert "dlt_events" in {item["id"] for item in payload["items"]}


def test_list_runs_returns_the_successful_run(project: LiveProject) -> None:
    payload = _call(project, "list_runs", {"env": ENVIRONMENT})["payload"]
    assert payload["items"], payload
    statuses = {str(item["status"]).lower() for item in payload["items"]}
    assert statuses & {"success", "succeeded"}, statuses


def test_platform_health_is_read_from_the_running_api(project: LiveProject) -> None:
    health = _call(project, "get_platform_health")
    assert health["api_base_url"] == project.url("phlo-api")
    assert "components" in health["payload"]
