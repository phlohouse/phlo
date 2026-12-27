"""Authenticated capability readiness. Probes never initialise or modify business state."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from time import monotonic
from typing import Annotated, Literal

import psycopg2
from fastapi import APIRouter, Query, Request
from phlo.capabilities.read_only_query import (
    ReadOnlyQueryBudget,
    ReadOnlyQueryInvalid,
    ReadOnlyQueryLimitExceeded,
    ReadOnlyQueryPreflight,
    ReadOnlyQueryUnavailable,
)
from phlo.capabilities.resolver import resolve_read_only_query
from phlo.config.process import get_process_settings
from pydantic import Field

from phlo_api.api.v1 import _locations, _target
from phlo_api.errors import BackendUnavailableError, BadGatewayError
from phlo_api.settings import get_deployment_settings
from phlo_api.v1_contract import Environment, WireModel

router = APIRouter(tags=["v1 readiness"])

# The first query opens the catalogue, which takes several seconds when a service on the
# internet keeps it. Queries themselves get longer than this.
_PROBE_SECONDS = 20


class ReadinessCheck(WireModel):
    state: Literal["configured", "ready", "unavailable", "degraded", "disabled"]
    reason_code: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    message: str
    remediation: str


class FeatureReadiness(WireModel):
    env: Environment
    observed_at: datetime
    correlation_id: str
    capabilities: dict[str, list[ReadinessCheck]]


def _storage_readiness() -> dict[str, list[ReadinessCheck]]:
    """Validate required columns with zero-row reads in a read-only transaction."""
    queries = {
        "incidents": (
            "SELECT incident_id, env, asset_id, kind, title, status, owner, version, created_at, updated_at, severity, asset_ids, description, notify_qa, pause_downstream, origin FROM phlo.incident LIMIT 0",
            "SELECT * FROM phlo.incident_event LIMIT 0",
            "SELECT subject, name FROM phlo.person LIMIT 0",
            "SELECT * FROM phlo.incident_signal LIMIT 0",
            "SELECT * FROM phlo.incident_command LIMIT 0",
            "SELECT * FROM phlo.incident_subscription LIMIT 0",
            "SELECT * FROM phlo.incident_follow_up LIMIT 0",
            "SELECT * FROM phlo.incident_schema_decision LIMIT 0",
            "SELECT * FROM phlo.asset_incident_policy LIMIT 0",
            "SELECT * FROM phlo.incident_query_evidence LIMIT 0",
            "SELECT * FROM phlo.incident_effect LIMIT 0",
            "SELECT * FROM phlo.query_execution LIMIT 0",
        ),
        "query_usage": (
            "SELECT * FROM phlo.query_usage_event LIMIT 0",
            "SELECT env, table_id, catalog_version, nessie_ref, source_id, query_id, occurred_at, query_state FROM phlo.asset_query_usage LIMIT 0",
        ),
    }
    result: dict[str, list[ReadinessCheck]] = {}
    dsn = get_process_settings().api_database_url
    if not dsn:
        return {
            name: [
                ReadinessCheck(
                    state="unavailable",
                    reason_code="configuration_missing",
                    message="Durable storage is not configured.",
                    remediation="Configure PHLO_API_DB_URL or PHLO_RUN_EVIDENCE_DB_URL and apply the documented API schema migrations.",
                )
            ]
            for name in queries
        }
    connection = None
    deadline = monotonic() + 5
    try:
        connection = psycopg2.connect(dsn, connect_timeout=3, options="-c statement_timeout=2000")
        connection.set_session(readonly=True)
        for name, statements in queries.items():
            try:
                with connection.cursor() as cursor:
                    for query in statements:
                        if monotonic() >= deadline:
                            raise psycopg2.OperationalError("Readiness probe deadline exceeded.")
                        cursor.execute(query)
                result[name] = [
                    ReadinessCheck(
                        state="ready",
                        reason_code="ready",
                        message="Required storage schema is readable.",
                        remediation="",
                    )
                ]
            except psycopg2.Error as exc:
                missing = exc.pgcode in {"42P01", "42703", "3F000"}
                result[name] = [
                    ReadinessCheck(
                        state="unavailable",
                        reason_code="schema_missing" if missing else "backend_unavailable",
                        message="Required storage schema is missing or outdated."
                        if missing
                        else "Durable storage is unavailable.",
                        remediation="Apply the documented API schema migrations, then check again."
                        if missing
                        else "Check database connectivity and read permissions, then check again.",
                    )
                ]
            finally:
                connection.rollback()
    except (psycopg2.Error, ValueError):
        return {
            name: [
                ReadinessCheck(
                    state="unavailable",
                    reason_code="backend_unavailable",
                    message="Durable storage is unavailable.",
                    remediation="Check database configuration, connectivity and read permissions, then check again.",
                )
            ]
            for name in queries
        }
    finally:
        if connection is not None:
            connection.close()
    return result


async def _orchestration_readiness(location: str) -> ReadinessCheck:
    try:
        locations = await asyncio.wait_for(_locations(), timeout=5)
        loaded = location in locations
        orchestration = ReadinessCheck(
            state="ready" if loaded else "unavailable",
            reason_code="ready" if loaded else "code_location_unavailable",
            message="Configured code location is loaded."
            if loaded
            else "Configured code location is not loaded.",
            remediation=""
            if loaded
            else "Load the configured orchestrator code location, then check again.",
        )
    except (BackendUnavailableError, BadGatewayError, TimeoutError):
        orchestration = ReadinessCheck(
            state="unavailable",
            reason_code="backend_unavailable",
            message="The orchestrator is unavailable.",
            remediation="Check the orchestrator service and its configured endpoint, then check again.",
        )
    return orchestration


def _deployment_checks() -> list[ReadinessCheck]:
    """The process assertions every query engine's sessions rely on."""
    try:
        deployment = get_deployment_settings()
    except ValueError:
        return [
            ReadinessCheck(
                state="unavailable",
                reason_code="configuration_invalid",
                message="Deployment process settings are invalid.",
                remediation="Review process-only assertions and require WEB_CONCURRENCY=1.",
            )
        ]
    return [
        ReadinessCheck(
            state="unavailable",
            reason_code="enforcement_unverified",
            message=f"Deployment assertion is absent or contradicted: {name}.",
            remediation=f"Verify {name} in the actual runtime before asserting it. Active sessions are process-local and do not survive restart.",
        )
        for name, asserted in (
            ("single API replica", deployment.query_single_replica),
            (
                "single API process",
                deployment.query_single_process and deployment.web_concurrency == 1,
            ),
        )
        if not asserted
    ]


async def _preview_readiness(request: Request, env: str, ref: str) -> list[ReadinessCheck]:
    """Readiness of the selected query engine's read-only path for the Query page."""
    try:
        _, engine = resolve_read_only_query()
    except ReadOnlyQueryUnavailable as exc:
        return [
            ReadinessCheck(
                state="disabled",
                reason_code="intentionally_disabled",
                message=str(exc),
                remediation="Install a query engine that offers a read-only path, or select one with capabilities.defaults.query_engine in phlo.yaml.",
            )
        ]
    if isinstance(engine, ReadOnlyQueryPreflight):
        checks = [ReadinessCheck.model_validate(check) for check in engine.preflight(env)]
    else:
        checks = _deployment_checks()
    if any(check.state != "configured" for check in checks):
        return checks
    try:
        scope = engine.scope(env, ref)
        result = await asyncio.wait_for(
            engine.run(
                engine.validate("SELECT 1 AS phlo_readiness", scope),
                scope=scope,
                limit=1,
                budget=ReadOnlyQueryBudget(rows=1, seconds=_PROBE_SECONDS),
            ),
            timeout=_PROBE_SECONDS,
        )
        if result.get("rows") != [{"phlo_readiness": 1}]:
            raise ReadOnlyQueryUnavailable("Readiness probe returned an invalid result.")
        checks = [
            ReadinessCheck(
                state="configured",
                reason_code="backend_reachable",
                message=f"{engine.display_name} read-only query connection verified.",
                remediation="Connection verification does not verify read-only enforcement, query limits or recovery. These controls also apply during local development; complete the deployment checklist before sharing a deployment.",
            )
        ]
    except (
        ReadOnlyQueryUnavailable,
        ReadOnlyQueryLimitExceeded,
        ReadOnlyQueryInvalid,
        TimeoutError,
    ) as exc:
        if isinstance(exc, (TimeoutError, ReadOnlyQueryLimitExceeded)):
            message = (
                f"{engine.display_name} did not answer a test query in {_PROBE_SECONDS} seconds."
            )
            remediation = (
                "It may be busy or still starting, so check again in a moment. "
                "If it stays like this, check its address and its credentials."
            )
        else:
            message = f"{engine.display_name} could not run a test query. {exc}"
            remediation = "Fix this, then check again."
        checks = [
            ReadinessCheck(
                state="unavailable",
                reason_code="backend_unavailable",
                message=message,
                remediation=remediation,
            )
        ]
    return checks


@router.get("/readiness", response_model=FeatureReadiness)
async def v1_readiness(request: Request, env: Annotated[Environment, Query()]) -> FeatureReadiness:
    """Say whether an environment is ready, and what to fix if it is not."""
    try:
        target = _target(request, env)
    except BackendUnavailableError:
        return FeatureReadiness(
            env=env,
            observed_at=datetime.now(UTC),
            correlation_id=request.state.request_id,
            capabilities={
                "environment": [
                    ReadinessCheck(
                        state="unavailable",
                        reason_code="configuration_invalid",
                        message="Environment configuration is missing or invalid.",
                        remediation="Configure environments and default_environment in phlo.yaml, then check again. A runtime override must contain the configured default.",
                    )
                ]
            },
        )
    orchestration, storage, preview = await asyncio.gather(
        _orchestration_readiness(target.dagster_location),
        asyncio.to_thread(_storage_readiness),
        _preview_readiness(request, env, target.nessie_ref),
    )
    return FeatureReadiness(
        env=env,
        observed_at=datetime.now(UTC),
        correlation_id=request.state.request_id,
        capabilities={
            "orchestration": [orchestration],
            **storage,
            "query_preview": preview,
        },
    )
