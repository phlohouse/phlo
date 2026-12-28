"""Provider-neutral Pydantic models for the Observatory API.

The Literal aliases here define the canonical status and state vocabularies;
every provider backend maps its native states onto these models so
Observatory renders one uniform surface.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

HealthState = Literal["ok", "warning", "error", "unknown"]
ServiceStatus = Literal["running", "stopped", "unhealthy", "starting", "unknown"]
ServiceDefinitionState = Literal["configured", "available"]
OperationStatus = Literal["queued", "running", "succeeded", "failed", "skipped", "unknown"]
RunStatus = Literal["queued", "running", "succeeded", "failed", "cancelled", "unknown"]
QualityStatus = Literal["passing", "failing", "warning", "unknown"]
PublicationState = Literal["draft", "published", "retired"]


class ObservatoryHealth(BaseModel):
    """Neutral health state for any Observatory resource."""

    state: HealthState
    message: str | None = None


class ObservatoryExternalLink(BaseModel):
    """Provider-neutral link exposed to Observatory."""

    label: str
    url: str
    kind: str = "external"


class ObservatoryResourceRef(BaseModel):
    """Small reference to another Observatory resource."""

    kind: str
    id: str
    label: str


class ObservatoryAction(BaseModel):
    """Provider-neutral action descriptor."""

    id: str
    label: str
    kind: str
    enabled: bool = False
    requires_confirmation: bool = True
    reason: str | None = None
    risk_level: Literal["low", "medium", "high", "critical"] = "low"
    required_capability: str | None = None
    required_service: str | None = None
    required_permission: str | None = None
    equivalent_cli_command: str | None = None
    expected_evidence: list[str] = Field(default_factory=list)
    background_operation_id: str | None = None


class ObservatoryService(BaseModel):
    """Provider-neutral service summary."""

    id: str
    name: str
    kind: str
    status: ServiceStatus
    health: ObservatoryHealth
    definition_state: ServiceDefinitionState = "available"
    runtime_state: ServiceStatus = "unknown"
    in_stack: bool = False
    disabled: bool = False
    profile: str | None = None
    backend: str = "unknown"
    depends_on: list[str] = Field(default_factory=list)
    impacts: list[str] = Field(default_factory=list)
    links: list[ObservatoryExternalLink] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ObservatoryOperation(BaseModel):
    """Provider-neutral operation summary."""

    id: str
    name: str
    kind: str
    status: OperationStatus
    health: ObservatoryHealth
    target: ObservatoryResourceRef | None = None
    started_at: str | None = None
    completed_at: str | None = None
    duration_seconds: float | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ObservatoryOperationDetail(BaseModel):
    """Provider-neutral operation detail."""

    operation: ObservatoryOperation
    related: list[ObservatoryResourceRef] = Field(default_factory=list)
    logs: list[ObservatoryLogEvent] = Field(default_factory=list)
    actions: list[ObservatoryAction] = Field(default_factory=list)


class ObservatoryLogEvent(BaseModel):
    """Provider-neutral log event summary."""

    id: str
    timestamp: str | None = None
    level: str = "info"
    message: str
    source: str | None = None
    resource: ObservatoryResourceRef | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ObservatorySettings(BaseModel):
    """Provider-neutral Observatory settings summary."""

    version: int = 2
    defaults: dict[str, str] = Field(default_factory=dict)
    features: dict[str, bool] = Field(default_factory=dict)
    storage: dict[str, str] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)
