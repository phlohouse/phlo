"""Canonical Observatory routes for the existing audited authoring service."""

from typing import Any, Literal

from fastapi import APIRouter, Request
from phlo.capabilities.pipeline_wizard import PipelineFieldType
from pydantic import field_validator

from phlo_api.api import authoring
from phlo_api.api.authoring import CreatePipelineRequest, PathValidationRequest
from phlo_api.observatory_api.observatory_pipeline_wizard import list_source_kinds
from phlo_api.v1_contract import WireModel

router = APIRouter(tags=["v1 authoring"])


class PipelineCreationView(WireModel):
    pipeline_type: str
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
    pipeline_path: str | None = None
    schema_path: str | None = None


class SourceKindField(WireModel):
    name: str
    label: str
    field_type: PipelineFieldType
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
    flow: Literal["csv-table", "workbooks", "page", "file-upload", "fields"]
    # Where someone goes on with it, when its package brings a page for that.
    page: str | None
    # What happens there, in a sentence or two.
    next: str | None
    provider: str | None
    fields: list[SourceKindField]


class SourceKindPage(WireModel):
    items: list[SourceKindView]


@router.get("/authoring/source-kinds", response_model=SourceKindPage)
def v1_source_kinds() -> dict[str, Any]:
    """List the kinds of source that the installed packages can load from."""
    return {"items": list_source_kinds()}


@router.post("/authoring/pipelines", response_model=PipelineCreationView)
def v1_create_pipeline(payload: CreatePipelineRequest, request: Request) -> dict[str, Any]:
    """Write the files of a new pipeline."""
    return authoring.create_pipeline(payload, request)


@router.post("/authoring/pipelines/validate", response_model=ValidationView)
def v1_validate_pipeline(payload: PathValidationRequest, request: Request) -> dict[str, Any]:
    """Check a pipeline file."""
    return authoring.validate_pipeline(payload, request)


@router.post("/authoring/schemas/validate", response_model=ValidationView)
def v1_validate_schema(payload: PathValidationRequest, request: Request) -> dict[str, Any]:
    """Check a schema file."""
    return authoring.validate_schema(payload, request)
