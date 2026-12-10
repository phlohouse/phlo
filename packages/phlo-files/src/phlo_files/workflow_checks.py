"""phlo-files' own checks for ingestion workflow files.

Shared validation (``phlo.workflow_validation``) imports the workflow file
and checks what every provider has in common; these are the checks only
phlo-files can make about a ``@phlo.ingest.files`` source. They are warnings:
a missing folder or secret can be fixed after the files are written, and the
first run fails with the same message if it is not.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

from phlo.exceptions import PhloConfigError
from phlo.plugins.base import IngestionWorkflow, WorkflowFinding

from phlo_files.locations import _local_path, scheme_of
from phlo_files.secrets import SecretLookup, references
from phlo_files.source import FilesSource


def check_files_workflow(workflow: IngestionWorkflow) -> list[WorkflowFinding]:
    """Check the files sources a workflow file declares."""
    root = _project_root(workflow.path)
    findings: list[WorkflowFinding] = []
    for source in _files_sources(workflow.module):
        config = source.config
        key = f"files_{config.name}"
        missing = _missing_secrets(_secret_names(config), SecretLookup(root))
        if missing:
            findings.append(
                WorkflowFinding(
                    "warning",
                    f"{', '.join(missing)} is not set. Set it with `phlo secrets set "
                    f"{missing[0]}` before the first run.",
                    key,
                )
            )
        elif scheme_of(config.location) == "file":
            folder = _local_path(config.location, root)
            if not folder.is_dir():
                findings.append(
                    WorkflowFinding(
                        "warning",
                        f"The folder {config.location} does not exist yet; nothing is "
                        "catalogued until it does.",
                        key,
                    )
                )
    return findings


def _files_sources(module: Any) -> list[FilesSource]:
    return [
        source
        for value in vars(module).values()
        if callable(value)
        and isinstance(source := getattr(value, "_phlo_files_source", None), FilesSource)
    ]


def _secret_names(config: Any) -> list[str]:
    values = [config.location]
    for mapping in (config.credentials or {}, config.options or {}):
        values.extend(value for value in mapping.values() if isinstance(value, str))
    return sorted({name for value in values for name in references(value)})


def _missing_secrets(names: Iterable[str], lookup: SecretLookup) -> list[str]:
    missing = []
    for name in names:
        try:
            if lookup.get(name) is None:
                missing.append(name)
        except PhloConfigError:
            missing.append(name)
    return missing


def _project_root(path: Path) -> Path:
    parts = path.resolve().parts
    if "workflows" in parts[1:]:
        return Path(*parts[: parts.index("workflows", 1)])
    return path.resolve().parent
