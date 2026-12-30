"""Register tools for jobs, schedules, held runs, branches, problems, table history and models.

Each reads the same API route as Observatory. ``_tools_actions`` changes them.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated, Any, Literal
from urllib.parse import quote

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from phlo_mcp.api_client import Environment, PhloApiClient, asset_path
from phlo_mcp.tracing import CanonicalTracer, trace_tool


def _part(value: str) -> str:
    return quote(value, safe="")


def _register_lakehouse_tools(
    client: PhloApiClient, tracer: CanonicalTracer, mcp: MCPServer
) -> None:
    def answer(payload: dict[str, Any]) -> dict[str, Any]:
        return {"api_base_url": client.api_base_url, "payload": payload}

    @mcp.tool()
    @trace_tool
    def list_jobs(env: Environment) -> dict[str, Any]:
        """List jobs and the assets each one runs."""
        with tracer.start_as_current_span("phlo.orchestrator.jobs"):
            return answer(client.read("/api/v1/jobs", env))

    @mcp.tool()
    @trace_tool
    def list_schedules(env: Environment) -> dict[str, Any]:
        """List schedules and automations: what each starts, its cron, and whether it is running."""
        with tracer.start_as_current_span("phlo.orchestrator.schedules"):
            return answer(client.read("/api/v1/schedules", env))

    @mcp.tool()
    @trace_tool
    def list_partitions(
        asset_key_path: str, env: Environment, limit: int = 100, cursor: str | None = None
    ) -> dict[str, Any]:
        """List partition keys for an asset, newest first."""
        with tracer.start_as_current_span("phlo.orchestrator.asset.partitions"):
            path = f"{asset_path(asset_key_path)}/partitions"
            return answer(client.read(path, env, limit=limit, cursor=cursor))

    @mcp.tool()
    @trace_tool
    def list_loads(
        env: Environment,
        limit: Annotated[int, Field(ge=1, le=100)] = 50,
        after: str | None = None,
    ) -> dict[str, Any]:
        """List recent loads from sources, newest first, with the rows and failures of each."""
        with tracer.start_as_current_span("phlo.ingestion.loads"):
            return answer(client.read("/api/v1/loads", env, limit=limit, after=after))

    @mcp.tool()
    @trace_tool
    def list_checked_runs(env: Environment) -> dict[str, Any]:
        """List runs that check data on a private copy before it goes live (write, audit, publish).

        approval.state is awaiting for a run held for a decision.
        """
        with tracer.start_as_current_span("phlo.wap.runs"):
            return answer(client.read("/api/v1/wap/runs", env))

    @mcp.tool()
    @trace_tool
    def list_branches(env: Environment) -> dict[str, Any]:
        """List catalogue branches. A lakehouse without branches answers with none."""
        with tracer.start_as_current_span("phlo.catalog.branches"):
            return answer(client.read("/api/v1/branches", env))

    @mcp.tool()
    @trace_tool
    def diff_branch(env: Environment, branch: str, target: str) -> dict[str, Any]:
        """List the tables that differ between a branch and the branch it would merge into."""
        with tracer.start_as_current_span("phlo.catalog.branch_diff"):
            path = f"/api/v1/branches/{_part(branch)}/diff"
            return answer(client.read(path, env, target=target))

    @mcp.tool()
    @trace_tool
    def list_dropped_tables(
        env: Environment, days: Annotated[int, Field(ge=1, le=3650)] = 30
    ) -> dict[str, Any]:
        """List tables dropped in the last days that can be brought back, the last one first."""
        with tracer.start_as_current_span("phlo.tables.dropped"):
            return answer(client.read("/api/v1/dropped-tables", env, days=days))

    _register_record_tools(answer, client, tracer, mcp)


def _register_record_tools(
    answer: Callable[[dict[str, Any]], dict[str, Any]],
    client: PhloApiClient,
    tracer: CanonicalTracer,
    mcp: MCPServer,
) -> None:
    @mcp.tool()
    @trace_tool
    def list_problems(
        env: Environment,
        state: Literal["open", "over", "all"] = "open",
        table: Annotated[str | None, Field(description="Only problems with this asset.")] = None,
        limit: Annotated[int, Field(ge=1, le=500)] = 100,
        after: str | None = None,
    ) -> dict[str, Any]:
        """List what needs someone, newest first: failed loads, failed checks, late tables, reports."""
        with tracer.start_as_current_span("phlo.problems.list"):
            path = "/api/v1/problems"
            return answer(
                client.read(path, env, state=state, asset=table, limit=limit, after=after)
            )

    @mcp.tool()
    @trace_tool
    def get_problem(env: Environment, problem_id: str) -> dict[str, Any]:
        """Get one problem: its tables, who is on it, its notes, what was found out, and earlier times.

        To keep what you find out with it, ask for the action ``problem_finding``.
        """
        with tracer.start_as_current_span("phlo.problems.get"):
            return answer(client.read(f"/api/v1/problems/{_part(problem_id)}", env))

    @mcp.tool()
    @trace_tool
    def get_table_history(
        env: Environment, table: str, limit: Annotated[int, Field(ge=1, le=100)] = 20
    ) -> dict[str, Any]:
        """Get the versions of a table (as schema.table) and how its columns changed."""
        with tracer.start_as_current_span("phlo.tables.history"):
            path = f"/api/v1/tables/{_part(table)}"
            snapshots = client.read(f"{path}/snapshots", env, limit=limit)
            if "error" in snapshots:
                return answer(snapshots)
            schemas = client.read(f"{path}/schema-history", env, limit=limit)
            return answer({"snapshots": snapshots, "schemas": schemas})

    @mcp.tool()
    @trace_tool
    def get_table_access(env: Environment, table: str) -> dict[str, Any]:
        """Say who sees masked columns or filtered rows of a table (as schema.table)."""
        with tracer.start_as_current_span("phlo.tables.access"):
            return answer(client.read(f"/api/v1/tables/{_part(table)}/access", env))

    @mcp.tool()
    @trace_tool
    def list_models(env: Environment) -> dict[str, Any]:
        """List the project's SQL models and the engine that builds them."""
        with tracer.start_as_current_span("phlo.transform.models"):
            return answer(client.read("/api/v1/transform", env))

    @mcp.tool()
    @trace_tool
    def get_model_source(env: Environment, model: str) -> dict[str, Any]:
        """Get a model's SQL and file, by the model name in list_models.

        fixed_because says why it cannot be changed from here, if so.
        """
        with tracer.start_as_current_span("phlo.transform.source"):
            return answer(client.read(f"/api/v1/transform/models/{_part(model)}/source", env))

    @mcp.tool()
    @trace_tool
    def list_model_changes(env: Environment) -> dict[str, Any]:
        """List the changes people and agents wrote for models, and how far each one is."""
        with tracer.start_as_current_span("phlo.changes.list"):
            return answer(client.read("/api/v1/changes", env))

    @mcp.tool()
    @trace_tool
    def get_model_change(env: Environment, change_id: str) -> dict[str, Any]:
        """Get a change: its text, what trying it gave, and what reviewers said."""
        with tracer.start_as_current_span("phlo.changes.get"):
            return answer(client.read(f"/api/v1/changes/{_part(change_id)}", env))
