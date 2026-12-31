"""WAP observations scoped by Dagster location and launch identity, and approvals.

Reads list a target's WAP runs with their verified lifecycle. The one write
records a person's approval or rejection of a run held by the ``approve=``
policy, on the exact candidate the run is waiting on; the promotion sensor
publishes or withholds it.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from anyio.to_thread import run_sync
from fastapi import APIRouter, Header, HTTPException, Query, Request
from phlo.config.process import get_process_settings
from phlo.logging import get_logger
from phlo.orchestrators.backfills import BACKFILL_TAG
from phlo.wap_approval import ApprovalError, WapApprovals, awaiting_candidate, decide
from phlo.wap_evidence import WapEvidence
from pydantic import AwareDatetime, Field

from phlo_api.api import v1_jobs
from phlo_api.api.operation_controls import (
    MutationDeferred,
    before_change,
    enforce_rate_limit,
    replay_or_execute_async,
    require_scope,
)
from phlo_api.api.v1 import _target
from phlo_api.api.v1_branches import (
    _action_actor,
    _audit_callback,
    _require_action_key,
)
from phlo_api.errors import BackendUnavailableError, BadGatewayError
from phlo_api.table_branches import keeps_the_tables, project_branches, told
from phlo_api.v1_contract import Environment, RunStatus, WireModel

logger = get_logger(__name__)
router = APIRouter(tags=["v1 WAP"])
_RUN_LIMIT = 500
_MOST_ROWS = 10_000


class WapApproval(WireModel):
    state: Literal["awaiting", "approved", "rejected"]
    candidate: str | None
    required_by: list[str]
    stale: bool
    requested_at: AwareDatetime | None
    decided_by: str | None
    decided_at: AwareDatetime | None
    reason: str | None


class WapApprovalRequest(WireModel):
    decision: Literal["approved", "rejected"]
    candidate: str = Field(min_length=1, max_length=4096)
    reason: str | None = Field(default=None, max_length=2000)


class WapApprovalResult(WireModel):
    env: Environment
    logical_run_id: str
    decision: Literal["approved", "rejected"]
    candidate: str
    decided_by: str
    decided_at: AwareDatetime
    reason: str | None


class WapRun(WireModel):
    logical_run_id: str
    run_id: str
    job_id: str
    status: RunStatus
    created_at: AwareDatetime
    staging_ref: str
    tables: list[str]
    partition: str | None
    catalog_system: str | None
    strategy: Literal["branch", "snapshot", "unknown"]
    branch_state: Literal["present", "absent", "unknown", "not_applicable"]
    branch_hash: str | None
    report_state: Literal["verified", "missing", "invalid"]
    lifecycle_status: str | None
    reported_at: AwareDatetime | None
    failure_reason: str | None = None
    approval: WapApproval | None = None


class WapRunPage(WireModel):
    env: Environment
    items: list[WapRun]
    scanned_runs: int
    scan_limit: int
    scan_limited: bool
    catalog_available: bool


def _project_root() -> Path:
    return Path(get_process_settings().get("PHLO_PROJECT_PATH", "/app/project"))


def _evidence() -> WapEvidence:
    return WapEvidence(_project_root())


def _registered_run_id(row: dict[str, Any]) -> Any:
    """The run ID a WAP launch was registered with: the run's own, unless it started several."""
    return row.get("launchRunId") or row.get("runId")


def _publication_ref(row: dict[str, Any], *, promoted_only: bool = False) -> str | None:
    """Correlate WAP's staging run to its immutable configured publication target."""
    from phlo_api.api.v1 import _targets

    tags = _launch_tags(row)
    logical_id = tags.get("phlo/run_id", "")
    run_id = _registered_run_id(row)
    if not isinstance(run_id, str) or not run_id:
        return None
    verified = _evidence().verify(logical_id, run_id, tags)
    if verified is None or verified.binding.get("context") is None:
        return None
    context = verified.binding["context"]
    target = _targets().get(context["environment"])
    origin = row.get("repositoryOrigin")
    if (
        target is None
        or target.nessie_ref != context["target_ref"]
        or target.dagster_location != context["location"]
        or not isinstance(origin, dict)
        or origin.get("repositoryLocationName") != context["location"]
        or (promoted_only and verified.report["status"] != "promoted")
    ):
        return None
    return target.nessie_ref


def _launch_tags(row: Any) -> dict[str, str]:
    if not isinstance(row, dict) or not isinstance(row.get("tags"), list):
        raise BadGatewayError("Dagster returned invalid run tags.")
    tags: dict[str, str] = {}
    for tag in row["tags"]:
        if (
            not isinstance(tag, dict)
            or not isinstance(tag.get("key"), str)
            or not isinstance(tag.get("value"), str)
            or tag["key"] in tags
        ):
            raise BadGatewayError("Dagster returned invalid run tags.")
        tags[tag["key"]] = tag["value"]
    return tags


async def _references() -> tuple[dict[str, str], bool]:
    """The head of each branch, and whether a branch that is not there is really gone."""
    branches = project_branches()
    if branches is None:
        return {}, False
    try:
        found = await told(branches.points())
    except (BackendUnavailableError, BadGatewayError):
        return {}, False
    heads = {point.name: point.revision for point in found.items if point.kind == "BRANCH"}
    return heads, found.complete


async def _observation(
    row: Any, location: str, references: dict[str, str], catalog_available: bool, ref: str
) -> WapRun | None:
    tags = _launch_tags(row)
    staging_ref = tags.get("phlo/wap_branch")
    if staging_ref is None:
        return None
    origin = row.get("repositoryOrigin")
    if not isinstance(origin, dict) or not isinstance(origin.get("repositoryLocationName"), str):
        raise BadGatewayError("WAP run has no environment identity.")
    if origin["repositoryLocationName"] != location:
        return None
    logical_id = tags.get("phlo/run_id", "")
    evidence = _evidence()
    try:
        report_path = evidence.report_path(logical_id)
    except ValueError as exc:
        raise BadGatewayError("WAP run has inconsistent launch identity.") from exc
    if (
        staging_ref != f"pipeline-run-{logical_id}"
        or tags.get("phlo/ref") != staging_ref
        or not tags.get("phlo/project_id")
    ):
        raise BadGatewayError("WAP run has inconsistent launch identity.")
    run = v1_jobs._run(row, location, staging_ref)
    assert run is not None
    verified = await run_sync(evidence.verify, logical_id, _registered_run_id(row), tags)
    report = verified.report if verified else None
    report_state: Literal["verified", "missing", "invalid"] = (
        "verified" if verified else "invalid" if report_path.exists() else "missing"
    )
    if (
        (report is not None and report.get("context") is not None)
        or "phlo/wap_binding" in tags
        or "environment" in tags
    ) and _publication_ref(row) != ref:
        return None
    catalog_system = tags.get("phlo/catalog_system")
    strategy: Literal["branch", "snapshot", "unknown"] = report["strategy"] if report else "unknown"
    branch_state: Literal["present", "absent", "unknown", "not_applicable"] = "unknown"
    branch_hash = None
    if strategy == "snapshot":
        branch_state = "not_applicable"
    elif catalog_system is not None and keeps_the_tables(catalog_system):
        branch_hash = references.get(staging_ref)
        if branch_hash:
            strategy, branch_state = "branch", "present"
        elif catalog_available:
            branch_state = "absent"
    return WapRun(
        failure_reason=report.get("failure_reason") if report else None,
        approval=_approval(await run_sync(_decided, logical_id, report)),
        logical_run_id=logical_id,
        run_id=run.run_id,
        job_id=run.job_id,
        status=run.status,
        created_at=run.created_at,
        staging_ref=staging_ref,
        tables=_tables(report),
        partition=_partition(report),
        catalog_system=catalog_system,
        strategy=strategy,
        branch_state=branch_state,
        branch_hash=branch_hash,
        report_state=report_state,
        lifecycle_status=report["status"] if report else None,
        reported_at=verified.reported_at if verified else None,
    )


def _timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _tables(report: dict[str, Any] | None) -> list[str]:
    """The tables a run was started for, when its launch named them."""
    names = (report or {}).get("asset_selection")
    return [name for name in names if isinstance(name, str)] if isinstance(names, list) else []


def _partition(report: dict[str, Any] | None) -> str | None:
    partitioning = (report or {}).get("partitioning")
    key = partitioning.get("partition_key") if isinstance(partitioning, dict) else None
    return key if isinstance(key, str) else None


def _decided(logical_run_id: str, report: dict[str, Any] | None) -> dict[str, Any] | None:
    """Add a decision that the report does not have yet.

    A decision is a record of its own. The orchestrator copies it into the report
    when it next looks, and until then the report still says that the run waits.
    """
    candidate = awaiting_candidate(report)
    if report is None or candidate is None:
        return report
    try:
        decision = WapApprovals(_project_root()).read(logical_run_id, candidate)
    except ApprovalError:
        logger.warning("wap_approval_unreadable", logical_run_id=logical_run_id)
        return report
    if decision is None:
        return report
    return {
        **report,
        "approval": {**report["approval"], **decision.to_report(), "state": decision.decision},
    }


def _approval(report: dict[str, Any] | None) -> WapApproval | None:
    """Project a verified report's approval record for the wire."""
    approval = (report or {}).get("approval")
    if not isinstance(approval, dict) or approval.get("state") not in {
        "awaiting",
        "approved",
        "rejected",
    }:
        return None
    assert report is not None
    return WapApproval(
        state=approval["state"],
        candidate=approval.get("candidate"),
        required_by=[str(item) for item in approval.get("required_by") or []],
        stale=report.get("failure_reason") == "approval_stale",
        requested_at=_timestamp(approval.get("requested_at")),
        decided_by=approval.get("decided_by"),
        decided_at=_timestamp(approval.get("decided_at")),
        reason=approval.get("decision_reason"),
    )


def _asked_for(row: dict[str, Any]) -> str:
    """The launch or backfill that a run belongs to, or else the run itself."""
    tags = {tag["key"]: tag["value"] for tag in row.get("tags") or [] if isinstance(tag, dict)}
    return str(row.get("launchRunId") or tags.get(BACKFILL_TAG) or row.get("runId"))


async def _recent_rows() -> tuple[list[Any], bool]:
    """The rows of the newest runs, and whether there may be older ones.

    The runs of one launch or backfill count as one, so that a load of many days hides
    nothing else.
    """
    rows: list[Any] = []
    asked_for: set[str] = set()
    cursor: str | None = None
    while True:
        result, cursor = await v1_jobs._recent_runs_result(_RUN_LIMIT, cursor)
        page = v1_jobs._field(result, "runsOrError", "Runs").get("results")
        if not isinstance(page, list) or len(page) > _RUN_LIMIT:
            raise BadGatewayError("Dagster returned an invalid WAP run inventory.")
        rows += page
        asked_for |= {_asked_for(row) for row in page if isinstance(row, dict)}
        if cursor is None:
            return rows, len(rows) == _RUN_LIMIT
        if len(asked_for) >= _RUN_LIMIT or len(rows) >= _MOST_ROWS:
            return rows, True


async def _runs(request: Request, env: Environment) -> WapRunPage:
    target = _target(request, env)
    rows, scan_limited = await _recent_rows()
    references, catalog_available = await _references()
    items = []
    seen: set[str] = set()
    launches: set[str] = set()
    for row in rows:
        # One launch's runs are one staged run: its newest stands for it.
        launch = row.get("launchRunId") if isinstance(row, dict) else None
        if launch and launch in launches:
            continue
        item = await _observation(
            row, target.dagster_location, references, catalog_available, target.nessie_ref
        )
        if item is not None:
            if item.run_id in seen:
                raise BadGatewayError("Dagster returned duplicate WAP runs.")
            seen.add(item.run_id)
            if isinstance(launch, str):
                launches.add(launch)
            items.append(item)
    return WapRunPage(
        env=env,
        items=sorted(items, key=lambda item: (item.created_at, item.run_id), reverse=True),
        scanned_runs=len(rows),
        scan_limit=_RUN_LIMIT,
        scan_limited=scan_limited,
        catalog_available=catalog_available,
    )


@router.get("/wap/runs", response_model=WapRunPage)
async def v1_wap_runs(request: Request, env: Environment = Query()) -> WapRunPage:
    """List the runs that check rows on a private copy before they go live."""
    require_scope(request, "lakehouse:read")
    return await _runs(request, env)


@router.post("/wap/runs/{logical_run_id}/approval", response_model=WapApprovalResult)
async def v1_wap_approval(
    request: Request,
    logical_run_id: str,
    payload: WapApprovalRequest,
    env: Environment = Query(),
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> WapApprovalResult:
    """Approve or reject the private copy a held WAP run is waiting on.

    The run must be one of this environment's verified WAP runs, and
    ``candidate`` must be what the run waits on now, so a decision never lands
    on data that changed after review.
    """
    auth = require_scope(request, "lakehouse:operate")
    enforce_rate_limit(auth["subject"], "v1_wap_approval")
    key = _require_action_key(idempotency_key)
    actor = _action_actor(request, auth)
    if payload.decision == "rejected" and not (payload.reason or "").strip():
        raise HTTPException(status_code=422, detail="Give a reason when rejecting a run.")
    operation = "v1_wap_approval"
    action_target = f"{env}:{logical_run_id}@{payload.candidate}"

    async def execute() -> dict[str, Any]:
        with before_change():
            page = await _runs(request, env)
            # A re-execution shares the ID, but only the run that phlo launched verifies.
            if not any(
                item.logical_run_id == logical_run_id and item.report_state == "verified"
                for item in page.items
            ):
                raise MutationDeferred(
                    status_code=404,
                    detail="No verified WAP run with this ID in the selected environment.",
                )
            report = await run_sync(_evidence().read_report, logical_run_id)
            if awaiting_candidate(report) is None:
                raise MutationDeferred(
                    status_code=409, detail="This run is not waiting for approval."
                )
        try:
            result = await run_sync(
                lambda: decide(
                    _project_root(),
                    logical_run_id,
                    decision=payload.decision,
                    actor=actor.subject,
                    expected_candidate=payload.candidate,
                    reason=payload.reason,
                    channel="api",
                )
            )
        except ApprovalError as exc:
            # Refused before a decision is recorded, so the run can still be decided.
            raise MutationDeferred(status_code=409, detail=str(exc)) from exc
        return {
            "env": env,
            "logical_run_id": logical_run_id,
            "decision": result.decision,
            "candidate": result.candidate,
            "decided_by": result.actor,
            "decided_at": result.decided_at,
            "reason": result.reason,
            "status": "succeeded",
        }

    outcome = await replay_or_execute_async(
        idempotency_key=key,
        operation=operation,
        target=f"{actor.subject}:{action_target}",
        exclusion_target=f"{env}:wap:{logical_run_id}",
        execute=execute,
        audit=_audit_callback(
            actor,
            operation=operation,
            target=action_target,
            env=env,
            source=logical_run_id,
            target_ref=None,
            payload={"decision": payload.decision, "candidate": payload.candidate},
        ),
    )
    fields = {key: value for key, value in outcome.items() if key != "status"}
    return WapApprovalResult.model_validate(
        {**fields, "decided_at": _timestamp(fields.get("decided_at"))}
    )
