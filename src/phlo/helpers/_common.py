"""Shared primitives for the public lakehouse helper layer.

Provides sensitive-key redaction, strict mapping validation, best-effort
integer coercion, and the compact OperationSummary result payload reused by
the other helper modules.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from phlo.capabilities.resolver import ResolutionResult, list_capabilities, resolve_capability
from phlo.config.env import resolve_project_root
from phlo.exceptions import SENSITIVE_KEYWORDS as SENSITIVE_KEYWORDS
from phlo.exceptions import PhloConfigError, is_sensitive_key


def active_capability(
    capability_type: str, name: str | None = None, *, runtime: Any = None
) -> ResolutionResult | None:
    """Resolve the project's provider for a job, also in a script of its own.

    A run has registered the providers before it calls an asset. A script or a
    notebook that only imports the helpers has not, so in a project folder the
    providers are registered on the first call that finds none.
    """
    resolution = resolve_capability(capability_type, name, runtime=runtime)
    if (
        resolution is None
        and not list_capabilities(capability_type)
        and (resolve_project_root() / "phlo.yaml").is_file()
    ):
        from phlo.application.discovery import discover_resources

        discover_resources()
        resolution = resolve_capability(capability_type, name, runtime=runtime)
    return resolution


def redact_value(value: Any, *, replacement: str = "<redacted>") -> Any:
    """Redact a scalar value while preserving empty values for diagnostics."""
    if value in (None, ""):
        return value
    return replacement


def redact_mapping(
    payload: Mapping[str, Any],
    *,
    replacement: str = "<redacted>",
) -> dict[str, Any]:
    """Deep-redact sensitive values in a mapping."""
    redacted: dict[str, Any] = {}
    for key, value in payload.items():
        if is_sensitive_key(str(key)):
            redacted[str(key)] = redact_value(value, replacement=replacement)
        elif isinstance(value, Mapping):
            redacted[str(key)] = redact_mapping(value, replacement=replacement)
        elif isinstance(value, list):
            redacted[str(key)] = [
                redact_mapping(item, replacement=replacement) if isinstance(item, Mapping) else item
                for item in value
            ]
        else:
            redacted[str(key)] = value
    return redacted


def require_mapping(value: Any, *, label: str) -> Mapping[str, Any]:
    """Return a mapping or raise a Phlo configuration error."""
    if isinstance(value, Mapping):
        return value
    raise PhloConfigError(
        message=f"{label} must be a mapping",
        suggestions=[f"Pass {label} as a dict-like object."],
    )


@dataclass(frozen=True, slots=True)
class OperationSummary:
    """Standard compact result payload for helper operations."""

    status: str
    rows_inserted: int = 0
    rows_deleted: int = 0
    rows_updated: int = 0
    files_written: int = 0
    bytes_written: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_metadata(self) -> dict[str, Any]:
        """Serialize the summary for MaterializeResult or telemetry metadata."""
        return {
            "status": self.status,
            "rows_inserted": self.rows_inserted,
            "rows_deleted": self.rows_deleted,
            "rows_updated": self.rows_updated,
            "files_written": self.files_written,
            "bytes_written": self.bytes_written,
            **self.metadata,
        }


def coerce_int(value: Any, *, default: int = 0) -> int:
    """Coerce a best-effort integer from backend result payloads."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return default
