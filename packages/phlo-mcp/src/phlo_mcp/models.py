"""Typed MCP response models for Phlo tool contracts.

ToolContract describes one registered tool, including the scope that it requires.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class ToolContract(BaseModel):
    """Self-introspection record for one registered MCP tool."""

    name: str
    description: str | None = None
    input_schema: dict[str, Any] | None = None
    output_schema: dict[str, Any] | None = None
    required_scope: str | None = None
