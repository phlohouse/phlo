"""Typed MCP response models for Phlo tool contracts.

Tools answer through ToolEnvelope, which reports failures as a structured
ErrorPayload instead of raw HTTP exceptions. ToolContract and PromptContract back tool
self-introspection, including the scope a tool requires.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class ErrorPayload(BaseModel):
    """Structured tool error payload returned instead of raw HTTP exceptions."""

    code: str
    message: str
    hint: str | None = None
    docs_url: str | None = None
    retryable: bool = False


class ToolEnvelope(BaseModel):
    """Common MCP response envelope for API-backed tools."""

    api_base_url: str | None = None
    payload: Any = None
    error: ErrorPayload | None = None


class ToolContract(BaseModel):
    """Self-introspection record for one registered MCP tool."""

    name: str
    description: str | None = None
    input_schema: dict[str, Any] | None = None
    output_schema: dict[str, Any] | None = None
    required_scope: str | None = None


class PromptContract(BaseModel):
    """Self-introspection record for one registered MCP prompt."""

    name: str
    description: str | None = None
