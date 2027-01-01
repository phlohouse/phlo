"""Environment-scoped read-only v1 identity, service and event resources."""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Iterable
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from time import monotonic
from typing import Annotated, Any
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from anyio.to_thread import run_sync
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from phlo.capabilities import (
    AuthPrincipal,
    EventSourceInvalid,
    EventSourceUnavailable,
    Principal,
    ResourceRef,
)
from phlo.config.project import (
    get_default_environment,
    get_environment_targets,
    get_project_name_from_config,
    load_project_model,
    project_timezone,
    runs_without_containers,
)
from phlo.hostjobs import names, usage
from phlo.hostjobs.processes import service_processes
from phlo.identity.bridge import ROLE_IN_USE, RoleNotHeldError
from phlo.infrastructure.service_states import State
from phlo.infrastructure.utils import stack_name
from phlo.plugins.compose import beside_processes
from phlo.plugins.compose.native import read_native_state, stopped_processes
from phlo.plugins.discovery import ServiceDiscovery
from phlo.runs import journal, recorder
from phlo.security import enforce, is_regulated, would_allow
from phlo.security.enforcement import EnforcementContext
from phlo.security.mode import audit_enabled

from phlo_api.api.authentication import get_request_principal
from phlo_api.api.authorization import (
    create_decision_context,
    get_authorization_backend,
    held_roles,
    resolve_request_principal,
    role_bridge,
)
from phlo_api.api.operation_controls import project_root
from phlo_api.capability_pages import capability_pages
from phlo_api.errors import (
    BackendUnavailableError,
    BadGatewayError,
    BadInputError,
    ForbiddenError,
    UnprocessableInputError,
    error_envelope,
)
from phlo_api.event_sources import ref_sources, run_sources, source_service_ids
from phlo_api.observatory_api.http_client import backend_client
from phlo_api.observatory_api.observatory_services import (
    STOPPED_BY_SOMEONE,
    load_docker_containers,
    scoped_service_observations,
)
from phlo_api.sql_access import access_of
from phlo_api.sql_statements import StatementInvalid, use_role
from phlo_api.v1_contract import (
    Environment,
    EnvironmentsResponse,
    EnvironmentTarget,
    MeResponse,
    ReadPermission,
    RoleChange,
    RoleChoice,
    RunStatusEvent,
    ServicePage,
    ServiceSnapshot,
    ServicesResponse,
)

router = APIRouter(tags=["v1"])

_RUN_LIMIT = 100
_RUN_STATUSES = frozenset(
    {
        "NOT_STARTED",
        "MANAGED",
        "QUEUED",
        "STARTING",
        "STARTED",
        "SUCCESS",
        "FAILURE",
        "CANCELING",
        "CANCELED",
    }
)
_SERVICE_PROBE_CONCURRENCY = 8
_SERVICE_PROBE_DEADLINE_SECONDS = 5.0


def _targets() -> dict[str, EnvironmentTarget]:
    """Read the canonical operator-owned map, refusing overlapping targets."""
    try:
        return get_environment_targets()
    except (OSError, ValueError, TypeError) as exc:
        raise BackendUnavailableError("Environment mapping is unavailable.") from exc


def request_of_phlo(env: Environment) -> Request:
    """What phlo reads with when nobody asked."""
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "headers": [],
            "query_string": f"env={env}".encode(),
        }
    )


def _target(
    request: Request, env: Environment, *, allowed_query: frozenset[str] = frozenset({"env"})
) -> EnvironmentTarget:
    if not set(request.query_params) <= allowed_query:
        raise BadInputError("Only the env selector is accepted.")
    if request.query_params.getlist("env") != [env]:
        raise UnprocessableInputError("Provide exactly one environment selector.")
    targets = _targets()
    if env not in targets:
        raise UnprocessableInputError("Environment is not configured.")
    return targets[env]


def _source_data(payload: Any, field: str, typename: str) -> dict[str, Any]:
    if not isinstance(payload, dict) or payload.get("errors"):
        raise BadGatewayError("Dagster returned an invalid response.")
    data = payload.get("data")
    value = data.get(field) if isinstance(data, dict) else None
    if not isinstance(value, dict) or value.get("__typename") != typename:
        raise BadGatewayError("Dagster returned an invalid response.")
    return value


async def _source_locations(provider: Any) -> set[str]:
    """The code locations one run source serves."""
    try:
        return await provider.locations()
    except EventSourceUnavailable as exc:
        raise BackendUnavailableError(str(exc)) from exc
    except EventSourceInvalid as exc:
        raise BadGatewayError(str(exc)) from exc


async def _locations() -> set[str]:
    """Union of the code locations every installed run source serves."""
    found: set[str] = set()
    for source in run_sources():
        found |= await _source_locations(source.provider)
    return found


def _run_on_ref(
    run: dict[str, Any], ref: str, *, required: bool = False, wap_promoted_only: bool = True
) -> bool:
    tags = run.get("tags")
    matches = (
        [tag["value"] for tag in tags if tag["key"] == "phlo/ref"]
        if isinstance(tags, list)
        and all(
            isinstance(tag, dict)
            and isinstance(tag.get("key"), str)
            and isinstance(tag.get("value"), str)
            for tag in tags
        )
        else []
    )
    if len(matches) != 1 and required:
        raise BackendUnavailableError("Run has no verified ref identity.")
    if len(matches) != 1 or not isinstance(tags, list):
        return False
    staging = [tag["value"] for tag in tags if tag["key"] == "phlo/wap_branch"]
    if staging and (len(staging) != 1 or staging[0] != matches[0]):
        return False
    if matches[0] == ref:
        return True
    from phlo_api.api.v1_wap import _publication_ref

    return _publication_ref(run, promoted_only=wap_promoted_only) == ref


class _RunStatusInventory(dict[str, str]):
    """Keep source scan completeness separate from scoped run counts."""

    scan_limited: bool = False


async def _runs(location: str, ref: str) -> dict[str, str]:
    rows: list[dict[str, Any]] = []
    scan_limited = False
    for source in run_sources():
        try:
            fetched = await source.provider.list_runs(_RUN_LIMIT)
        except EventSourceUnavailable as exc:
            raise BackendUnavailableError(str(exc)) from exc
        except EventSourceInvalid as exc:
            raise BadGatewayError(str(exc)) from exc
        if not isinstance(fetched, list) or len(fetched) > _RUN_LIMIT:
            raise BadGatewayError("Run source returned an invalid run list.")
        scan_limited = scan_limited or len(fetched) == _RUN_LIMIT
        rows.extend(fetched)
    runs = _RunStatusInventory()
    runs.scan_limited = scan_limited
    for row in rows:
        if not isinstance(row, dict):
            raise BadGatewayError("Run source returned an invalid run.")
        if not _run_on_ref(row, ref, wap_promoted_only=False):
            continue
        if not isinstance(row.get("repositoryOrigin"), dict):
            raise BadGatewayError("Run has no location identity.")
        origin = row["repositoryOrigin"].get("repositoryLocationName")
        if (
            not isinstance(origin, str)
            or not isinstance(row.get("runId"), str)
            or row.get("status") not in _RUN_STATUSES
        ):
            raise BadGatewayError("Run source returned an invalid run.")
        if origin == location and _run_on_ref(row, ref, required=True, wap_promoted_only=False):
            runs[row["runId"]] = row["status"]
    return runs


async def _service_health_probe(name: str, url: str) -> ServiceSnapshot:
    started = monotonic()
    try:
        async with (
            backend_client() as client,
            client.stream("GET", url, timeout=3.0, follow_redirects=False) as response,
        ):
            status_code = response.status_code
        status = "healthy" if 200 <= status_code < 300 else "unhealthy"
        reason = "health_probe_ok" if status == "healthy" else "health_probe_http_error"
    except (httpx.HTTPError, OSError, ValueError):
        status = "unavailable"
        reason = "health_probe_failed"
    return ServiceSnapshot(
        id=name,
        status=status,
        observed_at=datetime.now(UTC),
        response_time_seconds=monotonic() - started,
        runtime_state="unknown",
        definition_state="configured",
        reason=reason,
    )


async def _bound_service_health_snapshots(
    target: EnvironmentTarget, definitions: dict[str, Any]
) -> dict[str, ServiceSnapshot]:
    probes = {
        name: url
        for name, url in target.service_health_urls.items()
        if name in definitions and not getattr(definitions[name], "disabled", False)
    }
    semaphore = asyncio.Semaphore(_SERVICE_PROBE_CONCURRENCY)

    async def probe(name: str, url: str) -> ServiceSnapshot:
        async with semaphore:
            return await _service_health_probe(name, url)

    tasks = {asyncio.create_task(probe(name, str(url))): name for name, url in probes.items()}
    if not tasks:
        return {}
    try:
        completed, pending = await asyncio.wait(tasks, timeout=_SERVICE_PROBE_DEADLINE_SECONDS)
        snapshots: dict[str, ServiceSnapshot] = {}
        for task in completed:
            snapshot = task.result()
            snapshots[snapshot.id] = snapshot
        for task in pending:
            name = tasks[task]
            snapshots[name] = ServiceSnapshot(
                id=name,
                status="unavailable",
                observed_at=datetime.now(UTC),
                response_time_seconds=None,
                runtime_state="unknown",
                definition_state="configured",
                reason="health_probe_deadline_exceeded",
            )
        return snapshots
    finally:
        unfinished = [task for task in tasks if not task.done()]
        for task in unfinished:
            task.cancel()
        if unfinished:
            await asyncio.gather(*unfinished, return_exceptions=True)


async def _event_source_snapshots(target: EnvironmentTarget) -> dict[str, ServiceSnapshot]:
    """Observe the environment through every installed event source."""
    snapshots: dict[str, ServiceSnapshot] = {}
    for source in run_sources():
        started = monotonic()
        try:
            locations = await _source_locations(source.provider)
            status = "healthy" if target.dagster_location in locations else "unhealthy"
            reason = None
        except (BackendUnavailableError, BadGatewayError):
            status, reason = "unavailable", "scoped_probe_failed"
        snapshots[source.service_id] = ServiceSnapshot(
            id=source.service_id,
            status=status,
            observed_at=datetime.now(UTC),
            response_time_seconds=monotonic() - started,
            reason=reason,
        )
    for source in ref_sources():
        if snapshots.get(source.service_id) is not None and (
            snapshots[source.service_id].status != "healthy"
        ):
            continue  # One source's failure is not masked by its other contract.
        started = monotonic()
        try:
            probe = await source.provider.probe_ref(target.nessie_ref)
        except (EventSourceUnavailable, EventSourceInvalid):
            snapshots[source.service_id] = ServiceSnapshot(
                id=source.service_id,
                status="unavailable",
                observed_at=datetime.now(UTC),
                response_time_seconds=monotonic() - started,
                reason="scoped_probe_failed",
            )
            continue
        snapshots[source.service_id] = ServiceSnapshot(
            id=source.service_id,
            status=probe.status,
            observed_at=datetime.now(UTC) if probe.observed else None,
            response_time_seconds=probe.response_time_seconds,
            reason=probe.reason,
        )
    return snapshots


# The recorder looks at least once a minute; after a few misses it is not watching.
_RECORDED_SERVICES_MAX_AGE_SECONDS = 180.0
_RECORDED_STATES: dict[State, tuple[str, str]] = {
    "healthy": ("healthy", "running"),
    "starting": ("degraded", "starting"),
    "restarting": ("unhealthy", "starting"),
    "unhealthy": ("unhealthy", "running"),
    "failed": ("unhealthy", "stopped"),
    "stopped": ("inactive", "stopped"),
    "completed": ("inactive", "stopped"),
}


def _recorded_service_snapshots(target: EnvironmentTarget) -> dict[str, ServiceSnapshot]:
    """What the project's recorder last saw of the services in this API's own stack.

    The API's container cannot ask the container runtime. The recorder can, and
    keeps what it saw in the project. Only an environment bound to that stack has
    such a record here: another one, or one that names no stack, is not known. In
    a stack without containers a record is from before the project moved.
    """
    if runs_without_containers(project_root()):
        return {}
    root = journal.journal_root(project_root())
    recorded = recorder.recorded_services(root) if root is not None else None
    if recorded is None:
        return {}
    project, seen, states = recorded
    if target.compose_project != project:
        return {}
    current = (datetime.now(UTC) - seen).total_seconds() <= _RECORDED_SERVICES_MAX_AGE_SECONDS
    snapshots: dict[str, ServiceSnapshot] = {}
    for state in states:
        status, runtime = _RECORDED_STATES[state.state]
        snapshots[state.service] = ServiceSnapshot.model_validate(
            {
                "id": state.service,
                "status": status if current else "unknown",
                "observed_at": seen,
                "response_time_seconds": None,
                "runtime_state": runtime if current else "unknown",
                "definition_state": "configured",
                "reason": state.state if current else "not_watched",
                "detail": state.detail
                if current
                else "last seen a while ago; any phlo command on the host watches again",
            }
        )
    return snapshots


def _has_processes(root: Path, target: EnvironmentTarget) -> bool:
    """Whether the target is this project, and its own services are processes."""
    return runs_without_containers(root) and _is_here(root, target)


def _is_here(root: Path, target: EnvironmentTarget) -> bool:
    return target.compose_project == stack_name(get_project_name_from_config(root), root)


def _is_a_process_itself(root: Path) -> bool:
    """Whether this API is one of the project's processes, and so sees the others.

    In a container the numbers of the processes on its host mean nothing.
    """
    own = read_native_state(root).get("phlo-api", {}).get("pid")
    return own in {os.getpid(), os.getppid()}


def _process_snapshots(target: EnvironmentTarget) -> dict[str, ServiceSnapshot]:
    """The services that are processes beside this one: all of them, or some with ``--native``."""
    root = project_root()
    if not _is_here(root, target):
        return {}
    if not runs_without_containers(root) and not _is_a_process_itself(root):
        return {}
    stopped = {
        name: ServiceSnapshot(
            id=name,
            status="inactive",
            observed_at=datetime.now(UTC),
            response_time_seconds=None,
            runtime_state="stopped",
            definition_state="configured",
            reason="stopped",
        )
        for name in stopped_processes(root)
    }
    return stopped | {
        name: ServiceSnapshot(
            id=name,
            status="healthy" if running else "unhealthy",
            observed_at=datetime.now(UTC),
            response_time_seconds=None,
            runtime_state="running" if running else "stopped",
            definition_state="configured",
            reason="process_running" if running else "process_ended",
        )
        for name, running in service_processes(root).items()
    }


async def _service_snapshots(target: EnvironmentTarget) -> list[ServiceSnapshot]:
    try:
        definitions = ServiceDiscovery().discover()
    except Exception as exc:
        raise BackendUnavailableError("Service discovery is unavailable.") from exc
    if not definitions:
        raise BackendUnavailableError("Service discovery is unavailable.")

    # Definitions are identities, not observations. Docker evidence is usable
    # only with an explicit operator-owned environment binding.
    items = {
        name: ServiceSnapshot(
            id=name,
            status="inactive" if getattr(definition, "disabled", False) else "unknown",
            observed_at=None,
            response_time_seconds=None,
            definition_state="disabled" if getattr(definition, "disabled", False) else "available",
            reason="disabled"
            if getattr(definition, "disabled", False)
            else "no_environment_binding",
        )
        for name, definition in definitions.items()
    }
    items.update(await run_sync(_recorded_service_snapshots, target))
    processes = await run_sync(_process_snapshots, target)
    items.update(processes)
    root = project_root()
    here_as_processes = _has_processes(root, target)
    tools = beside_processes.Tools(root, definitions) if here_as_processes else None
    if target.compose_project and (tools is None or tools.names):
        containers = await run_sync(load_docker_containers, target.compose_project)
        observations = await run_sync(
            scoped_service_observations, target.compose_project, containers
        )
        if tools is not None:
            # A container with the name of a process only leads to that process.
            observations = {
                name: seen for name, seen in observations.items() if name in tools.names
            }
            # Someone who stops a tool takes its container away.
            seen_or_stopped = observations.keys() | processes.keys()
            for name in set(tools.lasting) - seen_or_stopped:
                items[name] = ServiceSnapshot(
                    id=name,
                    status="unhealthy",
                    observed_at=datetime.now(UTC),
                    response_time_seconds=None,
                    runtime_state="stopped",
                    definition_state="configured",
                    reason="container_gone",
                )
        for name, (runtime, health) in observations.items():
            known = items.get(name)
            finished = known is not None and known.reason in {"completed", "stopped"}
            if runtime == "stopped" and (name in processes or finished):
                # It runs as a process instead, did all it is for, or was stopped by someone.
                continue
            status = (
                "unhealthy"
                if health.state == "error"
                else "inactive"
                if runtime == "stopped"
                else "degraded"
                if health.state == "warning"
                else "healthy"
                if health.state == "ok"
                else "unknown"
            )
            items[name] = ServiceSnapshot(
                id=name,
                status=status,
                observed_at=datetime.now(UTC),
                response_time_seconds=None,
                runtime_state="running" if runtime == "unhealthy" else runtime,
                definition_state="configured",
                reason="stopped"
                if health == STOPPED_BY_SOMEONE
                else f"docker_{runtime}_{health.state}",
            )
    runtime_failures = {name: item for name, item in items.items() if item.status == "unhealthy"}
    # What someone stopped does not answer, and that is no failure.
    stopped = {
        name: item
        for name, item in items.items()
        if item.status == "inactive" and item.runtime_state == "stopped"
    }
    items.update(await _bound_service_health_snapshots(target, definitions))
    for service_id, snapshot in (await _event_source_snapshots(target)).items():
        if items.get(service_id) is None or items[service_id].status != "unhealthy":
            items[service_id] = snapshot
    items.update(
        {
            name: item
            for name, item in stopped.items()
            # The record of a container can be older than an answer; that of a process is not.
            if name in processes or items[name].status != "healthy"
        }
    )
    items.update(runtime_failures)
    if len(items) > 500:
        raise BackendUnavailableError("Service inventory exceeds the v1 page limit.")
    for name, url in target.service_health_urls.items():
        if name in items:
            # Display the configured health host, never a URL path or credentials.
            origin = urlsplit(str(url))._replace(path="", query="", fragment="").geturl()
            items[name] = items[name].model_copy(update={"health_origin": origin})
    return [
        items[name].model_copy(
            update={"about": definitions[name].description or None if name in definitions else None}
        )
        for name in sorted(items)
    ]


def _web_pages(
    target: EnvironmentTarget, items: Iterable[ServiceSnapshot]
) -> dict[str, ServicePage]:
    """Where people open each service that has a web page, as the host said last.

    The API's container has neither the packages of every service nor their ports.
    """
    seen = usage.last_seen(project_root())
    if seen is None or seen.project != target.compose_project:
        return {}
    running = {item.id for item in items if item.runtime_state == "running"}
    if running - {service.service for service in seen.services}:
        # Someone added one since, and the host looks again only when it is asked.
        usage.someone_looks(project_root())
    named = names.addresses(project_root())
    return {
        service.service: ServicePage.model_validate(
            service.page.model_dump(exclude={"own", "by_ingress"})
            | {"named": named.get(service.service)}
        )
        for service in seen.services
        if service.page and not service.page.own
    }


def _canonical(request: Request, principal: AuthPrincipal) -> Principal:
    if is_regulated():
        try:
            return EnforcementContext.get_instance().canonicalize(principal)
        except Exception as exc:
            raise BackendUnavailableError("Identity authority is unavailable.") from exc
    canonical = resolve_request_principal(request, require_auth=True)
    assert canonical is not None  # Enforced by the v1 manifest boundary.
    return canonical


def is_allowed(request: Request, env: Environment, action: str, resource_type: str) -> bool:
    """Whether the caller may take ``action`` on ``resource_type`` in ``env``.

    Raises ``BackendUnavailableError`` when authorization cannot answer, so a
    caller never mistakes an outage for a denial or an allowance.
    """
    principal = get_request_principal(request)
    assert principal is not None  # Enforced by the v1 manifest boundary.
    resource = ResourceRef(resource_type=resource_type, resource_id=f"env={env}")
    context = create_decision_context(request, env)
    if is_regulated():
        try:
            decision = (
                # A page that only asks tries nothing, so there is nothing to record.
                would_allow(principal, action, resource, context)
                if request.method in {"GET", "HEAD"}
                else enforce(
                    principal=principal,
                    action=action,
                    resource=resource,
                    context=context,
                    request_id=request.state.request_id,
                    surface="phlo-api",
                    correlation_id=request.state.request_id,
                )
            )
        except Exception as exc:
            raise BackendUnavailableError("Authorization is unavailable.") from exc
        if decision.variant == "error":
            raise BackendUnavailableError("Authorization is unavailable.")
        return decision.allowed
    backend = get_authorization_backend()
    if backend is None:
        raise BackendUnavailableError("Authorization is unavailable.")
    try:
        explained = backend.explain_decision(
            _canonical(request, principal), action, resource, context
        )
    except Exception as exc:
        raise BackendUnavailableError("Authorization is unavailable.") from exc
    if explained.reason_code == "backend_unavailable":
        raise BackendUnavailableError("Authorization is unavailable.")
    return explained.allowed


def _permissions(request: Request) -> dict[Environment, list[ReadPermission]]:
    actions: tuple[tuple[ReadPermission, str], ...] = (
        ("service.read", "service"),
        ("run.read", "run"),
    )
    return {
        env: [
            action
            for action, resource_type in actions
            if is_allowed(request, env, action, resource_type)
        ]
        for env in _targets()
    }


@router.get("/me", response_model=MeResponse)
def v1_me(request: Request) -> MeResponse:
    """Say who you are to the API: your roles and what you may do."""
    principal = get_request_principal(request)
    assert principal is not None
    canonical = _canonical(request, principal)
    return MeResponse.model_validate(
        {
            "subject": principal.subject,
            "principal_type": principal.principal_type,
            "email": principal.email,
            "roles": list(canonical.roles),
            "role": principal.attributes.get(ROLE_IN_USE),
            "usable_roles": list(role_bridge().usable_roles(held_roles(request))),
            "permissions": _permissions(request),
        }
    )


@router.post("/me/role", response_model=RoleChoice)
def v1_me_role(request: Request, payload: RoleChange) -> RoleChoice:
    """Read a USE ROLE statement and check that you have the role.

    Nothing is kept here. Send the role as the X-Phlo-Role header from then on.
    """
    try:
        chosen = use_role(payload.sql)
    except StatementInvalid as exc:
        raise UnprocessableInputError(str(exc), code="statement_invalid") from exc
    if chosen is None:
        raise UnprocessableInputError("That is not a USE ROLE statement.", code="statement_invalid")
    held = held_roles(request)
    if chosen.role is None:
        return RoleChoice(role=None, roles=list(held))
    try:
        return RoleChoice(role=chosen.role, roles=list(role_bridge().only(chosen.role, held)))
    except RoleNotHeldError as exc:
        raise ForbiddenError(str(exc), code="role_not_held") from exc


@router.get("/environments", response_model=EnvironmentsResponse)
async def v1_environments(request: Request) -> EnvironmentsResponse:
    """List the environments, and whether each one is available."""
    targets = _targets()
    items = []
    permissions = _permissions(request)
    for env in targets:
        if "service.read" not in permissions[env] and not (
            access_of(request, env).may_know_something()
        ):
            continue
        statuses = {item.id: item.status for item in await _service_snapshots(targets[env])}
        required = source_service_ids()
        items.append(
            {
                "env": env,
                "status": "available"
                if all(statuses.get(service_id) == "healthy" for service_id in required)
                else "unavailable",
            }
        )
    if not items:
        raise HTTPException(status_code=403, detail="Access denied.")
    default = get_default_environment()
    if not any(item["env"] == default for item in items):
        default = items[0]["env"]
    promotion = load_project_model().promotion
    source = promotion.source_environment if promotion else None
    if source is None and {"prod", "staging"} <= targets.keys():
        source = "staging"  # Compatibility for the existing opt-in promotion deployment.
    if not any(item["env"] == source for item in items):
        source = None
    return EnvironmentsResponse.model_validate(
        {
            "items": items,
            "default_environment": default,
            "promotion_source_environment": source,
            "timezone": project_timezone().key,
            "audited": audit_enabled(),
            "capability_pages": await run_sync(
                partial(capability_pages, promotes=source is not None)
            ),
        }
    )


@router.get("/services", response_model=ServicesResponse)
async def v1_services(request: Request, env: Annotated[Environment, Query()]) -> ServicesResponse:
    """List the services of an environment, and whether each one is healthy."""
    target = _target(request, env)
    items = await _service_snapshots(target)
    web_pages = await run_sync(_web_pages, target, items)
    return ServicesResponse(
        env=env,
        dagster_location=target.dagster_location,
        nessie_ref=target.nessie_ref,
        items=[item.model_copy(update={"page": web_pages.get(item.id)}) for item in items],
        next_cursor=None,
    )


def _frame(kind: str, data: dict[str, Any], cursor: str | None = None) -> str:
    prefix = f"id: {cursor}\n" if cursor else ""
    return f"{prefix}event: {kind}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


@router.get(
    "/events",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}}},
)
async def v1_events(request: Request, env: Annotated[Environment, Query()]) -> StreamingResponse:
    """Stream changes to runs and services while you stay connected."""
    if request.headers.get("last-event-id"):
        raise BadInputError(
            "Event replay is not supported; resync from /services.", code="resync_required"
        )
    target = _target(request, env)
    # Preflight both sources before returning streaming headers.
    services = await _service_snapshots(target)
    required = source_service_ids()
    if any(item.id in required and item.status != "healthy" for item in services):
        raise BackendUnavailableError("Environment sources are unavailable.")
    watches_runs = bool(run_sources())
    runs = await _runs(target.dagster_location, target.nessie_ref) if watches_runs else {}
    connection = uuid4().hex

    async def stream():
        def service_state(item: ServiceSnapshot) -> tuple[str, str, str, str | None]:
            return item.status, item.runtime_state, item.definition_state, item.reason

        previous_services = {item.id: service_state(item) for item in services}
        previous_runs = runs
        sequence = 0
        deadline = monotonic() + 60
        while monotonic() < deadline:
            if await request.is_disconnected():
                return
            await asyncio.sleep(2)
            try:
                current_services = await _service_snapshots(target)
            except (BackendUnavailableError, BadGatewayError) as exc:
                yield _frame("error", error_envelope(exc))
                return
            for item in current_services:
                if previous_services.get(item.id) != service_state(item):
                    sequence += 1
                    yield _frame(
                        "service.status",
                        {"env": env, **item.model_dump(mode="json")},
                        f"{connection}:{sequence}",
                    )
            if any(item.id in required and item.status != "healthy" for item in current_services):
                yield _frame(
                    "error",
                    error_envelope(BackendUnavailableError("Environment sources are unavailable.")),
                )
                return
            try:
                current_runs = (
                    await _runs(target.dagster_location, target.nessie_ref) if watches_runs else {}
                )
            except (BackendUnavailableError, BadGatewayError) as exc:
                yield _frame("error", error_envelope(exc))
                return
            for run_id, status in current_runs.items():
                if previous_runs.get(run_id) != status:
                    sequence += 1
                    event = RunStatusEvent.model_validate(
                        {
                            "env": env,
                            "run_id": run_id,
                            "status": status,
                            "observed_at": datetime.now(UTC),
                        }
                    )
                    yield _frame(
                        "run.status", event.model_dump(mode="json"), f"{connection}:{sequence}"
                    )
            previous_services = {item.id: service_state(item) for item in current_services}
            previous_runs = current_runs
            yield ": heartbeat\n\n"

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
