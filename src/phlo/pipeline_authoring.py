"""Provider-neutral pipeline authoring helpers.

Routes pipeline creation through the resolved pipeline-authoring capability
so core never imports a specific provider; provider results are normalized
into PipelineCreateResult, and malformed results raise
PipelineAuthoringError instead of leaking provider shapes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from phlo.application.discovery import discover_capabilities
from phlo.backup import cron as cron_schedules
from phlo.capabilities.resolver import list_capabilities, resolve_capability

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path


class PipelineAuthoringError(RuntimeError):
    """Raised when a pipeline authoring provider cannot complete a request."""


class PipelineRequestError(PipelineAuthoringError):
    """Raised when the request itself is wrong; the message says what to change."""


class PipelineProviderChoiceError(PipelineRequestError):
    """Raised when no single authoring provider can be chosen; the message says how to pick one."""


@dataclass(frozen=True)
class PipelineCreateResult:
    """Normalized result returned by pipeline authoring providers."""

    pipeline_type: str
    provider: str
    domain: str
    table: str
    files: list[str]
    next_steps: list[str]
    metadata: dict[str, Any] = field(default_factory=dict)


def create_pipeline_with_provider(
    *,
    project_root: Path,
    pipeline_type: str,
    domain: str,
    table: str,
    unique_key: str,
    cron: str,
    api_base_url: str | None = None,
    fields: list[str] | None = None,
    provider: str | None = None,
    contribution_id: str | None = None,
    source_kind: str | None = None,
    values: Mapping[str, Any] | None = None,
) -> PipelineCreateResult:
    """Create a pipeline through the resolved pipeline authoring capability.

    Raises PipelineRequestError when the request is wrong (a cron that no
    orchestrator can run, a value the provider refuses), and
    PipelineAuthoringError when the provider fails or its result is malformed;
    see _resolve_pipeline_authoring for the no-provider / ambiguous-provider
    error cases.
    """
    try:
        # Empty means that the provider takes its schedule from ``values``.
        if cron:
            cron_schedules.parse(cron)
    except cron_schedules.CronError as exc:
        raise PipelineRequestError(str(exc)) from exc
    resolution = _resolve_pipeline_authoring(provider)
    request = {
        "pipeline_type": pipeline_type,
        "domain": domain,
        "table": table,
        "unique_key": unique_key,
        "cron": cron,
        "api_base_url": api_base_url,
        "fields": list(fields or []),
        "provider": provider,
        "contribution_id": contribution_id,
        "source_kind": source_kind,
        "values": dict(values or {}),
    }
    # FileExistsError (target already exists) and PipelineAuthoringError pass
    # through unchanged; any other provider failure is wrapped so callers only
    # need to handle those two types.
    try:
        raw_result = resolution.provider.create_pipeline(
            project_root=project_root.resolve(),
            request=request,
        )
    except (FileExistsError, PipelineAuthoringError):
        raise
    except ValueError as exc:
        raise PipelineRequestError(str(exc)) from exc
    except Exception as exc:
        raise PipelineAuthoringError(str(exc)) from exc
    return _normalize_create_result(raw_result, provider=resolution.name)


def _resolve_pipeline_authoring(provider: str | None) -> Any:
    discover_capabilities()
    resolution = resolve_capability("pipeline_authoring", provider)
    if resolution is not None:
        return resolution

    available = list_capabilities("pipeline_authoring")
    if provider:
        raise PipelineProviderChoiceError(
            f"Pipeline authoring provider {provider!r} is not available. "
            f"Available providers: {', '.join(available) or 'none'}."
        )
    if not available:
        raise PipelineProviderChoiceError(
            'No installed package can write pipelines. Install an ingestion package such as "phlo-dlt" or "phlo-sling".'
        )
    raise PipelineProviderChoiceError(
        "Several packages can write pipelines. "
        f"Choose one with --provider or configure phlo_default_capabilities.pipeline_authoring. "
        f"Available providers: {', '.join(available)}."
    )


def _normalize_create_result(result: Mapping[str, Any], *, provider: str) -> PipelineCreateResult:
    try:
        return PipelineCreateResult(
            pipeline_type=str(result.get("pipeline_type") or "ingestion"),
            provider=str(result.get("provider") or provider),
            domain=str(result["domain"]),
            table=str(result["table"]),
            files=[str(item) for item in result.get("files", [])],
            next_steps=[str(item) for item in result.get("next_steps", [])],
            metadata=dict(result.get("metadata") or {}),
        )
    except KeyError as exc:
        raise PipelineAuthoringError(
            f"Pipeline authoring provider returned no {exc.args[0]!r}."
        ) from exc
