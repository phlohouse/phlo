"""Live test: the MCP server reads a fresh lakehouse through the phlo API.

Starts a new project's default stack, runs the template pipeline, then
launches ``phlo mcp serve`` the way an MCP client would (over stdio) and
calls its tools. The assets and runs it returns are the ones the pipeline
just produced. What changes something waits until the test approves it, as a person
would in Observatory.
"""

from __future__ import annotations

import asyncio
import json
import sys
from collections.abc import Iterator
from typing import TYPE_CHECKING, Any

import httpx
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
        project.write("domains/csv/ingest/broken.py", BROKEN)
        project.start(ready_timeout=900)
        project.phlo("run", "dlt_events", timeout=900)
        project.write("domains/shop/metrics/events.yml", METRICS)
        yield project


def _call(
    project: LiveProject,
    tool: str | None,
    arguments: dict[str, Any] | None = None,
) -> Any:
    """Run one MCP session against the project: list tools, or call one."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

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


def test_server_offers_its_tools(project: LiveProject) -> None:
    tools = _call(project, None)
    assert {"list_assets", "list_runs", "find_actions", "do_action"} <= set(tools)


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


def _ask(project: LiveProject, action: str, **arguments: Any) -> Any:
    """Ask for a change as an agent."""
    asked = {"action": action, "arguments": arguments, "why": "The live test needs it."}
    return _call(project, "do_action", asked)["payload"]


def _change(project: LiveProject, action: str, **arguments: Any) -> Any:
    """Ask for a change, approve it as a person, and wait for its end."""
    from phlo_testing.live import wait_until

    asked = _ask(project, action, **arguments)
    assert asked.get("state") == "pending", asked
    url = f"{project.url('phlo-api')}/api/v1/action-requests/{asked['id']}/decide"
    httpx.post(url, json={"decision": "approve"}, timeout=30).raise_for_status()
    ended: dict[str, Any] = {}

    def over() -> bool:
        ended.update(_call(project, "get_request", {"request_id": asked["id"], "wait_seconds": 30}))
        return ended["payload"]["state"] in {"done", "failed"}

    wait_until(over, timeout=300, describe=f"the end of {action}")
    return ended["payload"]


def test_an_agent_finds_the_environment_it_must_name(project: LiveProject) -> None:
    assert _call(project, "list_environments")["payload"]["default_environment"] == ENVIRONMENT
    refused = _call(project, "list_assets", {"env": "prod"})["payload"]["error"]
    assert "list_environments" in refused["hint"]


def test_an_agent_finds_out_why_a_run_failed(project: LiveProject) -> None:
    project.phlo("run", "dlt_broken", timeout=900, check=False)

    def failed() -> dict[str, Any] | None:
        page = _call(project, "list_runs", {"env": ENVIRONMENT, "status": "FAILURE"})
        return next(iter(page["payload"]["items"]), None)

    from phlo_testing.live import wait_until

    run = {"env": ENVIRONMENT, "run_id": wait_until(failed, describe="the failed run")["run_id"]}
    assert "source API said no" in json.dumps(_call(project, "explain_run", run)["payload"])
    problems = _call(project, "get_run_logs", {**run, "level": "problems"})["payload"]
    assert "source API said no" in json.dumps(problems["items"])
    assert "source API said no" in json.dumps(_call(project, "list_failures", {"env": ENVIRONMENT}))


def test_nothing_runs_until_a_person_approves_it(project: LiveProject) -> None:
    asked = {"env": ENVIRONMENT, "asset_id": "dlt_events", "partition_key": "2025-01-16"}
    before = _call(project, "list_runs", {"env": ENVIRONMENT})["payload"]["items"]
    waiting = _ask(project, "asset_run", **asked)
    assert waiting["state"] == "pending"
    assert _call(project, "list_runs", {"env": ENVIRONMENT})["payload"]["items"] == before

    done = _change(project, "asset_run", **asked)
    assert done["id"] == waiting["id"]
    assert done["state"] == "done", done
    (run,) = done["steps"][0]["result"]["run_ids"]
    found = _call(project, "get_run", {"env": ENVIRONMENT, "run_id": run})["payload"]
    assert found["status"] == "SUCCESS"


def test_an_agent_finds_what_it_can_do(project: LiveProject) -> None:
    found = _call(project, "find_actions", {"search": "scaffold pipeline"})["payload"]
    assert "create_pipeline" in [item["name"] for item in found["items"]]
    takes = _call(project, "describe_action", {"action": "create_pipeline"})["payload"]["takes"]
    assert {"domain", "table", "unique_key"} <= set(takes["required"])
    asked = {"domain": "csv", "table": "gears", "unique_key": "id", "provider": "dlt"}
    made = _change(project, "create_pipeline", **asked)
    assert made["state"] == "done", made


def test_an_agent_works_on_a_branch(project: LiveProject) -> None:
    name = f"{ENVIRONMENT}-agent"
    created = _change(project, "branch_create", env=ENVIRONMENT, name=name)
    assert created["state"] == "done", created
    page = _call(project, "list_branches", {"env": ENVIRONMENT})["payload"]
    (branch,) = [item for item in page["items"] if item["name"] == name]
    asked = {"env": ENVIRONMENT, "branch_name": name}
    stale = _change(project, "branch_delete", **asked, expected_hash="0" * 64)
    assert stale["state"] == "failed"
    assert "changed" in stale["steps"][0]["said"]
    deleted = _change(project, "branch_delete", **asked, expected_hash=branch["hash"])
    assert deleted["state"] == "done", deleted


def test_an_agent_reads_a_tables_history_and_reports_a_problem(project: LiveProject) -> None:
    history = _call(project, "get_table_history", {"env": ENVIRONMENT, "table": "raw.events"})
    assert history["payload"]["snapshots"]["items"]
    reported = _change(
        project,
        "problem_report",
        env=ENVIRONMENT,
        asset_id="dlt_events",
        title="Events are missing",
        says="None from Tuesday",
    )["steps"][0]["result"]
    noted = {"env": ENVIRONMENT, "problem_id": reported["id"], "text": "The export was empty."}
    assert _change(project, "problem_note", **noted)["state"] == "done"
    listed = _call(project, "list_problems", {"env": ENVIRONMENT})["payload"]["items"]
    assert reported["id"] in [problem["id"] for problem in listed]
    problem = _call(project, "get_problem", {"env": ENVIRONMENT, "problem_id": reported["id"]})[
        "payload"
    ]
    assert [note["text"] for note in problem["all_notes"]] == ["The export was empty."]
