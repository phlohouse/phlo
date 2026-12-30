"""Environment-scoped branches of the tables for ``/api/v1``, whichever package keeps them."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from typing import Annotated, Any, Literal
from uuid import uuid4

from anyio import to_thread
from fastapi import APIRouter, Header, HTTPException, Query, Request
from phlo.audit.events import AuditEventType, CanonicalAuditEvent
from phlo.capabilities.authentication import AuthPrincipal
from phlo.capabilities.orchestrator_reads import FEATURE_LAUNCH
from phlo.capabilities.table_branches import (
    BranchActionName,
    BranchCommit,
    BranchPoint,
    BranchResult,
    ColumnChoice,
    PreparedColumns,
)
from phlo.compliance.signatures.types import SignatureMeaning, SignatureRequest
from pydantic import Field

from phlo_api import merge_decisions
from phlo_api.access_sql import project_backend
from phlo_api.api.authentication import get_request_principal
from phlo_api.api.authorization import roles_in_use
from phlo_api.api.operation_controls import (
    MutationDeferred,
    MutationRejected,
    audit_operation,
    before_change,
    enforce_rate_limit,
    load_operational_settings,
    replay_or_execute_async,
    require_scope,
    shared_operation_controls,
)
from phlo_api.api.v1 import _target, _targets
from phlo_api.database import actor_of, keep_result, replayed, transaction
from phlo_api.errors import (
    BackendUnavailableError,
    BadGatewayError,
    ConflictError,
    NotFoundError,
    UnprocessableInputError,
)
from phlo_api.merge_decisions import MergeDecision, MergeDecisionInput, MergeDecisionPage
from phlo_api.orchestrator_reads import active_read_model, require_feature
from phlo_api.orchestrator_reads import call as orchestrator_call
from phlo_api.settings import get_deployment_settings, get_process_settings
from phlo_api.table_branches import branch_point, project_branches, require_branches, told
from phlo_api.v1_contract import Environment, EnvironmentTarget, WireModel

router = APIRouter(tags=["v1 branches"])

_REFERENCE_LIMIT = 500
_HISTORY_LIMIT = 2_000
_CHECK_POLL_SECONDS = 1
_CHECK_TIMEOUT_SECONDS = 300
_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_MERGE_LOCK = asyncio.Lock()
BranchCheckName = Literal["tests", "contracts", "audits"]


class BranchReference(WireModel):
    env: Environment
    name: str
    type: Literal["BRANCH", "TAG"]
    hash: str
    protected: bool

    def point(self) -> BranchPoint:
        return BranchPoint(self.name, self.hash, self.type)


class BranchReferencePage(WireModel):
    env: Environment
    items: list[BranchReference]


class BranchCommitView(WireModel):
    hash: str
    parent_hashes: list[str]
    message: str | None
    author: str | None
    committer: str | None
    committed_at: str | None


class BranchCommitPage(WireModel):
    env: Environment
    branch: str
    items: list[BranchCommitView]
    next_cursor: str | None


class BranchChange(WireModel):
    key: str
    status: Literal["added", "modified", "deleted"]
    from_content_id: str | None
    to_content_id: str | None


class BranchDiff(WireModel):
    env: Environment
    source: str
    target: str
    source_hash: str
    target_hash: str
    items: list[BranchChange]
    truncated: bool


class BranchSchemaField(WireModel):
    field_id: int
    name: str
    type: str
    required: bool
    doc: str | None


class BranchSchemaColumn(WireModel):
    name: str
    source: BranchSchemaField | None
    target: BranchSchemaField | None


class BranchSchemaComparison(WireModel):
    env: Environment
    source: str
    target: str
    source_hash: str
    target_hash: str
    table_key: str
    columns: list[BranchSchemaColumn]
    # Whether the rows are the same. Only then can a merge take the columns that somebody chose.
    same_rows: bool


class BranchComparison(WireModel):
    env: Environment
    source: str
    target: str
    source_hash: str
    target_hash: str
    merge_base: str | None
    ahead: int | None
    behind: int | None
    merged: bool
    status: Literal["compared", "unavailable"]


class BranchCreate(WireModel):
    name: str = Field(min_length=1, max_length=128)
    from_ref: str | None = Field(default=None, min_length=1, max_length=128)


class BranchDelete(WireModel):
    expected_hash: str = Field(min_length=1, max_length=256)


class BranchRebase(WireModel):
    target: str = Field(min_length=1, max_length=128)
    expected_source_hash: str = Field(min_length=1, max_length=256)
    expected_target_hash: str = Field(min_length=1, max_length=256)


class BranchTrialMerge(WireModel):
    target: str = Field(min_length=1, max_length=128)
    expected_source_hash: str = Field(min_length=1, max_length=256)
    expected_target_hash: str = Field(min_length=1, max_length=256)
    message: str = Field(min_length=1, max_length=1000)


class BranchMerge(WireModel):
    target: str = Field(min_length=1, max_length=128)
    expected_source_hash: str = Field(min_length=1, max_length=256)
    expected_target_hash: str = Field(min_length=1, max_length=256)
    signature_id: str = Field(min_length=1, max_length=100)
    reviewer_subject: str | None = Field(default=None, min_length=1, max_length=256)
    review_signature_id: str | None = Field(default=None, min_length=1, max_length=100)
    message: str = Field(min_length=1, max_length=1000)


class BranchCheck(WireModel):
    name: BranchCheckName
    status: Literal["passed", "failed", "unavailable"]
    run_id: str | None
    message: str | None


class BranchChecksRequest(WireModel):
    expected_hash: str = Field(min_length=1, max_length=256)


class BranchCheckPage(WireModel):
    env: Environment
    branch: str
    branch_hash: str
    items: list[BranchCheck]
    passed: bool
    status: Literal["succeeded", "rejected"]


class BranchActionResult(WireModel):
    env: Environment
    operation: str
    branch: str
    target: str | None
    status: Literal["succeeded", "conflict", "rejected"]
    source_hash: str | None
    target_hash: str | None
    resulting_hash: str | None
    details: dict[str, Any]


def _scope_ref(name: str, env: Environment, target: EnvironmentTarget) -> bool:
    return name == target.nessie_ref or name.startswith(f"{env}-")


def _validate_name(name: str, env: Environment) -> str:
    if not _NAME_PATTERN.fullmatch(name) or not name.startswith(f"{env}-"):
        raise HTTPException(
            status_code=422,
            detail=f"Branch and tag names must use the {env}- namespace.",
        )
    return name


def require_branch_action(action: BranchActionName | None = None) -> None:
    """Refuse a change that this project, or whoever keeps its branches, cannot make."""
    require_branches(action)
    settings = get_deployment_settings()
    if (
        shared_operation_controls() is None
        and (not settings.actions_single_replica or not settings.actions_single_process)
    ) or not settings.actions_ref_tag_contract:
        raise BackendUnavailableError("Environment-pinned branch actions are not enabled.")


def _reference_view(
    point: BranchPoint, env: Environment, target: EnvironmentTarget
) -> BranchReference:
    return BranchReference(
        env=env,
        name=point.name,
        type=point.kind,
        hash=point.revision,
        protected=point.name == target.nessie_ref,
    )


async def _scoped_reference(
    name: str, env: Environment, target: EnvironmentTarget, *, branch_only: bool = False
) -> BranchReference:
    if not _scope_ref(name, env, target):
        raise NotFoundError("Reference was not found in the selected environment.")
    point = await branch_point(name)
    if point is None:
        raise NotFoundError("Reference was not found in the selected environment.")
    result = _reference_view(point, env, target)
    if branch_only and result.type != "BRANCH":
        raise HTTPException(status_code=422, detail="The selected ref is not a branch.")
    return result


async def _history(at: BranchReference) -> Sequence[BranchCommit]:
    return await told(require_branches().history(at.point(), limit=_HISTORY_LIMIT))


def _commit_page(
    items: Sequence[BranchCommit],
    *,
    after: str | None,
    limit: int,
    env: Environment,
    branch: BranchReference,
) -> tuple[Sequence[BranchCommit], str | None]:
    start = 0
    if after is not None:
        try:
            payload = json.loads(base64.urlsafe_b64decode(after + "=" * (-len(after) % 4)))
            if (
                not isinstance(payload, dict)
                or payload.get("env") != env
                or payload.get("branch") != branch.name
                or payload.get("head") != branch.hash
                or not isinstance(payload.get("after"), str)
            ):
                raise ValueError
            cursor_hash = payload["after"]
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            raise HTTPException(
                status_code=400, detail="Commit cursor is stale or invalid."
            ) from exc
        positions = [index for index, item in enumerate(items) if item.revision == cursor_hash]
        if len(positions) != 1:
            raise HTTPException(status_code=400, detail="Commit cursor is stale or invalid.")
        start = positions[0] + 1
    page = items[start : start + limit]
    next_cursor = None
    if len(items) > start + limit and page:
        cursor = {
            "env": env,
            "branch": branch.name,
            "head": branch.hash,
            "after": page[-1].revision,
        }
        next_cursor = (
            base64.urlsafe_b64encode(json.dumps(cursor, separators=(",", ":")).encode())
            .decode()
            .rstrip("=")
        )
    return page, next_cursor


async def _diff(source: BranchReference, target: BranchReference, env: Environment) -> BranchDiff:
    """Compare a branch with the point where it split off, or was last merged.

    The target moves on by itself. Compared with its newest state, its own newer
    tables would look like changes of the branch.
    """
    split = (await _comparison(source, target, env)).merge_base
    since = BranchPoint(source.name, split) if split else target.point()
    changes = await told(require_branches().changes(source.point(), since, limit=_REFERENCE_LIMIT))
    return BranchDiff(
        env=env,
        source=source.name,
        target=target.name,
        source_hash=source.hash,
        target_hash=target.hash,
        items=[
            BranchChange(
                key=item.name,
                status=item.status,
                from_content_id=item.source_id,
                to_content_id=item.target_id,
            )
            for item in changes.items
        ],
        truncated=not changes.complete,
    )


async def _requires_independent_review(
    request: Request, source: BranchReference, target: BranchReference
) -> bool:
    diff = await _diff(source, target, source.env)
    if diff.truncated:
        raise BackendUnavailableError("Independent review requires a complete branch diff.")
    keys = {item.key for item in diff.items}
    if any(key.split(".")[0] == "gold" for key in keys):
        return True
    if not keys:
        return False
    # Read only explicit declarations in the selected code location. Model
    # names such as dim_*, fct_* and staging names are not layer evidence.
    from phlo_api.api import v1_assets

    nodes = await v1_assets._asset_nodes(request, source.env)
    layers: dict[str, str | None] = {}
    for node in nodes:
        entries = node.get("metadataEntries") or []
        asset_key = v1_assets._key_path(node.get("assetKey"))
        matched = keys.intersection({".".join(asset_key), v1_assets._declared_relation(entries)})
        if not matched:
            continue
        declarations = [
            entry
            for entry in entries
            if isinstance(entry, dict) and entry.get("label") == "phlo/layer"
        ]
        if len(declarations) > 1:
            raise BackendUnavailableError("Asset has ambiguous phlo/layer declarations.")
        declared = declarations[0].get("text") if declarations else node.get("groupName")
        layer = (
            declared
            if isinstance(declared, str) and declared in {"bronze", "silver", "gold"}
            else None
        )
        for key in matched:
            if key in layers and layers[key] != layer:
                raise BackendUnavailableError(
                    "Changed content has conflicting selected layer declarations."
                )
            layers[key] = layer
    # Unknown content is not gold evidence, but cannot prove eligibility for
    # bypassing the independent review either.
    return any(layers.get(key, key.split(".")[0]) not in {"bronze", "silver"} for key in keys)


def _may_review(subject: str, email: str | None) -> bool:
    """Whether the project's own files make this person an operator or an admin."""
    backend = project_backend()
    rbac = backend.rbac if backend is not None else None
    roles = rbac.assigned_roles(subject, "user", email) if rbac is not None else None
    return not {"admin", "operator"}.isdisjoint(roles or ())


def _consume_independent_review(payload: BranchMerge, expected: SignatureRequest) -> None:
    from dataclasses import replace

    from phlo_api.api import v1_admin_identity

    if (
        not payload.reviewer_subject
        or payload.reviewer_subject == expected.signer_subject
        or not payload.review_signature_id
        or payload.review_signature_id == payload.signature_id
    ):
        raise MutationDeferred(
            409, "Gold or unclassified changes require a different reviewer's signature."
        )
    authority = v1_admin_identity._authority()
    reviewed = replace(
        expected, signer_subject=payload.reviewer_subject, meaning=SignatureMeaning.REVIEWED
    )
    review_id = payload.review_signature_id
    if not v1_admin_identity._identity_call(
        lambda: authority.consume_signature(
            payload.signature_id, expected, review=(review_id, reviewed), may_review=_may_review
        )
    ):
        # Neither signature is consumed unless both are valid.
        raise MutationRejected(
            409,
            "Approval or independent review is missing, stale, reused or invalid. "
            "access/roles.yaml has to name the reviewer as an operator or an admin.",
        )


@dataclass(frozen=True)
class _Split:
    """How many commits each side has since they last had the same content."""

    ahead: int
    behind: int
    merged: bool


def _split(source: Sequence[BranchCommit], target: Sequence[BranchCommit]) -> _Split | None:
    """Find where a branch split off, or where the target last merged it.

    A merge is one commit on the target. It names the branch commit that it took
    as a further parent, and the branch keeps its own history.
    """
    own = {commit.revision: index for index, commit in enumerate(target)}
    merges: dict[str, int] = {}
    for index, commit in enumerate(target):
        for parent in commit.parents[1:]:
            merges.setdefault(parent, index)
    for ahead, commit in enumerate(source):
        if commit.revision in own:
            return _Split(ahead, own[commit.revision], merged=False)
        if commit.revision in merges:
            return _Split(ahead, merges[commit.revision], merged=True)
    return None


async def _comparison(
    source: BranchReference, target: BranchReference, env: Environment
) -> BranchComparison:
    left, right = await asyncio.gather(_history(source), _history(target))
    split = _split(left, right)
    if split is None:
        return BranchComparison(
            env=env,
            source=source.name,
            target=target.name,
            source_hash=source.hash,
            target_hash=target.hash,
            merge_base=None,
            ahead=None,
            behind=None,
            merged=False,
            status="unavailable",
        )
    return BranchComparison(
        env=env,
        source=source.name,
        target=target.name,
        source_hash=source.hash,
        target_hash=target.hash,
        merge_base=left[split.ahead].revision,
        ahead=split.ahead,
        behind=split.behind,
        merged=split.merged,
        status="compared",
    )


def _check_job_names(env: Environment) -> dict[str, str]:
    raw = get_process_settings().phlo_v1_branch_check_jobs
    try:
        if raw is None or len(raw) > 16_384:
            raise ValueError
        configured = json.loads(raw)
        jobs = configured[env]
        if (
            not isinstance(configured, dict)
            or set(configured) != set(_targets())
            or not isinstance(jobs, dict)
            or set(jobs) != {"tests", "contracts", "audits"}
            or any(
                not isinstance(name, str) or not _NAME_PATTERN.fullmatch(name)
                for name in jobs.values()
            )
        ):
            raise ValueError
        return jobs
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise BackendUnavailableError("Branch pre-merge check jobs are not configured.") from exc


def _check_verdict(
    *, check_name: BranchCheckName, run_id: str, status: str, evidence_matches: bool
) -> BranchCheck:
    if not evidence_matches:
        return BranchCheck(
            name=check_name,
            status="failed",
            run_id=run_id,
            message="Check run evidence did not match the selected branch head.",
        )
    return BranchCheck(
        name=check_name,
        status="passed" if status == "SUCCESS" else "failed",
        run_id=run_id,
        message=None if status == "SUCCESS" else f"Check run ended with {status}.",
    )


async def _run_read_model_check(
    model: Any,
    *,
    target: EnvironmentTarget,
    check_name: BranchCheckName,
    job_name: str,
    tags: dict[str, str],
    timeout_seconds: int,
) -> BranchCheck:
    """Launch a branch check job through the orchestrator read model and wait for it."""
    require_feature(model, FEATURE_LAUNCH, "launching branch checks")
    run = await orchestrator_call(model.launch(job_name, tags=tags))
    run_id = run.run_id
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        current = await orchestrator_call(model.get_run(run_id))
        if current is None:
            raise BackendUnavailableError("Branch check run is unavailable.")
        if current.status in {"SUCCESS", "FAILURE", "CANCELED"}:
            return _check_verdict(
                check_name=check_name,
                run_id=run_id,
                status=current.status,
                evidence_matches=current.run_id == run_id
                and current.location == target.dagster_location
                and all(current.tags.get(key) == value for key, value in tags.items()),
            )
        await asyncio.sleep(_CHECK_POLL_SECONDS)
    return BranchCheck(
        name=check_name,
        status="unavailable",
        run_id=run_id,
        message="Check run did not reach a terminal state before the deadline.",
    )


async def _run_check_job(
    *,
    env: Environment,
    target: EnvironmentTarget,
    branch: BranchReference,
    check_name: BranchCheckName,
    job_name: str,
    additional_tags: dict[str, str] | None = None,
    timeout_seconds: int = _CHECK_TIMEOUT_SECONDS,
) -> BranchCheck:
    from phlo_api.api import v1_jobs

    repositories = v1_jobs._repositories(await v1_jobs._jobs_inventory(), target.dagster_location)
    jobs = v1_jobs._jobs(repositories, env, {})
    matches = [job for job in jobs if job.id == job_name]
    if len(matches) != 1:
        return BranchCheck(
            name=check_name,
            status="failed",
            run_id=None,
            message="Configured check job was not found.",
        )
    tags = {
        "environment": env,
        "phlo/ref": branch.name,
        "phlo/branch_hash": branch.hash,
        "phlo/branch_check": check_name,
        "phlo/operation": "v1_branch_check",
        **(additional_tags or {}),
    }
    model = active_read_model()
    if model is not None:
        return await _run_read_model_check(
            model,
            target=target,
            check_name=check_name,
            job_name=job_name,
            tags=tags,
            timeout_seconds=timeout_seconds,
        )
    repository = v1_jobs._repository(repositories, matches[0].repository_name)
    result = await v1_jobs._graphql(
        v1_jobs.LAUNCH_JOB_MUTATION,
        {
            "executionParams": {
                "selector": {
                    "pipelineName": job_name,
                    "repositoryLocationName": target.dagster_location,
                    "repositoryName": repository["name"],
                },
                "runConfigData": {},
                "mode": "default",
                "executionMetadata": {
                    "tags": [
                        {"key": "environment", "value": env},
                        {"key": "phlo/ref", "value": branch.name},
                        {"key": "phlo/branch_hash", "value": branch.hash},
                        {"key": "phlo/branch_check", "value": check_name},
                        {"key": "phlo/operation", "value": "v1_branch_check"},
                        *[
                            {"key": key, "value": value}
                            for key, value in (additional_tags or {}).items()
                        ],
                    ]
                },
            }
        },
    )
    launched = v1_jobs._mutation_field(
        result,
        "launchPipelineExecution",
        "LaunchRunSuccess",
        target_type="Branch check job",
    )
    run = launched.get("run")
    if not isinstance(run, dict) or not isinstance(run.get("runId"), str):
        raise BadGatewayError("Dagster returned an invalid branch check run.")
    run_id = run["runId"]
    query = """query BranchCheckRun($runId: ID!) {
      runOrError(runId: $runId) {
        __typename
        ... on Run { runId status tags { key value } repositoryOrigin { repositoryLocationName } }
        ... on RunNotFoundError { message }
      }
    }"""
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        checked = await v1_jobs._graphql(query, {"runId": run_id})
        data = checked.get("data")
        run_result = data.get("runOrError") if isinstance(data, dict) else None
        if not isinstance(run_result, dict):
            raise BadGatewayError("Dagster returned an invalid branch check status.")
        if run_result.get("__typename") == "RunNotFoundError":
            raise BackendUnavailableError("Dagster branch check run is unavailable.")
        status = run_result.get("status")
        if not isinstance(status, str):
            raise BadGatewayError("Dagster returned an invalid branch check status.")
        if status in {"SUCCESS", "FAILURE", "CANCELED"}:
            tags = run_result.get("tags")
            tag_map = (
                {
                    tag.get("key"): tag.get("value")
                    for tag in tags
                    if isinstance(tag, dict)
                    and isinstance(tag.get("key"), str)
                    and isinstance(tag.get("value"), str)
                }
                if isinstance(tags, list)
                else {}
            )
            repository_origin = run_result.get("repositoryOrigin")
            if (
                run_result.get("runId") != run_id
                or not isinstance(repository_origin, dict)
                or repository_origin.get("repositoryLocationName") != target.dagster_location
                or tag_map.get("environment") != env
                or tag_map.get("phlo/ref") != branch.name
                or tag_map.get("phlo/branch_hash") != branch.hash
                or tag_map.get("phlo/branch_check") != check_name
                or any(tag_map.get(key) != value for key, value in (additional_tags or {}).items())
            ):
                return BranchCheck(
                    name=check_name,
                    status="failed",
                    run_id=run_id,
                    message="Dagster check evidence did not match the selected branch head.",
                )
            return BranchCheck(
                name=check_name,
                status="passed" if status == "SUCCESS" else "failed",
                run_id=run_id,
                message=None if status == "SUCCESS" else f"Check run ended with {status}.",
            )
        await asyncio.sleep(_CHECK_POLL_SECONDS)
    return BranchCheck(
        name=check_name,
        status="unavailable",
        run_id=run_id,
        message="Check run did not reach a terminal state before the deadline.",
    )


async def run_check(
    *,
    env: Environment,
    target: EnvironmentTarget,
    branch: BranchReference,
    check_name: BranchCheckName,
    job_name: str,
    additional_tags: dict[str, str] | None = None,
    timeout_seconds: int = _CHECK_TIMEOUT_SECONDS,
) -> BranchCheck:
    """Run one check job, where losing sight of it is a result too.

    The run may have started by then, so the failure is written down instead of raised.
    """
    try:
        return await _run_check_job(
            env=env,
            target=target,
            branch=branch,
            check_name=check_name,
            job_name=job_name,
            additional_tags=additional_tags,
            timeout_seconds=timeout_seconds,
        )
    except BackendUnavailableError as exc:
        return BranchCheck(name=check_name, status="unavailable", run_id=None, message=str(exc))
    except HTTPException as exc:
        return BranchCheck(
            name=check_name,
            status="failed",
            run_id=None,
            message=f"Check request failed ({exc.status_code}).",
        )


async def _premerge_checks(
    *, env: Environment, target: EnvironmentTarget, branch: BranchReference
) -> list[BranchCheck]:
    try:
        job_names = _check_job_names(env)
    except BackendUnavailableError as exc:
        return [
            BranchCheck(name=name, status="unavailable", run_id=None, message=str(exc))
            for name in ("tests", "contracts", "audits")
        ]
    return [
        await run_check(
            env=env,
            target=target,
            branch=branch,
            check_name=check_name,
            job_name=job_names[check_name],
        )
        for check_name in ("tests", "contracts", "audits")
    ]


def _event(
    actor: AuthPrincipal,
    *,
    action: str,
    env: Environment,
    source: str,
    target: str | None,
    outcome: str,
    source_hash: str | None = None,
    target_hash: str | None = None,
    attributes: dict[str, Any] | None = None,
) -> None:
    from phlo_api.api.v1_admin_identity import _audit

    _audit(
        CanonicalAuditEvent(
            event_type=AuditEventType.MUTATION,
            surface="phlo-api",
            actor_subject=actor.subject,
            actor_type=actor.principal_type,
            actor_roles=roles_in_use(actor),
            authentication_source=actor.issuer or "phlo-authentication",
            action=action,
            resource_type="branch",
            resource_id=f"{env}:{source}->{target or ''}",
            decision="allow" if outcome == "success" else "skip",
            reason_code=f"branch_{outcome}",
            outcome=outcome,
            attributes={
                "env": env,
                "source_hash": source_hash,
                "target_hash": target_hash,
                **(attributes or {}),
            },
        )
    )


def _audit_callback(
    actor: AuthPrincipal,
    *,
    operation: str,
    target: str,
    env: Environment,
    source: str,
    target_ref: str | None,
    payload: dict[str, Any],
) -> Callable[[dict[str, Any]], None]:
    def audit(result: dict[str, Any]) -> None:
        audit_operation(
            operation=operation,
            target=target,
            dry_run=False,
            auth={"subject": actor.subject, "scopes": ["lakehouse:operate"]},
            payload={"env": env, "source": source, "target_ref": target_ref, **payload},
            result=result,
            seal=False,
        )
        _event(
            actor,
            action=operation,
            env=env,
            source=source,
            target=target_ref,
            outcome="success" if result.get("status") == "succeeded" else "failure",
            source_hash=result.get("source_hash"),
            target_hash=result.get("target_hash"),
            attributes=result,
        )

    return audit


def _action_actor(request: Request, auth: dict[str, Any]) -> AuthPrincipal:
    principal = get_request_principal(request)
    if principal is not None:
        return principal
    return AuthPrincipal(
        subject=auth["subject"], principal_type="user", groups=tuple(auth["scopes"])
    )


def _require_action_key(key: str | None) -> str:
    if key is None or not key.strip() or len(key) > 200:
        raise HTTPException(status_code=422, detail="A valid Idempotency-Key is required.")
    return key


def _check_result(checks: list[BranchCheck]) -> dict[str, Any]:
    passed = len(checks) == 3 and all(item.status == "passed" for item in checks)
    return {
        "items": [item.model_dump(mode="json") for item in checks],
        "passed": passed,
        "status": "succeeded" if passed else "rejected",
    }


def _merge_properties(payload: BranchMerge) -> dict[str, str]:
    """Provenance kept on a signed merge commit: signature and reviewer."""
    properties = {"phlo.signature_id": payload.signature_id}
    if payload.reviewer_subject:
        properties["phlo.reviewed_by"] = payload.reviewer_subject
    return properties


def _decision_signature_version(
    source: BranchReference,
    target: BranchReference,
    decisions: list[Any],
) -> str:
    base = f"{source.hash}:{target.hash}"
    if not decisions:
        return base
    bound = [
        {
            "id": decision.id,
            "table_key": decision.table_key,
            "columns": decision.columns,
        }
        for decision in sorted(decisions, key=lambda item: item.table_key)
    ]
    digest = hashlib.sha256(
        json.dumps(bound, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return f"{base}:schema:{digest}"


def _column_choices(
    decisions: Sequence[Any],
    tables: Sequence[str],
    *,
    env: Environment,
    source: BranchReference,
    target: BranchReference,
) -> list[ColumnChoice]:
    """What people decided about each table that both sides changed, for exactly these heads."""
    if {decision.table_key for decision in decisions} - set(tables):
        raise UnprocessableInputError("Schema decisions contain an unrequested table key.")
    here = (env, source.name, target.name, source.hash, target.hash)
    choices = []
    for table in tables:
        made = [decision for decision in decisions if decision.table_key == table]
        if len(made) != 1:
            raise UnprocessableInputError(f"Exactly one schema decision is required for {table}.")
        [decision] = made
        if here != (
            decision.env,
            decision.source_ref,
            decision.target_ref,
            decision.source_hash,
            decision.target_hash,
        ):
            raise ConflictError(f"Schema decision is stale or unbound for {table}.")
        choices.append(ColumnChoice(table, decision.columns))
    return choices


async def _trial_merge(
    *,
    env: Environment,
    source: BranchReference,
    target: BranchReference,
    message: str,
) -> tuple[BranchResult, PreparedColumns | None, list[Any]]:
    """Try the merge, with the columns that people chose for these versions of the branches."""
    branches = require_branches()
    left, right = source.point(), target.point()
    trial = await told(branches.merge(left, right, message=message, only_try=True))
    if not trial.conflicts or "compare_columns" not in branches.actions:
        return trial, None, []
    decisions = await asyncio.to_thread(
        merge_decisions.load, env, source.name, target.name, source.hash, target.hash
    )
    if not decisions:
        return trial, None, []
    choices = _column_choices(decisions, trial.conflicts, env=env, source=source, target=target)
    columns = await told(branches.prepare_columns(left, right, choices))
    try:
        trial = await told(
            branches.merge(left, right, message=message, only_try=True, columns=columns)
        )
        return trial, columns, decisions
    except BaseException:
        await told(columns.close())
        raise


@router.get("/branches/{branch_name}/merge-decisions", response_model=MergeDecisionPage)
async def v1_branch_merge_decisions(
    request: Request,
    branch_name: str,
    target: Annotated[str, Query(min_length=1, max_length=256)],
    env: Environment = Query(),
) -> MergeDecisionPage:
    """List whose columns a merge of the two branches takes, as they are now."""
    configured = _target(request, env, allowed_query=frozenset({"env", "target"}))
    require_scope(request, "lakehouse:read")
    source = await _scoped_reference(branch_name, env, configured, branch_only=True)
    into = await _scoped_reference(target, env, configured, branch_only=True)
    items = await asyncio.to_thread(
        merge_decisions.load, env, source.name, into.name, source.hash, into.hash
    )
    return MergeDecisionPage(env=env, items=items)


@router.post("/branches/{branch_name}/merge-decisions", response_model=MergeDecision)
async def v1_branch_merge_decide(
    request: Request,
    branch_name: str,
    body: MergeDecisionInput,
    key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=200)],
    env: Environment = Query(),
) -> MergeDecision:
    """Decide which branch's columns a merge takes for a table that both changed."""
    configured = _target(request, env)
    auth = require_scope(request, "lakehouse:operate")
    source = await _scoped_reference(branch_name, env, configured, branch_only=True)
    into = await _scoped_reference(body.target, env, configured, branch_only=True)
    if (source.hash, into.hash) != (body.source_hash, body.target_hash):
        raise ConflictError("Branch head changed; reload and retry.")
    actor, action_target = auth["subject"], f"branch:{source.name}:merge-decision"

    def write() -> MergeDecision:
        with transaction() as connection, connection.cursor() as cur:
            asked = body.model_dump(mode="json")
            done = replayed(cur, env, request, action_target, key, asked)
            if done is not None:
                return MergeDecision.model_validate(done)
            decision = merge_decisions.decide(cur, env, source.name, body, actor)
            keep_result(
                cur, env, actor_of(request), action_target, key, decision.model_dump(mode="json")
            )
            return decision

    return await asyncio.to_thread(write)


@router.get("/branches/refs", response_model=BranchReferencePage)
async def v1_branch_refs(request: Request, env: Environment = Query()) -> BranchReferencePage:
    """List every branch and tag that the catalogue knows."""
    target = _target(request, env)
    require_scope(request, "lakehouse:read")
    branches = project_branches()
    if branches is None:
        return BranchReferencePage(env=env, items=[])
    items = [
        _reference_view(point, env, target)
        for point in (await told(branches.points())).items
        if _scope_ref(point.name, env, target)
    ]
    if len(items) > _REFERENCE_LIMIT:
        raise BackendUnavailableError("Environment ref inventory exceeds the supported page limit.")
    return BranchReferencePage(
        env=env, items=sorted(items, key=lambda item: (item.type, item.name))
    )


@router.get("/branches/{branch_name}/commits", response_model=BranchCommitPage)
async def v1_branch_commits(
    request: Request,
    branch_name: str,
    env: Environment = Query(),
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    after: Annotated[str | None, Query(min_length=1, max_length=1024)] = None,
) -> BranchCommitPage:
    """List the commits of a branch, newest first."""
    target = _target(request, env, allowed_query=frozenset({"env", "limit", "after"}))
    require_scope(request, "lakehouse:read")
    branch = await _scoped_reference(branch_name, env, target, branch_only=True)
    page, next_cursor = _commit_page(
        await _history(branch), after=after, limit=limit, env=env, branch=branch
    )
    items = [
        BranchCommitView(
            hash=commit.revision,
            parent_hashes=list(commit.parents),
            message=commit.message,
            author=commit.author,
            committer=commit.committer,
            committed_at=commit.committed_at,
        )
        for commit in page
    ]
    return BranchCommitPage(env=env, branch=branch.name, items=items, next_cursor=next_cursor)


@router.get("/branches/{branch_name}/diff", response_model=BranchDiff)
async def v1_branch_diff(
    request: Request,
    branch_name: str,
    target_ref: Annotated[str, Query(alias="target", min_length=1, max_length=128)],
    env: Environment = Query(),
) -> BranchDiff:
    """List the tables that a branch changed since it split off from another."""
    target = _target(request, env, allowed_query=frozenset({"env", "target"}))
    require_scope(request, "lakehouse:read")
    source = await _scoped_reference(branch_name, env, target, branch_only=True)
    target_branch = await _scoped_reference(target_ref, env, target, branch_only=True)
    return await _diff(source, target_branch, env)


@router.get("/branches/{branch_name}/schema-diff", response_model=BranchSchemaComparison)
async def v1_branch_schema_diff(
    request: Request,
    branch_name: str,
    target_ref: Annotated[str, Query(alias="target", min_length=1, max_length=128)],
    table_key: Annotated[str, Query(min_length=1, max_length=512)],
    source_hash: Annotated[str, Query(min_length=1, max_length=256)],
    target_hash: Annotated[str, Query(min_length=1, max_length=256)],
    env: Environment = Query(),
) -> BranchSchemaComparison:
    """List the columns that differ between two branches."""
    configured = _target(
        request,
        env,
        allowed_query=frozenset(
            {
                "env",
                "target",
                "table_key",
                "source_hash",
                "target_hash",
            }
        ),
    )
    require_scope(request, "lakehouse:read")
    source = await _scoped_reference(branch_name, env, configured, branch_only=True)
    target = await _scoped_reference(target_ref, env, configured, branch_only=True)
    if source.hash != source_hash or target.hash != target_hash:
        raise ConflictError("Branch heads changed. Refresh the comparison before choosing columns.")
    found = await told(
        require_branches("compare_columns").compare_columns(
            source.point(), target.point(), table_key
        )
    )
    return BranchSchemaComparison(
        env=env,
        source=source.name,
        target=target.name,
        source_hash=source.hash,
        target_hash=target.hash,
        table_key=table_key,
        columns=[BranchSchemaColumn.model_validate(asdict(column)) for column in found.columns],
        same_rows=found.same_rows,
    )


@router.get("/branches/{branch_name}/compare", response_model=BranchComparison)
async def v1_branch_compare(
    request: Request,
    branch_name: str,
    target_ref: Annotated[str, Query(alias="target", min_length=1, max_length=128)],
    env: Environment = Query(),
) -> BranchComparison:
    """Say how far a branch is ahead of another, and behind it."""
    target = _target(request, env, allowed_query=frozenset({"env", "target"}))
    require_scope(request, "lakehouse:read")
    source = await _scoped_reference(branch_name, env, target, branch_only=True)
    target_branch = await _scoped_reference(target_ref, env, target, branch_only=True)
    return await _comparison(source, target_branch, env)


@router.get("/branches/{branch_name}", response_model=BranchReference)
async def v1_branch_detail(
    request: Request, branch_name: str, env: Environment = Query()
) -> BranchReference:
    """Describe one branch."""
    target = _target(request, env)
    require_scope(request, "lakehouse:read")
    return await _scoped_reference(branch_name, env, target, branch_only=True)


@router.get("/branches", response_model=BranchReferencePage)
async def v1_branches(request: Request, env: Environment = Query()) -> BranchReferencePage:
    """List the branches of the tables."""
    page = await v1_branch_refs(request, env)
    return page.model_copy(update={"items": [item for item in page.items if item.type == "BRANCH"]})


@router.post("/branches", response_model=BranchActionResult)
async def v1_branch_create(
    request: Request,
    payload: BranchCreate,
    env: Environment = Query(),
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> BranchActionResult:
    """Make a branch of the tables."""
    auth = require_scope(request, "lakehouse:operate")
    require_branch_action("create")
    enforce_rate_limit(auth["subject"], "v1_branch_create")
    key = _require_action_key(idempotency_key)
    target_config = _target(request, env)
    name = _validate_name(payload.name, env)
    from_ref = payload.from_ref or target_config.nessie_ref
    if not _scope_ref(from_ref, env, target_config):
        raise NotFoundError("Source reference was not found in the selected environment.")
    operation = "v1_branch_create"
    action_target = f"{auth['subject']}:{env}:{name}<-{from_ref}"

    async def execute() -> dict[str, Any]:
        with before_change():
            if await branch_point(name) is not None:
                raise MutationDeferred(status_code=409, detail="Branch already exists.")
            source = await _scoped_reference(from_ref, env, target_config)
        created = await told(require_branches().create(name, source.point()))
        return {
            "env": env,
            "operation": operation,
            "branch": created.name,
            "target": source.name,
            "status": "succeeded",
            "source_hash": source.hash,
            "target_hash": None,
            "resulting_hash": created.revision,
            "details": {"created_from": source.name},
        }

    outcome = await replay_or_execute_async(
        idempotency_key=key,
        operation=operation,
        target=action_target,
        exclusion_target=f"{env}:{name}",
        execute=execute,
        audit=_audit_callback(
            _action_actor(request, auth),
            operation=operation,
            target=action_target,
            env=env,
            source=name,
            target_ref=from_ref,
            payload={"from_ref": from_ref},
        ),
    )
    return BranchActionResult.model_validate(outcome)


@router.delete("/branches/{branch_name}", response_model=BranchActionResult)
async def v1_branch_delete(
    request: Request,
    branch_name: str,
    payload: BranchDelete,
    env: Environment = Query(),
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> BranchActionResult:
    """Delete a branch."""
    auth = require_scope(request, "lakehouse:operate")
    require_branch_action("delete")
    enforce_rate_limit(auth["subject"], "v1_branch_delete")
    key = _require_action_key(idempotency_key)
    target_config = _target(request, env)
    name = _validate_name(branch_name, env)
    if name == target_config.nessie_ref:
        raise HTTPException(
            status_code=422, detail="The configured environment ref cannot be deleted."
        )
    operation = "v1_branch_delete"
    action_target = f"{auth['subject']}:{env}:{name}@{payload.expected_hash}"

    async def execute() -> dict[str, Any]:
        with before_change():
            branch = await _scoped_reference(name, env, target_config, branch_only=True)
            if branch.hash != payload.expected_hash:
                raise MutationDeferred(
                    status_code=409, detail="Branch head changed; reload and retry."
                )
        await told(require_branches().delete(branch.point()))
        return {
            "env": env,
            "operation": operation,
            "branch": branch.name,
            "target": None,
            "status": "succeeded",
            "source_hash": branch.hash,
            "target_hash": None,
            "resulting_hash": None,
            "details": {"deleted": True},
        }

    outcome = await replay_or_execute_async(
        idempotency_key=key,
        operation=operation,
        target=action_target,
        exclusion_target=f"{env}:{name}",
        execute=execute,
        audit=_audit_callback(
            _action_actor(request, auth),
            operation=operation,
            target=action_target,
            env=env,
            source=name,
            target_ref=None,
            payload={"expected_hash": payload.expected_hash},
        ),
    )
    return BranchActionResult.model_validate(outcome)


@router.post("/branches/{branch_name}/rebase", response_model=BranchActionResult)
async def v1_branch_rebase(
    request: Request,
    branch_name: str,
    payload: BranchRebase,
    env: Environment = Query(),
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> BranchActionResult:
    """Bring a branch up to date with another."""
    auth = require_scope(request, "lakehouse:operate")
    require_branch_action("update")
    enforce_rate_limit(auth["subject"], "v1_branch_rebase")
    key = _require_action_key(idempotency_key)
    target_config = _target(request, env)
    source_name = _validate_name(branch_name, env)
    target_name = payload.target
    if not _scope_ref(target_name, env, target_config):
        raise NotFoundError("Target reference was not found in the selected environment.")
    operation = "v1_branch_rebase"
    action_target = (
        f"{auth['subject']}:{env}:{source_name}@{payload.expected_source_hash}"
        f"<-{target_name}@{payload.expected_target_hash}"
    )

    async def execute() -> dict[str, Any]:
        with before_change():
            source = await _scoped_reference(source_name, env, target_config, branch_only=True)
            target = await _scoped_reference(target_name, env, target_config)
            if (
                source.hash != payload.expected_source_hash
                or target.hash != payload.expected_target_hash
            ):
                raise MutationDeferred(
                    status_code=409, detail="Branch head changed; reload and retry."
                )
            source_history, target_history = await asyncio.gather(
                _history(source), _history(target)
            )
            split = _split(source_history, target_history)
            if split is None:
                raise MutationDeferred(
                    status_code=409, detail="Branches have no known common ancestor."
                )
        said = {
            "env": env,
            "operation": operation,
            "branch": source.name,
            "target": target.name,
            "status": "succeeded",
            "source_hash": source.hash,
            "target_hash": target.hash,
        }
        branches = require_branches()
        if not split.ahead and "move" in branches.actions:
            await told(branches.move(source.point(), target.hash))
            return {
                **said,
                "resulting_hash": target.hash,
                "details": {"mode": "fast_forward", "merge_base": source.hash},
            }
        replayed = [commit.revision for commit in reversed(source_history[: split.ahead])]
        result = await told(
            branches.update(
                source.point(),
                target.point(),
                revisions=replayed,
                scratch=f"{env}-rebase-{uuid4().hex}",
            )
        )
        if not (result.succeeded and result.applied):
            return {
                **said,
                "status": "conflict",
                "resulting_hash": None,
                "details": {
                    "mode": "transplant",
                    "conflicts": list(result.conflicts),
                    "result": dict(result.report),
                },
            }
        return {
            **said,
            "resulting_hash": result.revision,
            "details": {
                "mode": "transplant",
                "merge_base": source_history[split.ahead].revision,
                "transplanted_commits": replayed,
                "result": dict(result.report),
            },
        }

    outcome = await replay_or_execute_async(
        idempotency_key=key,
        operation=operation,
        target=action_target,
        exclusion_target=f"{env}:{source_name}",
        execute=execute,
        audit=_audit_callback(
            _action_actor(request, auth),
            operation=operation,
            target=action_target,
            env=env,
            source=source_name,
            target_ref=target_name,
            payload=payload.model_dump(mode="json"),
        ),
    )
    return BranchActionResult.model_validate(outcome)


@router.post("/branches/{branch_name}/checks", response_model=BranchCheckPage)
async def v1_branch_checks(
    request: Request,
    branch_name: str,
    payload: BranchChecksRequest,
    env: Environment = Query(),
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> BranchCheckPage:
    """Run the quality checks on a branch."""
    auth = require_scope(request, "lakehouse:operate")
    require_branch_action()
    enforce_rate_limit(auth["subject"], "v1_branch_checks")
    key = _require_action_key(idempotency_key)
    target = _target(request, env)
    operation = "v1_branch_checks"
    action_target = f"{auth['subject']}:{env}:{branch_name}@{payload.expected_hash}"

    async def execute() -> dict[str, Any]:
        with before_change():
            branch = await _scoped_reference(branch_name, env, target, branch_only=True)
            if branch.hash != payload.expected_hash:
                raise MutationDeferred(
                    status_code=409, detail="Branch head changed; reload and retry."
                )
        checks = await _premerge_checks(env=env, target=target, branch=branch)
        result = _check_result(checks)
        return {
            "env": env,
            "branch": branch.name,
            "branch_hash": branch.hash,
            **result,
        }

    outcome = await replay_or_execute_async(
        idempotency_key=key,
        operation=operation,
        target=action_target,
        exclusion_target=f"{env}:{branch_name}",
        execute=execute,
        audit=_audit_callback(
            _action_actor(request, auth),
            operation=operation,
            target=action_target,
            env=env,
            source=branch_name,
            target_ref=None,
            payload=payload.model_dump(mode="json"),
        ),
    )
    return BranchCheckPage.model_validate(outcome)


@router.post("/branches/{branch_name}/trial-merge", response_model=BranchActionResult)
async def v1_branch_trial_merge(
    request: Request,
    branch_name: str,
    payload: BranchTrialMerge,
    env: Environment = Query(),
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> BranchActionResult:
    """Check whether a merge would work, without merging."""
    auth = require_scope(request, "lakehouse:operate")
    require_branch_action("merge")
    enforce_rate_limit(auth["subject"], "v1_branch_trial_merge")
    key = _require_action_key(idempotency_key)
    target_config = _target(request, env)
    operation = "v1_branch_trial_merge"
    action_target = (
        f"{auth['subject']}:{env}:{branch_name}@{payload.expected_source_hash}"
        f"->{payload.target}@{payload.expected_target_hash}"
    )

    async def execute() -> dict[str, Any]:
        with before_change():
            source = await _scoped_reference(branch_name, env, target_config, branch_only=True)
            target = await _scoped_reference(payload.target, env, target_config, branch_only=True)
            if (
                source.hash != payload.expected_source_hash
                or target.hash != payload.expected_target_hash
            ):
                raise MutationDeferred(
                    status_code=409, detail="Branch head changed; reload and retry."
                )
        checks = await _premerge_checks(env=env, target=target_config, branch=source)
        if len(checks) != 3 or any(item.status != "passed" for item in checks):
            return {
                "env": env,
                "operation": operation,
                "branch": source.name,
                "target": target.name,
                "status": "rejected",
                "source_hash": source.hash,
                "target_hash": target.hash,
                "resulting_hash": None,
                "details": {"checks": [item.model_dump(mode="json") for item in checks]},
            }
        with before_change():
            trial, columns, decisions = await _trial_merge(
                env=env,
                source=source,
                target=target,
                message=payload.message,
            )
            try:
                success = trial.succeeded and not trial.conflicts
                return {
                    "env": env,
                    "operation": operation,
                    "branch": source.name,
                    "target": target.name,
                    "status": "succeeded" if success else "conflict",
                    "source_hash": source.hash,
                    "target_hash": target.hash,
                    "resulting_hash": None,
                    "details": {
                        "checks": [item.model_dump(mode="json") for item in checks],
                        "trial_merge": dict(trial.report),
                        "conflicts": list(trial.conflicts),
                        "schema_decision_ids": [item.id for item in decisions],
                        "signature_target_version": _decision_signature_version(
                            source, target, decisions
                        ),
                    },
                }
            finally:
                if columns is not None:
                    await told(columns.close())

    outcome = await replay_or_execute_async(
        idempotency_key=key,
        operation=operation,
        target=action_target,
        exclusion_target=f"{env}:{payload.target}",
        execute=execute,
        audit=_audit_callback(
            _action_actor(request, auth),
            operation=operation,
            target=action_target,
            env=env,
            source=branch_name,
            target_ref=payload.target,
            payload=payload.model_dump(mode="json"),
        ),
    )
    if outcome.get("status") == "rejected":
        outcome["status"] = "conflict"
    return BranchActionResult.model_validate(outcome)


@router.post("/branches/{branch_name}/merge", response_model=BranchActionResult)
async def v1_branch_merge(
    request: Request,
    branch_name: str,
    payload: BranchMerge,
    env: Environment = Query(),
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> BranchActionResult:
    """Merge a branch into another."""
    auth = require_scope(request, "lakehouse:operate")
    require_branch_action("merge")
    enforce_rate_limit(auth["subject"], "v1_branch_merge")
    key = _require_action_key(idempotency_key)
    target_config = _target(request, env)
    operation = "v1_branch_merge"
    request_hash = hashlib.sha256(
        json.dumps(payload.model_dump(mode="json"), sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    action_target = (
        f"{auth['subject']}:{env}:{branch_name}@{payload.expected_source_hash}"
        f"->{payload.target}@{payload.expected_target_hash}:{request_hash}"
    )
    actor = _action_actor(request, auth)

    async def execute() -> dict[str, Any]:
        with before_change():
            settings = await to_thread.run_sync(load_operational_settings)
            source = await _scoped_reference(branch_name, env, target_config, branch_only=True)
            target = await _scoped_reference(payload.target, env, target_config, branch_only=True)
            if (
                settings.require_merge_reason
                and target.name == target_config.nessie_ref
                and not payload.message.strip()
            ):
                raise MutationDeferred(
                    422,
                    "A non-blank reason is required for merges into the environment base reference.",
                )
            if (
                source.hash != payload.expected_source_hash
                or target.hash != payload.expected_target_hash
            ):
                raise MutationDeferred(
                    status_code=409, detail="Branch head changed; reload and retry."
                )
        checks = await _premerge_checks(env=env, target=target_config, branch=source)
        if len(checks) != 3 or any(item.status != "passed" for item in checks):
            return {
                "env": env,
                "operation": operation,
                "branch": source.name,
                "target": target.name,
                "status": "conflict",
                "source_hash": source.hash,
                "target_hash": target.hash,
                "resulting_hash": None,
                "details": {"checks": [item.model_dump(mode="json") for item in checks]},
            }
        with before_change():
            trial, columns, decisions = await _trial_merge(
                env=env,
                source=source,
                target=target,
                message=payload.message,
            )
        try:
            if not trial.succeeded or trial.conflicts:
                return {
                    "env": env,
                    "operation": operation,
                    "branch": source.name,
                    "target": target.name,
                    "status": "conflict",
                    "source_hash": source.hash,
                    "target_hash": target.hash,
                    "resulting_hash": None,
                    "details": {
                        "checks": [item.model_dump(mode="json") for item in checks],
                        "trial_merge": dict(trial.report),
                        "conflicts": list(trial.conflicts),
                    },
                }
            with before_change():
                current_source, current_target = await asyncio.gather(
                    _scoped_reference(source.name, env, target_config, branch_only=True),
                    _scoped_reference(target.name, env, target_config, branch_only=True),
                )
                if current_source.hash != source.hash or current_target.hash != target.hash:
                    raise MutationDeferred(
                        status_code=409, detail="Branch head changed during pre-merge checks."
                    )
            expected = SignatureRequest(
                signer_subject=actor.subject,
                meaning=SignatureMeaning.APPROVED,
                action="branch.merge",
                record_type="branch",
                record_id=f"{env}:{source.name}->{target.name}",
                record_version=_decision_signature_version(source, target, decisions),
                justification=payload.message,
            )
            from phlo_api.api import v1_admin_identity

            with before_change():
                independent_review = (
                    settings.second_gold_reviewer
                    and await _requires_independent_review(request, source, target)
                )
            async with _MERGE_LOCK:
                current_settings = await to_thread.run_sync(load_operational_settings)
                if current_settings.settings_revision != settings.settings_revision:
                    raise MutationDeferred(409, "Governance settings changed; reload and retry.")
                if independent_review:
                    await to_thread.run_sync(_consume_independent_review, payload, expected)
                else:
                    v1_admin_identity._consume_signature(
                        v1_admin_identity._authority(),
                        payload.signature_id,
                        expected,
                        mutation_not_started=True,
                    )
                merged = await told(
                    require_branches().merge(
                        source.point(),
                        target.point(),
                        message=payload.message,
                        only_try=False,
                        authors=(actor.subject,),
                        properties=_merge_properties(payload),
                        columns=columns,
                    )
                )
            if not (merged.succeeded and merged.applied):
                raise BackendUnavailableError("The signed merge was not confirmed.")
            resulting = await _scoped_reference(target.name, env, target_config, branch_only=True)
            if merged.revision is not None and merged.revision != resulting.hash:
                raise BackendUnavailableError(
                    "The branch is not at the revision that the merge made."
                )
            v1_admin_identity._action_audit(
                actor=actor,
                action="branch.merge",
                target_type="branch",
                target_id=f"{env}:{source.name}->{target.name}",
                signature_id=payload.signature_id,
            )
            return {
                "env": env,
                "operation": operation,
                "branch": source.name,
                "target": target.name,
                "status": "succeeded",
                "source_hash": source.hash,
                "target_hash": target.hash,
                "resulting_hash": resulting.hash,
                "details": {
                    "settings_revision": settings.settings_revision,
                    "review_signature_id": payload.review_signature_id,
                    "signature_id": payload.signature_id,
                    "checks": [item.model_dump(mode="json") for item in checks],
                    "trial_merge": dict(trial.report),
                    "merge_result": dict(merged.report),
                    "schema_decision_ids": [item.id for item in decisions],
                    "signature_target_version": _decision_signature_version(
                        source, target, decisions
                    ),
                },
            }
        finally:
            if columns is not None:
                await told(columns.close())

    outcome = await replay_or_execute_async(
        idempotency_key=key,
        operation=operation,
        target=action_target,
        exclusion_target=f"{env}:{payload.target}",
        execute=execute,
        audit=_audit_callback(
            actor,
            operation=operation,
            target=action_target,
            env=env,
            source=branch_name,
            target_ref=payload.target,
            payload={
                "source_hash": payload.expected_source_hash,
                "target_hash": payload.expected_target_hash,
                "signature_id": payload.signature_id,
                "message": payload.message,
            },
        ),
    )
    return BranchActionResult.model_validate(outcome)
