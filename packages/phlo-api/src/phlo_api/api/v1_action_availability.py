"""Read-only operation preflights for Observatory controls.

Availability combines manifest authorization and local prerequisites, not remote
health or permission to execute. Mutations still enforce resource, ownership,
version, signature and provider checks at the time of the action.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import replace
from functools import partial
from importlib import import_module
from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Query, Request
from phlo.capabilities.interfaces import AuthenticatedSession
from phlo.capabilities.table_branches import BranchActionName
from phlo.compliance.signatures.step_up import project_challenge, what_signing_needs

from phlo_api.api.authentication import authenticate_request
from phlo_api.api.operation_controls import require_scope
from phlo_api.api.v1 import _target
from phlo_api.api.v1_branches import _check_job_names, require_branch_action
from phlo_api.api.v1_jobs import _require_single_replica_actions
from phlo_api.api.v1_query import _workspace
from phlo_api.api.v1_upload_ingestion import _require_load_runtime
from phlo_api.errors import BackendUnavailableError, UnprocessableInputError
from phlo_api.observatory_api.observatory_pipeline_wizard import file_upload_source_kind
from phlo_api.security_manifest import HTTP_ROUTE_MANIFEST, may_http_operation
from phlo_api.table_branches import require_branches
from phlo_api.v1_contract import Environment, EnvironmentTarget, WireModel

router = APIRouter(tags=["v1 readiness"])
_QUERY = {
    "v1_query_submit",
    "v1_query_explain",
    "v1_query_rows",
    "v1_query_cancel",
    "v1_saved_query_create",
    "v1_saved_query_update",
    "v1_saved_query_delete",
    "v1_metric_model_preview",
    "v1_semantic_query",
}
_ASSISTANT = {
    "v1_assistant_ask",
    "v1_assistant_test",
    "v1_assistant_offer_do",
}
_WORDS = {
    "v1_descriptions_save",
    "v1_turned_off_save",
    "v1_semantic_descriptions_save",
    "v1_job_describe",
    "v1_semantic_metrics_add",
    "v1_home_graphs_save",
}
_CSV = {
    "v1_csv_upload",
    "v1_csv_upload_review",
    "v1_csv_destination",
    "v1_csv_candidate_plan",
    "v1_csv_candidate_load",
    "v1_csv_candidate_preview",
}
_JOBS = {"v1_job_launch", "v1_run_cancel", "v1_run_retry"}
# What each needs from whoever keeps the branches. The checks only read a branch.
_BRANCHES: dict[str, BranchActionName | None] = {
    "v1_branch_create": "create",
    "v1_branch_delete": "delete",
    "v1_branch_rebase": "update",
    "v1_branch_checks": None,
    "v1_branch_trial_merge": "merge",
    "v1_branch_merge": "merge",
    "v1_branch_merge_decide": "merge",
}
_SCHEDULES = {"v1_problem_pause", "v1_problem_start"}
# Whether someone may do these is the same for every problem, and the table to report is on
# the page that they are on.
_PROBLEMS = _SCHEDULES | {
    "v1_problem_take",
    "v1_problem_note",
    "v1_problem_finding",
    "v1_problem_check",
    "v1_problem_solve",
    "v1_problem_reopen",
    "v1_problem_report",
    "v1_problem_issue_create",
    "v1_issue_create",
}
_WAP = {"v1_wap_approval"}
_STAGING = {"v1_staging_checks", "v1_staging_resync", "v1_staging_promote"}
_REPORTS = {"v1_report_save", "v1_report_delete", "v1_report_build"}
_WORKBOOKS = {
    "v1_workbook_look",
    "v1_workbook_layout_create",
    "v1_workbook_layout_save",
    "v1_workbook_layout_undo",
    "v1_workbook_add",
    "v1_workbook_load",
    "v1_workbook_set_aside",
    "v1_workbooks_leave_out",
}
_CHANGES = {
    "v1_change_create",
    "v1_change_new_model",
    "v1_change_edit",
    "v1_change_leave_out",
    "v1_change_take_back",
    "v1_change_left_out_delete",
    "v1_change_ask",
    "v1_change_comment",
    "v1_change_throw_away",
    "v1_change_try",
    "v1_change_try_delete",
    "v1_change_review",
    "v1_change_live",
    "v1_change_undo",
}
_OPERATIONS = (
    _QUERY
    | _CSV
    | _JOBS
    | _BRANCHES.keys()
    | _WAP
    | _STAGING
    | _CHANGES
    | _REPORTS
    | _WORKBOOKS
    | _ASSISTANT
    | _WORDS
    | _PROBLEMS
    | {
        "v1_signature_create",
        "v1_metric_model_create",
        "v1_metric_model_update",
        "v1_metric_model_export",
        "v1_metric_model_archive",
        "v1_metric_model_restore",
        "v1_metric_model_reclaim",
        "v1_data_product_create",
        "v1_data_product_update",
        "v1_data_product_export",
        "v1_data_product_publish",
        "v1_data_product_archive",
        "v1_data_product_restore",
        "v1_data_product_reclaim",
        "v1_csv_upload_list",
        "v1_csv_upload_archive",
        "v1_csv_upload_reclaim",
        "v1_csv_candidate_review",
        "v1_csv_candidate_reconcile",
        "v1_csv_candidate_handoff",
    }
)


class ActionAvailability(WireModel):
    """Report a coarse preflight without granting execution rights."""

    allowed: bool
    reason: str | None


class ActionAvailabilityPage(WireModel):
    """Expose the selected actor's local operation preflights."""

    env: Environment
    actions: dict[str, ActionAvailability]


def _lifecycle_prerequisites(request: Request, operation: str) -> None:
    """Archiving retained records does not need an executable engine or live query binding."""
    if operation in {
        "v1_csv_upload_archive",
        "v1_csv_upload_reclaim",
        "v1_csv_candidate_reconcile",
    }:
        require_scope(request, "project:write")
    if operation == "v1_csv_candidate_reconcile":
        require_scope(request, "lakehouse:operate")
        import_module("phlo_api.candidate_runtime").preflight_candidate()


def _remembered[T](compute: Callable[[], T]) -> Callable[[], T]:
    """Run ``compute`` at most once and replay its result or its error.

    One availability page checks many operations against the same installed
    packages; answering each of them afresh rediscovered every capability
    provider several times per request.
    """
    outcome: list[tuple[bool, Any]] = []

    def recall() -> T:
        if not outcome:
            try:
                outcome.append((True, compute()))
            except Exception as exc:
                outcome.append((False, exc))
        succeeded, value = outcome[0]
        if not succeeded:
            raise value
        return value

    return recall


def _csv_prerequisites(
    request: Request,
    operation: str,
    upload_kind: Callable[[], dict[str, Any]] | None = None,
) -> None:
    (upload_kind or file_upload_source_kind)()
    if operation != "v1_csv_candidate_preview":
        require_scope(request, "project:write")
    if operation in {"v1_csv_destination", "v1_csv_candidate_plan", "v1_csv_candidate_load"}:
        _require_single_replica_actions()
        require_scope(request, "lakehouse:operate")
        import_module("phlo_api.candidate_runtime").preflight_candidate()
    if operation == "v1_csv_candidate_load":
        _require_load_runtime()


def _require_signing(request: Request) -> None:
    session = authenticate_request(request).session
    if not isinstance(session, AuthenticatedSession):
        raise UnprocessableInputError("To sign, you need to sign in first.")
    if not project_challenge().challenge(session).success:
        raise UnprocessableInputError(what_signing_needs())


def _local_prerequisites(
    request: Request,
    env: Environment,
    target: EnvironmentTarget,
    operation: str,
    upload_kind: Callable[[], dict[str, Any]] | None = None,
    workspace: Callable[[], object] | None = None,
) -> None:
    _lifecycle_prerequisites(request, operation)
    if operation in _QUERY:
        (workspace or partial(_workspace, request, env))()
    if operation == "v1_signature_create":
        _require_signing(request)
    if operation == "v1_staging_promote":
        require_scope(request, "project:write")
    if operation in _JOBS | _SCHEDULES | _BRANCHES.keys() | _WAP | (
        _STAGING - {"v1_staging_promote"}
    ):
        require_scope(request, "lakehouse:operate")
    if operation in _STAGING:
        require_branches("move" if operation == "v1_staging_resync" else None)
    if operation in _JOBS:
        _require_single_replica_actions()
    if operation in _BRANCHES:
        require_branch_action(_BRANCHES[operation])
        if operation in {"v1_branch_checks", "v1_branch_trial_merge", "v1_branch_merge"}:
            _check_job_names(env)
    if operation in _CSV:
        _csv_prerequisites(request, operation, upload_kind)


@router.get("/action-availability", response_model=ActionAvailabilityPage)
async def v1_action_availability(
    request: Request,
    env: Environment = Query(),
    job_id: str | None = Query(default=None, min_length=1, max_length=500),
    run_id: str | None = Query(default=None, min_length=1, max_length=500),
    branch_name: str | None = Query(default=None, min_length=1, max_length=128),
) -> ActionAvailabilityPage:
    """Say which actions you can take now, and why the others are not possible."""
    target = _target(
        request, env, allowed_query=frozenset({"env", "job_id", "run_id", "branch_name"})
    )
    # Existing query guards accept only env. Contextual resource IDs are passed
    # to manifest resolution as path identities, just as on the real routes.
    scoped = Request({**request.scope, "query_string": urlencode({"env": env}).encode()})
    context = {
        key: value
        for key, value in {"job_id": job_id, "run_id": run_id, "branch_name": branch_name}.items()
        if value
    }
    actions: dict[str, ActionAvailability] = {}
    permitted = []
    for operation in sorted(_OPERATIONS):
        spec = HTTP_ROUTE_MANIFEST[operation]
        if operation in _PROBLEMS:
            spec = replace(spec, resource_keys=("env",), resource_sources=(("env", "query"),))
        if any(key != "env" and key not in context for key in spec.resource_keys):
            actions[operation] = ActionAvailability(
                allowed=False, reason="Select a job or run first."
            )
            continue
        try:
            if not await may_http_operation(scoped, spec, context):
                actions[operation] = ActionAvailability(
                    allowed=False, reason="You are not authorized for this action."
                )
                continue
        except _REFUSALS as exc:
            actions[operation] = _refused(exc)
        else:
            permitted.append(operation)
    # In one go: going to a thread and back for each of them takes longer than the checks.
    actions |= await asyncio.to_thread(_local_availability, scoped, env, target, permitted)
    return ActionAvailabilityPage(env=env, actions=dict(sorted(actions.items())))


_REFUSALS = (
    HTTPException,
    BackendUnavailableError,
    UnprocessableInputError,
    ImportError,
    AttributeError,
    OSError,
    RuntimeError,
    ValueError,
)


def _refused(exc: Exception) -> ActionAvailability:
    if isinstance(exc, HTTPException):
        reason = (
            "You are not authorized for this action."
            if exc.status_code == 403
            else "Authorization is unavailable."
        )
    elif isinstance(exc, BackendUnavailableError | UnprocessableInputError):
        reason = exc.message
    else:
        reason = "Required local provider or configuration is unavailable."
    return ActionAvailability(allowed=False, reason=reason)


def _local_availability(
    request: Request, env: Environment, target: EnvironmentTarget, operations: list[str]
) -> dict[str, ActionAvailability]:
    """Check what each of the operations needs here; what several need is checked once."""
    upload_kind = _remembered(file_upload_source_kind)
    workspace = _remembered(partial(_workspace, request, env))
    actions = {}
    for operation in operations:
        try:
            _local_prerequisites(request, env, target, operation, upload_kind, workspace)
        except _REFUSALS as exc:
            actions[operation] = _refused(exc)
        else:
            actions[operation] = ActionAvailability(allowed=True, reason=None)
    return actions
