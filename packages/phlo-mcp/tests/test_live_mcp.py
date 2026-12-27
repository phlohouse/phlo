"""Live test: the MCP server reads a fresh lakehouse through the Phlo API.

Starts a new project's default stack, runs the template pipeline, then
launches ``phlo mcp serve`` the way an MCP client would (over stdio) and
calls its tools. The assets and runs it returns are the ones the pipeline
just produced. The tools that change things run without a token, as they do for
a new project.
"""

from __future__ import annotations

import asyncio
import json
import sys
from collections.abc import Iterator
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from phlo_testing.live import LiveProject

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
BROKEN = """import pandera.pandas as pa
import phlo


class Broken(pa.DataFrameModel):
    id: int


@phlo.ingest.dlt(table_name="broken", unique_key="id", group="csv", validation_schema=Broken)
def broken(partition_date: str):
    raise RuntimeError("source API said no")
"""


@pytest.fixture(scope="module")
def project() -> Iterator[LiveProject]:
    from phlo_testing.live import live_project

    with live_project("mcp", template="csv-batch", dev=True) as project:
        project.write("workflows/ingestion/csv/broken.py", BROKEN)
        project.start(ready_timeout=900)
        project.phlo("materialize", "dlt_events", timeout=900)
        project.write("semantic/events.yml", METRICS)
        yield project


def _call(
    project: LiveProject,
    tool: str | None,
    arguments: dict[str, Any] | None = None,
    *,
    changes: bool = False,
) -> Any:
    """Run one MCP session against the project: list tools, or call one."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    may_change = ["--enable-write-tools"] if changes else []
    server = StdioServerParameters(
        command=sys.executable,
        args=[
            *("-m", "phlo", "mcp", "serve", "--api-base-url", project.url("phlo-api")),
            *may_change,
        ],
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
    assert "only to read" in _call(project, "run_query", query)["payload"]["error"]["message"]


def _change(project: LiveProject, tool: str, **arguments: Any) -> Any:
    return _call(project, tool, arguments, changes=True)["payload"]


def test_an_agent_finds_the_environment_it_must_name(project: LiveProject) -> None:
    assert _call(project, "list_environments")["payload"]["default_environment"] == ENVIRONMENT
    refused = _call(project, "list_assets", {"env": "prod"})["payload"]["error"]
    assert "list_environments" in refused["hint"]


def test_an_agent_finds_out_why_a_run_failed(project: LiveProject) -> None:
    project.phlo("materialize", "dlt_broken", timeout=900, check=False)

    def failed() -> dict[str, Any] | None:
        page = _call(project, "list_runs", {"env": ENVIRONMENT, "status": "FAILURE"})
        return next(iter(page["payload"]["items"]), None)

    from phlo_testing.live import wait_until

    run = {"env": ENVIRONMENT, "run_id": wait_until(failed, describe="the failed run")["run_id"]}
    assert "source API said no" in json.dumps(_call(project, "explain_run", run)["payload"])
    problems = _call(project, "get_run_logs", {**run, "level": "problems"})["payload"]
    assert "source API said no" in json.dumps(problems["items"])
    assert "source API said no" in json.dumps(_call(project, "list_failures", {"env": ENVIRONMENT}))


def test_an_agent_runs_an_asset_without_a_token(project: LiveProject) -> None:
    asked = {"env": ENVIRONMENT, "asset_key_path": "dlt_events", "partition_key": "2025-01-16"}
    checked = _change(project, "materialize_asset", **asked)
    assert checked["result"]["status"] == "DRY_RUN"
    started = _change(project, "materialize_asset", **asked, dry_run=False)
    assert "result" in started, started
    run = started["result"]["run_id"]

    def finished() -> bool:
        found = _call(project, "get_run", {"env": ENVIRONMENT, "run_id": run})["payload"]
        assert found["status"] != "FAILURE", found
        return found["status"] == "SUCCESS"

    from phlo_testing.live import wait_until

    wait_until(finished, timeout=300, describe="the run the agent started")


def test_a_refused_workflow_does_not_block_the_next_one(project: LiveProject) -> None:
    asked = {"domain": "csv", "table": "events", "unique_key": "id", "provider": "dlt"}
    for _ in range(2):
        refused = _change(project, "create_workflow", **asked)["error"]
        assert "already exist" in refused["message"]
    made = _change(project, "create_workflow", **{**asked, "table": "gears"})
    assert "workflows/ingestion/csv/gears.py" in made["files"]


def test_an_agent_works_on_a_branch(project: LiveProject) -> None:
    name = f"{ENVIRONMENT}-agent"
    created = _change(project, "create_branch", env=ENVIRONMENT, name=name)
    assert created["status"] == "succeeded", created
    page = _call(project, "list_branches", {"env": ENVIRONMENT})["payload"]
    (branch,) = [item for item in page["items"] if item["name"] == name]
    asked = {"env": ENVIRONMENT, "name": name}
    stale = _change(project, "delete_branch", **asked, expected_hash="0" * 64, confirmed=True)
    assert "changed" in stale["error"]["message"]
    deleted = _change(
        project, "delete_branch", **asked, expected_hash=branch["hash"], confirmed=True
    )
    assert deleted["status"] == "succeeded", deleted


def test_an_agent_reads_a_tables_history_and_records_an_incident(project: LiveProject) -> None:
    history = _call(project, "get_table_history", {"env": ENVIRONMENT, "table": "raw.events"})
    assert history["payload"]["snapshots"]["items"]
    opened = _change(
        project,
        "create_incident",
        env=ENVIRONMENT,
        asset_id="dlt_events",
        kind="freshness",
        title="Events are late",
        evidence_id="late-1",
        evidence={"seen_by": "agent"},
    )
    change = {"env": ENVIRONMENT, "incident_id": opened["id"], "version": opened["version"]}
    seen = _change(project, "update_incident", **change, status="acknowledged")
    assert seen["status"] == "acknowledged"
