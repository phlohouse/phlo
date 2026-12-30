"""Register read-only tools for the lakehouse's data: metrics, tables and SQL.

They use the same API as the Observatory Query and Metrics pages, so the
project's query engine, access policies, masking, limits and audit apply.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any

from pydantic import Field

from phlo_mcp.tracing import CanonicalTracer, trace_tool

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

    from phlo_mcp.api_client import Environment, PhloApiClient


def _register_query_tools(client: PhloApiClient, tracer: CanonicalTracer, mcp: MCPServer) -> None:
    def answer(payload: dict[str, Any]) -> dict[str, Any]:
        return {"api_base_url": client.api_base_url, "payload": payload}

    @mcp.tool()
    @trace_tool
    def list_metrics(env: Environment) -> dict[str, Any]:
        """List the project's agreed metrics, what each means and the dimensions it can use.

        Read this before working out a figure in SQL: a metric defined here is
        the project's own definition of it.
        """
        with tracer.start_as_current_span("phlo.query.metrics"):
            return answer(client.get_semantic_catalog(env))

    @mcp.tool()
    @trace_tool
    def query_metrics(
        env: Environment,
        metrics: list[str],
        dimensions: list[str] | None = None,
        where: list[str] | None = None,
        having: list[str] | None = None,
        order_by: list[str] | None = None,
        limit: int = 100,
    ) -> dict[str, Any]:
        """Compute metrics from list_metrics, grouped by dimensions.

        Give a time dimension a grain, such as ordered_at__month. where filters
        on dimensions, having on the result, and order_by takes result columns
        (-revenue for descending). The answer includes the SQL that ran.
        """
        with tracer.start_as_current_span("phlo.query.semantic"):
            return answer(
                client.query_metrics(
                    env,
                    metrics=metrics,
                    dimensions=dimensions or [],
                    where=where or [],
                    having=having or [],
                    order_by=order_by or [],
                    limit=limit,
                )
            )

    @mcp.tool()
    @trace_tool
    def list_query_tables(env: Environment, search: str | None = None) -> dict[str, Any]:
        """List tables that run_query can read, and the query engine's SQL dialect.

        search finds tables and columns by part of their name. Without it, only
        the first 100 tables are listed.
        """
        with tracer.start_as_current_span("phlo.query.tables"):
            return answer(client.list_query_tables(env, search=search))

    @mcp.tool()
    @trace_tool
    def describe_query_table(env: Environment, schema: str, table: str) -> dict[str, Any]:
        """Get a table's columns, types and comments, and how it is defined."""
        with tracer.start_as_current_span("phlo.query.table"):
            return answer(client.describe_query_table(env, schema=schema, table=table))

    @mcp.tool()
    @trace_tool
    def run_query(
        env: Environment, sql: str, row_limit: Annotated[int, Field(ge=1, le=1000)] = 100
    ) -> dict[str, Any]:
        """Run one read-only SELECT on the lakehouse and return its first rows.

        Write it in the dialect that list_query_tables gives. SELECT ... FROM
        semantic.metrics reads the metrics from list_metrics. Anything that
        would change data is refused. ai_classify(text, ['one', 'two']),
        ai_filter(text, 'question'), ai_extract(text, 'what to find') and
        ai_complete(prompt) have the project's language model read each text,
        if it has one, so narrow the rows first.
        """
        with tracer.start_as_current_span("phlo.query.sql"):
            return answer(client.run_query(env, sql, row_limit=row_limit))
