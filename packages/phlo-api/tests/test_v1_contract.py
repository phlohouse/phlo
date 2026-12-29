"""Phase-0 contract and mounted-route inventory checks."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from phlo_api.incidents import (
    _decode_cursor,
    _decode_policy_cursor,
    _encode_cursor,
    _encode_policy_cursor,
)
from phlo_api.main import app
from phlo_api.v1_contract import ServicesResponse


def test_incident_cursor_binds_environment_and_collection():
    from datetime import UTC, datetime

    cursor = _encode_cursor("prod", "incidents", datetime.now(UTC), "incident-1")
    assert _decode_cursor(cursor, "prod", "incidents")[1] == "incident-1"
    for env, kind, malformed in (
        ("staging", "incidents", cursor),
        ("prod", "activity", cursor),
        ("prod", "incidents", "not-a-cursor"),
    ):
        with pytest.raises(HTTPException) as error:
            _decode_cursor(malformed, env, kind)
        assert error.value.status_code == 400


def test_asset_policy_cursor_binds_environment() -> None:
    cursor = _encode_policy_cursor("prod", "warehouse.orders")
    assert _decode_policy_cursor(cursor, "prod") == "warehouse.orders"
    with pytest.raises(HTTPException) as error:
        _decode_policy_cursor(cursor, "staging")
    assert error.value.status_code == 400


def test_service_wire_values_reject_display_labels_missing_evidence_and_bad_metrics() -> None:
    base = {
        "env": "staging",
        "items": [
            {
                "id": "dagster",
                "status": "healthy",
                "observed_at": "2026-09-25T09:31:04Z",
                "response_time_seconds": 0.25,
            }
        ],
        "next_cursor": None,
    }
    assert (
        ServicesResponse.model_validate_json(json.dumps(base)).items[0].response_time_seconds
        == 0.25
    )
    for changed in (
        {"status": "All systems operational"},
        {"status": "healthy", "observed_at": None},
        {"observed_at": "5 minutes ago"},
        {"observed_at": "2026-09-25T09:31:04"},
        {"response_time_seconds": -0.1},
        {"response_time_seconds": "250 ms"},
        {"duration": "fast"},
    ):
        with pytest.raises(ValidationError):
            ServicesResponse.model_validate_json(
                json.dumps({**base, "items": [{**base["items"][0], **changed}]})
            )
    missing = {
        **base,
        "items": [
            {
                **base["items"][0],
                "status": "unavailable",
                "observed_at": None,
                "response_time_seconds": None,
            }
        ],
    }
    assert (
        ServicesResponse.model_validate_json(json.dumps(missing)).items[0].status == "unavailable"
    )


def test_documented_route_decisions_partition_the_mounted_inventory() -> None:
    root = Path(__file__).resolve().parents[3]
    reference = json.loads(
        (root / "docs/reference/generated/http-api.json").read_text(encoding="utf-8")
    )
    documented = {(entry["method"], entry["path"]) for entry in reference["endpoints"]}
    mounted = {
        (method.upper(), path)
        for path, operations in app.openapi()["paths"].items()
        for method in operations
        if method.lower() in {"get", "post", "put", "patch", "delete"}
    }
    assert documented == mounted
    assert {path for _, path in mounted if path.startswith("/api/v1/")} == {
        "/api/v1/me",
        "/api/v1/me/role",
        "/api/v1/environments",
        "/api/v1/services",
        "/api/v1/readiness",
        "/api/v1/action-availability",
        "/api/v1/actions",
        "/api/v1/actions/{name}",
        "/api/v1/actions/{name}/look",
        "/api/v1/action-requests",
        "/api/v1/action-requests/{request_id}",
        "/api/v1/action-requests/{request_id}/decide",
        "/api/v1/action-requests/{request_id}/undo",
        "/api/v1/agents/levels",
        "/api/v1/events",
        "/api/v1/jobs",
        "/api/v1/jobs/{job_id}",
        "/api/v1/jobs/{job_id}/description",
        "/api/v1/jobs/{job_id}/partitions",
        "/api/v1/jobs/{job_id}/schedules",
        "/api/v1/jobs/{job_id}/patterns",
        "/api/v1/jobs/{job_id}/summary",
        "/api/v1/jobs/{job_id}/launch",
        "/api/v1/query/catalog",
        "/api/v1/query/catalog/objects",
        "/api/v1/query/catalog/details",
        "/api/v1/query/catalog/sample",
        "/api/v1/query/catalog/search",
        "/api/v1/query/refs",
        "/api/v1/query/engines",
        "/api/v1/queries",
        "/api/v1/queries/history",
        "/api/v1/queries/explain",
        "/api/v1/queries/rows",
        "/api/v1/queries/{query_id}",
        "/api/v1/queries/{query_id}/cancel",
        "/api/v1/queries/{query_id}/csv",
        "/api/v1/queries/saved",
        "/api/v1/queries/saved/{query_id}",
        "/api/v1/assistant",
        "/api/v1/assistant/asks",
        "/api/v1/assistant/asks/{ask_id}",
        "/api/v1/assistant/asks/{ask_id}/settle",
        "/api/v1/assistant/suggestions",
        "/api/v1/assistant/chats",
        "/api/v1/assistant/chats/{chat_id}",
        "/api/v1/assistant/models",
        "/api/v1/assistant/record",
        "/api/v1/assistant/asks/{ask_id}/offers/{number}/do",
        "/api/v1/assistant/asks/{ask_id}/offers/{number}/dismiss",
        "/api/v1/project-files",
        "/api/v1/project-files/search",
        "/api/v1/project-files/text",
        "/api/v1/assistant/test",
        "/api/v1/descriptions",
        "/api/v1/turned-off",
        "/api/v1/semantic",
        "/api/v1/semantic/by-day",
        "/api/v1/semantic/descriptions",
        "/api/v1/semantic/metrics",
        "/api/v1/semantic/compile",
        "/api/v1/semantic/query",
        "/api/v1/connect",
        "/api/v1/workbook-editor/{path}",
        "/api/v1/workbooks",
        "/api/v1/workbooks/look",
        "/api/v1/workbooks/{name}",
        "/api/v1/workbooks/{name}/files",
        "/api/v1/workbooks/{name}/files/{filename}",
        "/api/v1/workbooks/{name}/files/{filename}/content",
        "/api/v1/workbooks/{name}/files/{filename}/set-aside",
        "/api/v1/workbooks/{name}/leave-out",
        "/api/v1/workbooks/{name}/load",
        "/api/v1/reports",
        "/api/v1/reports/people",
        "/api/v1/reports/format",
        "/api/v1/reports/starter",
        "/api/v1/reports/preview",
        "/api/v1/reports/{name}",
        "/api/v1/reports/{name}/page",
        "/api/v1/reports/{name}/pdf",
        "/api/v1/reports/{name}/words",
        "/api/v1/reports/{name}/build",
        "/api/v1/notebooks",
        "/api/v1/notebooks/content",
        "/api/v1/notebooks/move",
        "/api/v1/notebooks/schedule",
        "/api/v1/notebooks/outputs",
        "/api/v1/notebooks/runs",
        "/api/v1/notebooks/git",
        "/api/v1/notebooks/git/commit",
        "/api/v1/notebooks/kernels",
        "/api/v1/notebooks/kernels/{kernel_id}",
        "/api/v1/notebooks/kernels/{kernel_id}/runs",
        "/api/v1/notebooks/kernels/{kernel_id}/runs/{run_id}",
        "/api/v1/notebooks/kernels/{kernel_id}/variables",
        "/api/v1/notebooks/kernels/{kernel_id}/packages",
        "/api/v1/notebooks/kernels/{kernel_id}/complete",
        "/api/v1/notebooks/kernels/{kernel_id}/interrupt",
        "/api/v1/notebooks/kernels/{kernel_id}/restart",
        "/api/v1/schedules",
        "/api/v1/schedules/{schedule_id}/{action}",
        "/api/v1/runs",
        "/api/v1/runs/{run_id}",
        "/api/v1/runs/{run_id}/timeline",
        "/api/v1/runs/{run_id}/logs",
        "/api/v1/runs/{run_id}/cancel",
        "/api/v1/run-activity",
        "/api/v1/work",
        "/api/v1/run-activity/tables",
        "/api/v1/run-activity/upcoming",
        "/api/v1/run-activity/runs",
        "/api/v1/run-activity/logs",
        "/api/v1/run-activity/backfills/{backfill_id}",
        "/api/v1/run-activity/backfills/{backfill_id}/cancel",
        "/api/v1/run-activity/reasons/{reason_id}",
        "/api/v1/run-activity/reasons/{reason_id}/retry",
        "/api/v1/runs/{run_id}/story",
        "/api/v1/runs/{run_id}/lines",
        "/api/v1/runs/{run_id}/retry",
        "/api/v1/maintenance-windows",
        "/api/v1/data-products/declared",
        "/api/v1/projects/{project_id}/runs/{run_id}/attempts/{attempt}/report",
        "/api/v1/assets",
        "/api/v1/assets/{asset_id}",
        "/api/v1/assets/{asset_id}/runs",
        "/api/v1/assets/{asset_id}/row-count",
        "/api/v1/assets/{asset_id}/checks",
        "/api/v1/assets/{asset_id}/audits",
        "/api/v1/assets/{asset_id}/audits/{proposal_id}",
        "/api/v1/assets/{asset_id}/audits/{proposal_id}/test",
        "/api/v1/assets/{asset_id}/audits/{proposal_id}/save",
        "/api/v1/assets/{asset_id}/audits/{proposal_id}/pull-request",
        "/api/v1/assets/{asset_id}/preview",
        "/api/v1/assets/{asset_id}/usage",
        "/api/v1/assets/{asset_id}/query-usage",
        "/api/v1/trino/query-completed",
        "/api/v1/assets/{asset_id}/run",
        "/api/v1/assets/{asset_id}/backfill",
        "/api/v1/assets/{asset_id}/materialization-estimate",
        "/api/v1/assets/{asset_id}/partitions",
        "/api/v1/assets/{asset_id}/materializations",
        "/api/v1/assets/{asset_id}/neighbors",
        "/api/v1/assets/{asset_id}/schema-diff",
        "/api/v1/quality-checks",
        "/api/v1/search",
        "/api/v1/operations",
        "/api/v1/operations/{operation_id}/agent-context",
        "/api/v1/extensions",
        "/api/v1/extensions/{name}/assets/{asset_path}",
        "/api/v1/extensions/{name}/settings",
        "/api/v1/catalog/status",
        "/api/v1/catalog/assets",
        "/api/v1/catalog/assets/{asset_id}",
        "/api/v1/catalog/assets/{asset_id}/lineage",
        "/api/v1/catalog/terms/tree",
        "/api/v1/catalog/changes",
        "/api/v1/catalog/{subpath}",
        "/api/v1/tables",
        "/api/v1/tables/map",
        "/api/v1/tables/about",
        "/api/v1/table-lists",
        "/api/v1/table-lists/{list_id}",
        "/api/v1/file-tables",
        "/api/v1/file-tables/{table}",
        "/api/v1/file-tables/{table}/files",
        "/api/v1/file-tables/{table}/load",
        "/api/v1/file-tables/{table}/practice",
        "/api/v1/file-tables/{table}/set-aside",
        "/api/v1/uploads/samples/orders",
        "/api/v1/file-tables/{table}/checks",
        "/api/v1/file-tables/{table}/schedule",
        "/api/v1/file-tables/{table}/expectation",
        "/api/v1/alerts",
        "/api/v1/host-helper",
        "/api/v1/host-jobs",
        "/api/v1/host-services",
        "/api/v1/host-health",
        "/api/v1/host-jobs/{job_id}",
        "/api/v1/host-jobs/{job_id}/stop",
        "/api/v1/host-looks/{kind}",
        "/api/v1/host-terminals",
        "/api/v1/host-terminals/{terminal_id}",
        "/api/v1/host-terminals/{terminal_id}/input",
        "/api/v1/host-terminals/{terminal_id}/output",
        "/api/v1/tables/{table_name}/snapshots",
        "/api/v1/tables/{table_name}/schema-history",
        "/api/v1/tables/{table_name}/access",
        "/api/v1/tables/{table_name}/rollback",
        "/api/v1/dropped-tables",
        "/api/v1/dropped-tables/restore",
        "/api/v1/transform",
        "/api/v1/sources",
        "/api/v1/layers",
        "/api/v1/overview",
        "/api/v1/incidents",
        "/api/v1/incidents/stats",
        "/api/v1/incidents/{incident_id}",
        "/api/v1/incidents/{incident_id}/timeline",
        "/api/v1/incidents/{incident_id}/schema-decisions",
        "/api/v1/incidents/{incident_id}/subscriptions",
        "/api/v1/incidents/{incident_id}/follow-ups",
        "/api/v1/incidents/{incident_id}/follow-ups/{follow_up_id}",
        "/api/v1/assets/{asset_id}/incident-policy",
        "/api/v1/incident-policies",
        "/api/v1/activity",
        "/api/v1/admin/settings",
        "/api/v1/admin/roles",
        "/api/v1/admin/permissions",
        "/api/v1/admin/access",
        "/api/v1/admin/personal-data",
        "/api/v1/admin/personal-data/looks",
        "/api/v1/admin/packages/{package_name}/install-plan",
        "/api/v1/admin/packages/{package_name}/install",
        "/api/v1/admin/service-accounts",
        "/api/v1/admin/service-accounts/{subject}",
        "/api/v1/signatures",
        "/api/v1/admin/audit/records",
        "/api/v1/admin/audit/verify",
        "/api/v1/admin/audit/export",
        "/api/v1/branches",
        "/api/v1/branches/refs",
        "/api/v1/branches/{branch_name}",
        "/api/v1/branches/{branch_name}/checks",
        "/api/v1/branches/{branch_name}/commits",
        "/api/v1/branches/{branch_name}/compare",
        "/api/v1/branches/{branch_name}/diff",
        "/api/v1/branches/{branch_name}/merge",
        "/api/v1/branches/{branch_name}/rebase",
        "/api/v1/branches/{branch_name}/trial-merge",
        "/api/v1/wap/runs",
        "/api/v1/wap/runs/{logical_run_id}/approval",
        "/api/v1/staging/promotions",
        "/api/v1/staging/promotions/candidate",
        "/api/v1/staging/promotions/candidate/checks",
        "/api/v1/staging/resync",
        "/api/v1/authoring/schemas/validate",
        "/api/v1/authoring/source-kinds",
        "/api/v1/authoring/pipelines",
        "/api/v1/authoring/doctor",
        "/api/v1/authoring/project/lint",
        "/api/v1/authoring/templates",
        "/api/v1/backends",
        "/api/v1/backends/{name}",
        "/api/v1/config",
        "/api/v1/continuity/apply",
        "/api/v1/continuity/operations",
        "/api/v1/continuity/plan",
        "/api/v1/continuity/verifications/{operation_id}",
        "/api/v1/contracts",
        "/api/v1/contracts/{table_name}",
        "/api/v1/logs/assets/{asset_key}",
        "/api/v1/logs/connection",
        "/api/v1/logs/labels",
        "/api/v1/logs/query",
        "/api/v1/logs/runs/{run_id}",
        "/api/v1/logs/runs/{run_id}/stream",
        "/api/v1/maintenance/metrics",
        "/api/v1/maintenance/status",
        "/api/v1/observability/alerts",
        "/api/v1/observability/dashboards",
        "/api/v1/observability/health",
        "/api/v1/observability/links/logs",
        "/api/v1/observability/links/metrics",
        "/api/v1/observability/metrics",
        "/api/v1/observability/services",
        "/api/v1/observability/traces",
        "/api/v1/observability/traces/runs/{run_id}",
        "/api/v1/plugin-registry",
        "/api/v1/plugins",
        "/api/v1/plugins/{plugin_type}",
        "/api/v1/plugins/{plugin_type}/{name}",
        "/api/v1/service-definitions",
        "/api/v1/service-definitions/{name}",
        "/api/v1/authoring/pipelines/validate",
        "/api/v1/branches/{branch_name}/schema-diff",
        "/api/v1/data-products",
        "/api/v1/data-products/{product_id}",
        "/api/v1/data-products/{product_id}/archive",
        "/api/v1/data-products/{product_id}/reclaim",
        "/api/v1/data-products/{product_id}/restore",
        "/api/v1/data-products/{product_id}/export",
        "/api/v1/loads",
        "/api/v1/metric-models",
        "/api/v1/metric-models/{model_id}",
        "/api/v1/metric-models/{model_id}/archive",
        "/api/v1/metric-models/{model_id}/reclaim",
        "/api/v1/metric-models/{model_id}/restore",
        "/api/v1/metric-models/{model_id}/export",
        "/api/v1/metric-models/{model_id}/preview-sql",
        "/api/v1/notifications",
        "/api/v1/notifications/read-state",
        "/api/v1/transform/models/{model_id}/source",
        "/api/v1/changes",
        "/api/v1/changes/new-model",
        "/api/v1/changes/{change_id}",
        "/api/v1/changes/{change_id}/leave-out",
        "/api/v1/changes/{change_id}/left-out/{model}",
        "/api/v1/changes/{change_id}/ask",
        "/api/v1/changes/{change_id}/review",
        "/api/v1/changes/{change_id}/comments",
        "/api/v1/changes/{change_id}/throw-away",
        "/api/v1/changes/{change_id}/try",
        "/api/v1/changes/{change_id}/live",
        "/api/v1/changes/{change_id}/undo",
        "/api/v1/changes/{change_id}/tries/{name}",
        "/api/v1/changes/{change_id}/tries/{name}/rows",
        "/api/v1/uploads/csv",
        "/api/v1/uploads/csv/{upload_id}",
        "/api/v1/uploads/csv/{upload_id}/archive",
        "/api/v1/uploads/csv/{upload_id}/reclaim",
        "/api/v1/uploads/csv/{upload_id}/candidate",
        "/api/v1/uploads/csv/{upload_id}/candidate/review",
        "/api/v1/uploads/csv/{upload_id}/candidate/reconcile",
        "/api/v1/uploads/csv/{upload_id}/candidate/handoff",
        "/api/v1/uploads/csv/{upload_id}/candidate/load",
        "/api/v1/uploads/csv/{upload_id}/candidate/plan",
        "/api/v1/uploads/csv/{upload_id}/candidate/preview",
        "/api/v1/uploads/csv/{upload_id}/columns",
        "/api/v1/uploads/csv/{upload_id}/destination",
    }
    legacy = {(method, path) for method, path in documented if not path.startswith("/api/v1/")}

    # Every unversioned family and /api/observatory were removed in 0.20.0;
    # only the public liveness check lives outside /api/v1.
    assert legacy == {("GET", "/health")}


def test_observatory_client_response_schemas_are_documented() -> None:
    paths = app.openapi()["paths"]

    for path, fields in (
        ("/api/v1/incidents/stats", {"env", "counts"}),
        ("/api/v1/incidents/{incident_id}/timeline", {"items"}),
    ):
        schema = paths[path]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
        assert (
            set(
                app.openapi()["components"]["schemas"][schema["$ref"].rsplit("/", 1)[-1]][
                    "properties"
                ]
            )
            >= fields
        )

    csv_schema = paths["/api/v1/queries/{query_id}/csv"]["get"]["responses"]["200"]["content"][
        "text/csv"
    ]["schema"]
    audit_schema = paths["/api/v1/admin/audit/export"]["get"]["responses"]["200"]["content"][
        "application/x-ndjson"
    ]["schema"]
    assert csv_schema["type"] == "string"
    assert audit_schema["type"] == "string"


def test_a_follow_up_takes_the_date_a_page_sends() -> None:
    """A date arrives as text, and strict models turn text down unless told otherwise."""
    from phlo_api.incidents import FollowUpInput

    asked = FollowUpInput.model_validate(
        {"description": "Load customers first", "due_at": "2026-12-30T00:00:00.000Z"}
    )

    assert asked.due_at is not None
    assert asked.due_at.isoformat() == "2026-12-30T00:00:00+00:00"
