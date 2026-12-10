"""phlo-fivetran's own checks for ingestion workflow files.

Shared validation (``phlo.workflow_validation``) imports the workflow file
and checks what every provider has in common; this checks what only
phlo-fivetran knows: that the secrets a connection signs in with are set.
It warns rather than fails, because a secret can be set after the file is
written and the first run fails with the same message if it is not.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from phlo.exceptions import PhloConfigError
from phlo.plugins.base import IngestionWorkflow, WorkflowFinding

from phlo_fivetran.decorator import FivetranSource
from phlo_fivetran.secrets import SecretLookup


def check_fivetran_workflow(workflow: IngestionWorkflow) -> list[WorkflowFinding]:
    """Check the Fivetran connections a workflow file declares."""
    lookup = SecretLookup(_project_root(workflow.path))
    findings: list[WorkflowFinding] = []
    for source in _sources(workflow.module):
        missing = []
        for name in source.secret_names():
            try:
                if lookup.get(name) is None:
                    missing.append(name)
            except PhloConfigError:
                missing.append(name)
        if missing:
            findings.append(
                WorkflowFinding(
                    "warning",
                    f"{', '.join(missing)} is not set. Set it with `phlo secrets set "
                    f"{missing[0]}` before the first sync.",
                    source.asset_key,
                )
            )
    return findings


def _sources(module: Any) -> list[FivetranSource]:
    return [
        source
        for value in vars(module).values()
        if callable(value)
        and isinstance(source := getattr(value, "_phlo_fivetran_source", None), FivetranSource)
    ]


def _project_root(path: Path) -> Path:
    parts = path.resolve().parts
    if "workflows" in parts[1:]:
        return Path(*parts[: parts.index("workflows", 1)])
    return path.resolve().parent
