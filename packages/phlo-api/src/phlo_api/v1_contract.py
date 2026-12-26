"""Typed /api/v1 phase-1 wire contracts."""

from __future__ import annotations

from typing import Literal

from phlo.config_schema import EnvironmentId as Environment
from phlo.config_schema import EnvironmentTarget as EnvironmentTarget
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

ServiceStatus = Literal["healthy", "degraded", "unhealthy", "unknown", "unavailable", "inactive"]
RunStatus = Literal[
    "NOT_STARTED",
    "MANAGED",
    "QUEUED",
    "STARTING",
    "STARTED",
    "SUCCESS",
    "FAILURE",
    "CANCELING",
    "CANCELED",
]
ReadPermission = Literal["service.read", "run.read"]


class WireModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, json_schema_serialization_defaults_required=True
    )


class EnvironmentSelection(WireModel):
    """Required query selection for an environment-sensitive resource."""

    env: Environment


class ProviderActionResult(WireModel):
    """Required acceptance decision with optional provider-specific outcome evidence."""

    model_config = ConfigDict(extra="allow")
    accepted: bool
    run_id: str | None = None
    message: str | None = None


class MeResponse(WireModel):
    subject: str = Field(min_length=1)
    principal_type: Literal["user", "service", "platform"]
    email: str | None
    # What counts now: every role you have, or only the one in use and what it includes.
    roles: list[str]
    # The one role you work in, if you chose one.
    role: str | None = None
    # The roles that you can choose to work in.
    usable_roles: list[str] = Field(default_factory=list)
    permissions: dict[Environment, list[ReadPermission]]


class RoleChange(WireModel):
    sql: str = Field(min_length=1, max_length=1000)


class RoleChoice(WireModel):
    """The role that USE ROLE names, or no role when every one of yours counts."""

    role: str | None
    roles: list[str]


class EnvironmentAvailability(WireModel):
    env: Environment
    status: Literal["available", "unavailable"]


class EnvironmentsResponse(WireModel):
    items: list[EnvironmentAvailability]
    default_environment: Environment | None = None
    promotion_source_environment: Environment | None = None
    # Whose clock schedules go by, and whose midnight starts a day.
    timezone: str
    # Whether refusals and changes go into the audit log.
    audited: bool


class ServiceSnapshot(WireModel):
    id: str = Field(min_length=1)
    status: ServiceStatus
    observed_at: AwareDatetime | None
    response_time_seconds: float | None = Field(ge=0)
    runtime_state: Literal["running", "starting", "stopped", "unknown"] = "unknown"
    definition_state: Literal["configured", "available", "disabled", "unknown"] = "unknown"
    reason: str | None = None
    detail: str | None = None
    health_origin: str | None = None
    # What it is for, in a few words.
    about: str | None = None

    @model_validator(mode="after")
    def require_observation_for_measured_status(self) -> ServiceSnapshot:
        if self.status in {"healthy", "degraded", "unhealthy"} and self.observed_at is None:
            raise ValueError("Measured service status requires observed_at")
        return self


class ServicesResponse(WireModel):
    env: Environment
    dagster_location: str | None = None
    nessie_ref: str | None = None
    items: list[ServiceSnapshot]
    next_cursor: str | None


class RunStatusEvent(WireModel):
    env: Environment
    run_id: str = Field(min_length=1)
    status: RunStatus
    observed_at: AwareDatetime
