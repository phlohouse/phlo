"""Add a files source from the Observatory Sources page or `phlo pipeline create`.

The contribution describes the form; the authoring provider writes one
pipeline module that declares the source with ``phlo.ingest.files``. Values
come from people, so they are written as Python literals and never spliced
into code, and credentials must be ``${NAME}`` references to project secrets.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from phlo.capabilities import (
    PipelineContributionMode,
    PipelineWizardContribution,
    PipelineWizardField,
)
from phlo.capabilities.specs import PipelineAuthoringSpec
from phlo.project_layout import INGEST, part_of

from phlo_files.decorator import NAME_PATTERN
from phlo_files.locations import validate_location

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

CONTRIBUTION_ID = "files.source"
_REFERENCE = re.compile(r"^\$\{[A-Za-z_][A-Za-z0-9_]*\}$")
_DOMAIN = re.compile(r"^[a-z][a-z0-9_]*$")


def get_pipeline_wizard_contributions() -> list[PipelineWizardContribution]:
    """Return the Sources page form for a files source."""
    return [
        PipelineWizardContribution(
            id=CONTRIBUTION_ID,
            package="phlo-files",
            stage="source",
            label="Files",
            description=(
                "Catalogue documents, spreadsheets, emails, images and logs from a folder, "
                "object storage, SFTP or a mailbox, and extract their text and rows."
            ),
            required_capabilities=["table_store"],
            fields=[
                PipelineWizardField(
                    name="domain",
                    label="Domain",
                    required=True,
                    description="What the data is about. Its folder is domains/<domain>.",
                ),
                PipelineWizardField(
                    name="table_name",
                    label="Source name",
                    required=True,
                    description="Tables are <name>_files and <name>_file_content.",
                ),
                PipelineWizardField(
                    name="location",
                    label="Location",
                    required=True,
                    description=(
                        "A folder in the project, or an s3://, gs://, az://, sftp:// or "
                        "imaps:// address."
                    ),
                ),
                PipelineWizardField(
                    name="credentials",
                    label="Credentials",
                    field_type="textarea",
                    description=(
                        "One per line, as name=${SECRET}, for example "
                        "password=${PARTNER_SFTP_PASSWORD}. Set each secret with phlo secrets set."
                    ),
                ),
                PipelineWizardField(
                    name="include",
                    label="Include",
                    description="Comma-separated globs, such as **/*.pdf, **/*.xlsx. Empty reads every file.",
                ),
                PipelineWizardField(
                    name="unique_key",
                    label="Row key",
                    field_type="select",
                    required=True,
                    default="file_id",
                    options=["file_id"],
                    description="Files are keyed by their path in the source.",
                ),
                PipelineWizardField(
                    name="schedule",
                    label="Schedule",
                    description=(
                        "Optional cron schedule. Changes are picked up every minute without one."
                    ),
                ),
            ],
            modes={PipelineContributionMode.APPLY},
            metadata={"generator": "phlo-files pipeline authoring"},
        )
    ]


def get_pipeline_authoring_providers() -> list[PipelineAuthoringSpec]:
    """Return the provider that writes files sources."""
    return [
        PipelineAuthoringSpec(
            name="files",
            provider=FilesPipelineAuthoringProvider(),
            metadata={"contribution_id": CONTRIBUTION_ID},
        )
    ]


def _credentials(text: str) -> dict[str, str]:
    credentials: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        key, separator, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if not separator or not key:
            raise ValueError(f"Credentials line {line!r} is not name=${{SECRET}}.")
        if not _REFERENCE.match(value):
            raise ValueError(
                f"Credential {key!r} must be a secret reference such as ${{MY_SECRET}}, "
                "set with phlo secrets set; values are never written into pipeline files."
            )
        credentials[key] = value
    return credentials


class FilesPipelineAuthoringProvider:
    """Write a pipeline module that declares one files source."""

    def create_pipeline(self, *, project_root: Path, request: Mapping[str, Any]) -> dict[str, Any]:
        """Write ``domains/<domain>/ingest/<name>_files.py`` and return it.

        Raises: ValueError for missing or invalid values or another
        contribution; FileExistsError when the module already exists.
        """
        if request.get("contribution_id") not in {None, "", CONTRIBUTION_ID}:
            raise ValueError(f"phlo-files cannot author {request.get('contribution_id')!r}")
        values = dict(request.get("values") or {})
        domain = str(values.get("domain") or request.get("domain") or "").strip()
        name = str(values.get("table_name") or request.get("table") or "").strip()
        location = str(values.get("location") or "").strip()
        if not _DOMAIN.match(domain):
            raise ValueError("Domain must be lower case letters, digits and underscores.")
        if not NAME_PATTERN.match(name):
            raise ValueError(
                "Source name must start with a letter and use lower case letters, digits "
                "and underscores (at most 63)."
            )
        validate_location(location)
        credentials = _credentials(str(values.get("credentials") or ""))
        include = [
            item.strip() for item in str(values.get("include") or "").split(",") if item.strip()
        ]
        cron = str(values.get("schedule") or "").strip()

        path = project_root / part_of(domain, INGEST) / f"{name}_files.py"
        if path.exists():
            raise FileExistsError(f"Files already exist:\n  - {path}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_render(name, location, credentials, include, cron), encoding="utf-8")
        module = str(path.relative_to(project_root))
        return {
            "pipeline_type": "ingestion",
            "provider": "files",
            "domain": domain,
            "table": name,
            "files": [module],
            "next_steps": [
                f"Review pipeline: {module}",
                *(f"Set secret: phlo secrets set {value[2:-1]}" for value in credentials.values()),
                "Restart active services if needed: phlo services restart",
                f"Run: phlo run --select files_{name}+",
            ],
            # The pipeline file is checked by phlo's shared pipeline validation.
            "metadata": {"validate": {"pipelines": [module]}},
        }


def _render(
    name: str, location: str, credentials: dict[str, str], include: list[str], cron: str
) -> str:
    arguments = [f"    name={name!r},", f"    location={location!r},"]
    if credentials:
        arguments.append(f"    credentials={credentials!r},")
    if include:
        arguments.append(f"    include={include!r},")
    if cron:
        arguments.append(f"    cron={cron!r},")
    body = "\n".join(arguments)
    return f'''"""Files source {name}: catalogued and extracted by phlo-files."""

import phlo


@phlo.ingest.files(
{body}
)
def {name}():
    """Files catalogued by phlo-files."""
'''
