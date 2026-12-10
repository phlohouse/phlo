"""Sling's own checks for ingestion workflow files.

Shared validation (``phlo.workflow_validation``) imports the workflow file
and checks what every provider has in common; these are the checks only
Sling can make about its replication functions.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from typing import Any

from phlo.plugins.base import IngestionWorkflow, WorkflowFinding


def check_sling_workflow(workflow: IngestionWorkflow) -> list[WorkflowFinding]:
    """Check the Sling replications a workflow file defines."""
    findings: list[WorkflowFinding] = []
    for name, func, config in _sling_functions(workflow.module):
        key = config.asset_key
        if not _accepts_runtime_context(func):
            findings.append(
                WorkflowFinding(
                    "error",
                    f"{name} must accept one argument: Sling calls it with the "
                    "run context so it can return overrides (or None).",
                    key,
                )
            )
    return findings


def _sling_functions(module: Any) -> list[tuple[str, Callable[..., Any], Any]]:
    """Functions in the module that a Sling replication decorator registered."""
    return [
        (name, value, config)
        for name, value in vars(module).items()
        if callable(value)
        and (config := getattr(value, "_phlo_replication_config", None)) is not None
    ]


def _accepts_runtime_context(func: Callable[..., Any]) -> bool:
    try:
        inspect.signature(func).bind(object())
    except (TypeError, ValueError):
        return False
    return True
