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
METRICS = """semantic_models:
  - name: events
    table: raw.events
    dimensions:
      - {name: name}
    measures:
      - {name: values, agg: sum, expr: value}
metrics:
  - {name: total_value, type: simple, measure: values, description: Sum of every value}
"""


@pytest.fixture(scope="module")
def project() -> Iterator[LiveProject]:
    with live_project("mcp", template="csv-batch", dev=True) as project:
        project.start(ready_timeout=900)
        project.phlo("materialize", "--select", "*", timeout=900)
        project.write("semantic/events.yml", METRICS)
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


def test_an_agent_finds_and_computes_a_metric(project: LiveProject) -> None:
    catalog = _call(project, "list_metrics", {"env": ENVIRONMENT})["payload"]
    (metric,) = catalog["metrics"]
    assert metric["description"] == "Sum of every value"
    arguments = {"env": ENVIRONMENT, "metrics": [metric["name"]], "dimensions": ["name"]}
    result = _call(project, "query_metrics", {**arguments, "order_by": ["name"]})["payload"]
    assert [(row["name"], int(row["total_value"])) for row in result["rows"]] == [
        ("alpha", 10),
        ("beta", 20),
    ]


def test_an_agent_finds_a_table_and_queries_it(project: LiveProject) -> None:
    tables = _call(project, "list_query_tables", {"env": ENVIRONMENT, "search": "events"})
    assert {"raw"} <= {item["schema_name"] for item in tables["payload"]["items"]}
    assert tables["payload"]["engines"][0]["sql_dialect"]
    columns = _call(
        project, "describe_query_table", {"env": ENVIRONMENT, "schema": "raw", "table": "events"}
    )["payload"]["columns"]
    assert "value" in {column["name"] for column in columns}
    query = {"env": ENVIRONMENT, "sql": "select name from raw.events order by name"}
    rows = _call(project, "run_query", query)["payload"]["result"]["rows"]
    assert rows == [{"name": "alpha"}, {"name": "beta"}]


def test_an_agent_cannot_change_data(project: LiveProject) -> None:
    query = {"env": ENVIRONMENT, "sql": "delete from raw.events"}
    assert "read-only" in _call(project, "run_query", query)["payload"]["error"]["message"]
