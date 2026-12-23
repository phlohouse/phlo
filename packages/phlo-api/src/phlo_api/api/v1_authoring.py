"""Canonical Observatory routes for the existing audited authoring service."""

from typing import Any, Literal

from fastapi import APIRouter, Request
from phlo.capabilities.workflow_wizard import WorkflowFieldType
from pydantic import field_validator

from phlo_api.api import authoring
from phlo_api.api.authoring import CreateWorkflowRequest, PathValidationRequest
from phlo_api.observatory_api.observatory_workflow_wizard import list_source_kinds
from phlo_api.v1_contract import WireModel

router = APIRouter(tags=["v1 authoring"])


class WorkflowCreationView(WireModel):
    workflow_type: str
    provider: str
    domain: str
    table: str
    files: list[str]
    next_steps: list[str]
    metadata: dict[str, Any] | None = None


class ValidationView(WireModel):
    valid: bool
    errors: list[str]
    warnings: list[str] = []
    providers: list[str] = []
    asset_keys: list[str] = []
    workflow_path: str | None = None
    schema_path: str | None = None


class SourceKindField(WireModel):
    name: str
    label: str
    field_type: WorkflowFieldType
    required: bool
    description: str | None = None
    default: str | int | float | bool | None = None
    options: list[str]
    secret: bool

    @field_validator("default", mode="before")
    @classmethod
    def _scalar_default(cls, value: Any) -> Any:
        # The generic form can only prefill scalar values.
        return value if isinstance(value, str | int | float | bool) else None


class SourceKindView(WireModel):
    id: str
    package: str
    label: str
    description: str
    flow: Literal["csv-table", "file-upload", "fields"]
    provider: str | None
    fields: list[SourceKindField]


class SourceKindPage(WireModel):
    items: list[SourceKindView]


@router.get("/authoring/source-kinds", response_model=SourceKindPage)
def v1_source_kinds() -> dict[str, Any]:
    """List the source kinds the installed packages can add; nothing is hard-coded."""
    return {"items": list_source_kinds()}


@router.post("/authoring/workflows", response_model=WorkflowCreationView)
def v1_create_workflow(payload: CreateWorkflowRequest, request: Request) -> dict[str, Any]:
    """Create source files with the same scope, rate limit and audit controls as CLI authoring."""
    return authoring.create_workflow(payload, request)


@router.post("/authoring/workflows/validate", response_model=ValidationView)
def v1_validate_workflow(payload: PathValidationRequest, request: Request) -> dict[str, Any]:
    """Validate a project workflow without bypassing project-write scope checks."""
    return authoring.validate_workflow(payload, request)


@router.post("/authoring/schemas/validate", response_model=ValidationView)
def v1_validate_schema(payload: PathValidationRequest, request: Request) -> dict[str, Any]:
    """Validate a project schema using the established path-containment checks."""
    return authoring.validate_schema(payload, request)
