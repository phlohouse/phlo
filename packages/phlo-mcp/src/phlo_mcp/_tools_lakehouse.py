"""Register tools for jobs, schedules, held runs, branches, incidents, table history and models.

Each reads or calls the same API route as the Observatory. Two actions are left
to people, because the API asks for a person's proof: rolling a table back needs
a recent multi-factor sign-in, and merging a branch needs a signature.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated, Any, Literal
from urllib.parse import quote

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from phlo_mcp.api_client import Environment, PhloApiClient, asset_path
from phlo_mcp.tracing import CanonicalTracer, trace_tool

Severity = Literal["low", "medium", "high"]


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
        """List runs that check data on a branch before publishing it (write, audit, publish).

        approval.state is awaiting for a run held for a decision.
        """
        with tracer.start_as_current_span("phlo.wap.runs"):
            return answer(client.read("/api/v1/wap/runs", env))

    @mcp.tool()
    @trace_tool
    def list_branches(env: Environment) -> dict[str, Any]:
        """List catalog branches. A lake without branches answers with none."""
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
    def list_incidents(
        env: Environment,
        limit: Annotated[int, Field(ge=1, le=100)] = 50,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """List incidents, newest first, with their status, severity and owner."""
        with tracer.start_as_current_span("phlo.incidents.list"):
            return answer(client.read("/api/v1/incidents", env, limit=limit, cursor=cursor))

    @mcp.tool()
    @trace_tool
    def get_incident(env: Environment, incident_id: str) -> dict[str, Any]:
        """Get one incident and everything that happened on it."""
        with tracer.start_as_current_span("phlo.incidents.get"):
            path = f"/api/v1/incidents/{_part(incident_id)}"
            incident = client.read(path, env)
            if "error" in incident:
                return answer(incident)
            return answer({"incident": incident, "timeline": client.read(f"{path}/timeline", env)})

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

        fixed_because says why save_model_change does not take it, if so.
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


def _register_lakehouse_change_tools(
    _write_audit_context: Callable[[str, dict[str, Any], bool], dict[str, Any]],
    _append_audit_record: Callable[[dict[str, Any]], None],
    client: PhloApiClient,
    mcp: MCPServer,
) -> None:
    def record(operation: str, dry_run: bool = False, **target: Any) -> dict[str, Any]:
        given = {key: value for key, value in target.items() if value is not None}
        audit_context = _write_audit_context(operation, given, dry_run)
        _append_audit_record(audit_context)
        return audit_context

    def unconfirmed(audit_context: dict[str, Any]) -> dict[str, Any]:
        message = "Nothing was changed. Call again with confirmed=true to do it."
        return {
            "audit_context": audit_context,
            "payload": {"status": "skipped", "message": message},
        }

    @mcp.tool()
    @trace_tool
    def set_schedule(
        env: Environment, schedule_id: str, running: bool, confirmed: bool = False
    ) -> dict[str, Any]:
        """Start or stop a schedule from list_schedules. Needs confirmed=true."""
        audit_context = record(
            "set_schedule", not confirmed, env=env, schedule_id=schedule_id, running=running
        )
        if not confirmed:
            return unconfirmed(audit_context)
        payload = client.set_schedule(schedule_id, env, running=running)
        return {"audit_context": audit_context, "payload": payload}

    @mcp.tool()
    @trace_tool
    def decide_held_run(
        env: Environment,
        logical_run_id: str,
        candidate: str,
        decision: Literal["approved", "rejected"],
        reason: str | None = None,
        confirmed: bool = False,
    ) -> dict[str, Any]:
        """Approve or reject a run held before publishing. Ask a person first.

        Take logical_run_id and approval.candidate from list_checked_runs.
        Approving publishes the data. Rejecting needs a reason. Needs confirmed=true.
        """
        audit_context = record(
            "decide_held_run",
            not confirmed,
            env=env,
            logical_run_id=logical_run_id,
            candidate=candidate,
            decision=decision,
            reason=reason,
        )
        if not confirmed:
            return unconfirmed(audit_context)
        body = {"decision": decision, "candidate": candidate, "reason": reason}
        path = f"/api/v1/wap/runs/{_part(logical_run_id)}/approval"
        return {
            "audit_context": audit_context,
            "payload": client.change("POST", path, env, json=body),
        }

    @mcp.tool()
    @trace_tool
    def create_branch(env: Environment, name: str, from_ref: str | None = None) -> dict[str, Any]:
        """Create a catalog branch. Its name must start with the environment's name and a dash."""
        audit_context = record("create_branch", env=env, name=name, from_ref=from_ref)
        body = {"name": name, "from_ref": from_ref}
        payload = client.change("POST", "/api/v1/branches", env, json=body)
        return {"audit_context": audit_context, "payload": payload}

    @mcp.tool()
    @trace_tool
    def delete_branch(
        env: Environment, name: str, expected_hash: str, confirmed: bool = False
    ) -> dict[str, Any]:
        """Delete a branch and every change only it holds. This cannot be undone.

        expected_hash is the branch's hash in list_branches. Needs confirmed=true.
        """
        audit_context = record(
            "delete_branch", not confirmed, env=env, name=name, expected_hash=expected_hash
        )
        if not confirmed:
            return unconfirmed(audit_context)
        path, body = f"/api/v1/branches/{_part(name)}", {"expected_hash": expected_hash}
        return {
            "audit_context": audit_context,
            "payload": client.change("DELETE", path, env, json=body),
        }

    @mcp.tool()
    @trace_tool
    def undrop_table(
        env: Environment,
        table: str,
        drop_id: str,
        as_name: str | None = None,
        confirmed: bool = False,
    ) -> dict[str, Any]:
        """Bring back a dropped table with its rows. Needs confirmed=true.

        Take table and drop_id from list_dropped_tables. When name_taken is
        true, give as_name, as schema.table.
        """
        audit_context = record(
            "undrop_table", not confirmed, env=env, table=table, drop_id=drop_id, as_name=as_name
        )
        if not confirmed:
            return unconfirmed(audit_context)
        body = {"table": table, "drop_id": drop_id, "as_name": as_name}
        payload = client.change("POST", "/api/v1/dropped-tables/restore", env, json=body)
        return {"audit_context": audit_context, "payload": payload}

    _register_incident_tools(record, client, mcp)
    _register_model_tools(record, client, mcp)


def _register_incident_tools(
    record: Callable[..., dict[str, Any]], client: PhloApiClient, mcp: MCPServer
) -> None:
    @mcp.tool()
    @trace_tool
    def create_incident(
        env: Environment,
        asset_id: str,
        kind: str,
        title: str,
        evidence_id: str,
        evidence: dict[str, Any],
        severity: Severity = "medium",
        description: str = "",
    ) -> dict[str, Any]:
        """Open an incident on an asset.

        evidence_id names what shows the problem, such as a run ID, and evidence
        holds its facts. The same evidence_id does not open a second incident.
        """
        audit_context = record(
            "create_incident", env=env, asset_id=asset_id, kind=kind, evidence_id=evidence_id
        )
        body = {
            "asset_id": asset_id,
            "kind": kind,
            "title": title,
            "evidence_id": evidence_id,
            "evidence": evidence,
            "severity": severity,
            "description": description,
        }
        payload = client.change("POST", "/api/v1/incidents", env, json=body)
        return {"audit_context": audit_context, "payload": payload}

    @mcp.tool()
    @trace_tool
    def update_incident(
        env: Environment,
        incident_id: str,
        version: int,
        status: Literal["open", "acknowledged"] | None = None,
        severity: Severity | None = None,
        owner: str | None = None,
        comment: str | None = None,
    ) -> dict[str, Any]:
        """Acknowledge or reopen an incident, change its severity or owner, or comment on it.

        A person resolves it, in Observatory, because that needs their signature.

        version is the incident's version in get_incident, so that a change made
        since is not lost.
        """
        change = {"status": status, "severity": severity, "owner": owner, "comment": comment}
        body = {key: value for key, value in change.items() if value is not None}
        audit_context = record("update_incident", env=env, incident_id=incident_id, **body)
        payload = client.change(
            "PATCH",
            f"/api/v1/incidents/{_part(incident_id)}",
            env,
            json=body,
            headers={"If-Match": str(version)},
        )
        return {"audit_context": audit_context, "payload": payload}


def _register_model_tools(
    record: Callable[..., dict[str, Any]], client: PhloApiClient, mcp: MCPServer
) -> None:
    @mcp.tool()
    @trace_tool
    def save_model_change(
        env: Environment,
        model: str,
        sql: str,
        note: str,
        new_model: bool = False,
        change_id: str | None = None,
        digest: str | None = None,
    ) -> dict[str, Any]:
        """Keep new SQL for a model as a change, leaving the project's file alone.

        note says in a sentence what it is for. new_model makes a model called
        model from a query. To write a change again, pass its change_id and the
        digest in get_model_change. A person puts it live.
        """
        audit_context = record("save_model_change", env=env, model=model, change_id=change_id)
        if change_id is None:
            path, name = ("/new-model", "name") if new_model else ("", "model")
            body = {name: model, "sql": sql, "note": note}
            payload = client.change("POST", f"/api/v1/changes{path}", env, json=body)
        else:
            path = f"/api/v1/changes/{_part(change_id)}"
            kept = client.read(path, env)
            if "error" in kept:
                return {"audit_context": audit_context, "payload": kept}
            files = [item["path"] for item in kept["contents"] if item["path"].endswith(".sql")]
            body = {
                "digest": digest or "",
                "note": note,
                "contents": dict.fromkeys(files[:1], sql),
            }
            payload = client.change("PUT", path, env, json=body)
        return {"audit_context": audit_context, "payload": payload}

    @mcp.tool()
    @trace_tool
    def try_model_change(env: Environment, change_id: str) -> dict[str, Any]:
        """Build a change and what depends on it on a copy of the lakehouse.

        It takes a while. get_model_change then says what would be different.
        """
        audit_context = record("try_model_change", env=env, change_id=change_id)
        path = f"/api/v1/changes/{_part(change_id)}/try"
        return {"audit_context": audit_context, "payload": client.change("POST", path, env)}

    @mcp.tool()
    @trace_tool
    def ask_for_model_review(env: Environment, change_id: str) -> dict[str, Any]:
        """Ask people to look at a change. They approve it and put it live."""
        audit_context = record("ask_for_model_review", env=env, change_id=change_id)
        path = f"/api/v1/changes/{_part(change_id)}/ask"
        return {"audit_context": audit_context, "payload": client.change("POST", path, env)}
