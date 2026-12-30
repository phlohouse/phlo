"""phlo-files' own checks for ingestion pipeline files.

Shared validation (``phlo.pipeline_validation``) imports the pipeline file
and checks what every provider has in common; these are the checks only
phlo-files can make about a ``@phlo.ingest.files`` source. They are warnings:
a missing folder or secret can be fixed after the files are written, and the
first run fails with the same message if it is not.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.exceptions import PhloConfigError
from phlo.plugins.base import IngestionPipeline, PipelineFinding

from phlo_files.locations import _local_path, scheme_of
from phlo_files.secrets import SecretLookup, references
from phlo_files.source import FilesSource

if TYPE_CHECKING:
    from collections.abc import Iterable


def check_files_pipeline(pipeline: IngestionPipeline) -> list[PipelineFinding]:
    """Check the files sources a pipeline file declares."""
    root = _project_root(pipeline.path)
    findings: list[PipelineFinding] = []
    for source in _files_sources(pipeline.module):
        config = source.config
        key = f"files_{config.name}"
        missing = _missing_secrets(_secret_names(config), SecretLookup(root))
        if missing:
            findings.append(
                PipelineFinding(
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
                    PipelineFinding(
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
    if "domains" in parts[1:]:
        return Path(*parts[: parts.index("domains", 1)])
    return path.resolve().parent
