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


CapabilityPageName = Literal[
    "branches",
    "staging",
    "checked_first",
    "reports",
    "query",
    "notebooks",
    "models",
    "changes",
]


class CapabilityPage(WireModel):
    """A page that is there because an installed package can fill it."""

    page: CapabilityPageName
    # What people call the product that fills it, where one does.
    provider: str | None = None
    # What it can do there. The page has no button for the rest.
    actions: list[str] = Field(default_factory=list)


class EnvironmentsResponse(WireModel):
    items: list[EnvironmentAvailability]
    default_environment: Environment | None = None
    promotion_source_environment: Environment | None = None
    # Whose clock schedules go by, and whose midnight starts a day.
    timezone: str
    # Whether refusals and changes go into the audit log.
    audited: bool
    # The pages for a capability that this project has. Without one, there is no such page.
    capability_pages: list[CapabilityPage]


class ServicePage(WireModel):
    """The web page that a service has of its own."""

    title: str
    # Where the lakehouse's own computer has it.
    port: int
    path: str
    scheme: Literal["http", "https"]
    # Whether other computers can reach that port too.
    open_to_others: bool
    # The address with a name that this computer has for it, such as
    # http://superset.phlo.localhost, on a project whose services go by name.
    named: str | None
    # The whole address, for a project that gave the page one of its own.
    public_url: str | None
    # What to do before it is of any use, and the secret that signs someone in.
    first: str | None
    password: str | None
    # Whether a page of Observatory can show it.
    inside: bool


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
    # Where people open it, for one that has a web page and belongs to this lakehouse.
    page: ServicePage | None = None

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
