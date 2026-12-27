"""Register the MCP agent prompts."""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer


def _register_prompts(mcp: MCPServer) -> None:
    @mcp.prompt(name="phlo.debug_run")
    def debug_run(run_id: str) -> str:
        """Guide an agent through run failure debugging with Phlo tools."""
        return (
            f"Debug Phlo run {run_id}. Use list_environments to find its environment, then "
            "explain_run for the recorded cause and get_run_logs with level=problems for the "
            "lines around it. Explain the root cause and propose the smallest safe fix."
        )

    @mcp.prompt(name="phlo.triage_failure")
    def triage_failure(asset_key: str) -> str:
        """Guide an agent through asset failure triage."""
        return (
            f"Triage the latest failure for Phlo asset {asset_key}. Use "
            "list_failures to find it, explain_run for the recorded cause, and get_run_logs "
            "for the lines around it. Summarize impact, suspected cause, and remediation steps."
        )

    @mcp.prompt(name="phlo.audit_asset")
    def audit_asset(asset_key: str) -> str:
        """Guide an agent through an asset health audit."""
        return (
            f"Audit Phlo asset {asset_key}. Inspect asset metadata, schema, recent "
            "materializations, traces, logs, and downstream impact. Return risks, evidence, "
            "and prioritized fixes."
        )

    @mcp.prompt(name="phlo.plan_backfill")
    def plan_backfill(asset_key: str, partition_range: str) -> str:
        """Guide an agent through safe backfill planning."""
        return (
            f"Plan a safe backfill for Phlo asset {asset_key} over {partition_range}. Use "
            "list_partitions first, and describe_action for asset_backfill. Call out expected "
            "partitions and caveats, and ask for it with do_action only if the plan is safe."
        )

    @mcp.prompt(name="phlo.scaffold_workflow")
    def scaffold_workflow(domain: str, table: str) -> str:
        """Guide an agent through workflow scaffolding ."""
        return (
            f"Scaffold a Phlo workflow for domain {domain} and table {table}. Look at "
            "list_templates, then ask for create_workflow with do_action. Validate it with "
            "validate_workflow, and say how to load its first data."
        )
