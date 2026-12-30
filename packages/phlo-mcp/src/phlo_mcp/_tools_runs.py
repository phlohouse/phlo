"""Register run history and correlated log tools."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any, Literal
from urllib.parse import quote

from pydantic import Field

from phlo_mcp.tracing import CanonicalTracer, trace_tool

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

    from phlo_mcp.api_client import Environment, PhloApiClient


def _register_run_tools(client: PhloApiClient, tracer: CanonicalTracer, mcp: MCPServer) -> None:
    @mcp.tool()
    @trace_tool
    def list_runs(
        env: Environment,
        limit: Annotated[int, Field(ge=1, le=100)] = 100,
        job_id: str | None = None,
        status: str | None = None,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """List canonical runs, optionally filtered by job ID or status."""
        payload = client.list_runs(env, limit=limit, job_id=job_id, status=status, cursor=cursor)
        return {"api_base_url": client.api_base_url, "payload": payload}

    @mcp.tool()
    @trace_tool
    def get_run(run_id: str, env: Environment) -> dict[str, Any]:
        """Read canonical run detail."""
        return {"api_base_url": client.api_base_url, "payload": client.get_run(run_id, env)}

    @mcp.tool()
    @trace_tool
    def get_materialization_history(
        asset_key_path: str,
        env: Environment,
        limit: Annotated[int, Field(ge=1, le=100)] = 10,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """Get recent successful materializations for an asset."""
        with tracer.start_as_current_span("phlo.orchestrator.materialization_history"):
            page = client.get_materialization_history(
                asset_key_path, env, limit=limit, cursor=cursor
            )
            return {
                "api_base_url": client.api_base_url,
                "asset_key_path": asset_key_path,
                "events": page if "error" in page else page["items"],
                "next_cursor": page.get("next_cursor"),
            }

    @mcp.tool()
    @trace_tool
    def get_run_logs(
        run_id: str,
        env: Environment,
        level: Literal["problems", "info", "debug"] = "info",
        query: str | None = None,
        after: Annotated[int, Field(ge=0)] = 0,
        limit: Annotated[int, Field(ge=1, le=2000)] = 200,
    ) -> dict[str, Any]:
        """Get a run's own log lines, numbered from its start.

        problems keeps errors and warnings, and query finds text in a line. To
        read on, or to follow a running run, pass the last line's number as after.
        """
        with tracer.start_as_current_span("phlo.runs.logs"):
            return {
                "api_base_url": client.api_base_url,
                "payload": client.get_run_logs(
                    run_id, env, level=level, query=query, after=after, limit=limit
                ),
            }

    @mcp.tool()
    @trace_tool
    def explain_run(run_id: str, env: Environment) -> dict[str, Any]:
        """Say what a run did, table by table, and why it failed.

        reason is what the run recorded, with the file and line for a fault in
        the project's code. probably lists guesses.
        """
        with tracer.start_as_current_span("phlo.runs.story"):
            return {
                "api_base_url": client.api_base_url,
                "payload": client.read(f"/api/v1/runs/{quote(run_id, safe='')}/story", env),
            }

    @mcp.tool()
    @trace_tool
    def list_failures(
        env: Environment, hours: Annotated[int, Field(ge=1, le=168)] = 24
    ) -> dict[str, Any]:
        """List what failed lately, grouped by cause, with counts of runs and tables."""
        with tracer.start_as_current_span("phlo.runs.failures"):
            return {
                "api_base_url": client.api_base_url,
                "payload": client.read("/api/v1/run-activity", env, hours=hours),
            }

    @mcp.tool()
    @trace_tool
    def get_run_trace_spans(
        run_id: str, limit: int = 500, cursor: str | None = None
    ) -> dict[str, Any]:
        """Get OTEL spans correlated to a specific run id."""
        with tracer.start_as_current_span("phlo.observability.run_spans"):
            payload = client.get_run_trace_spans(run_id, limit=limit, cursor=cursor)
            return {
                "api_base_url": client.api_base_url,
                "run_id": run_id,
                "spans": payload,
            }
