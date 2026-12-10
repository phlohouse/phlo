"""Add a Fivetran connection from the Observatory Sources page or `phlo create-workflow`.

The contribution describes the form; the authoring provider writes one
workflow module that declares the connection with ``phlo.ingest.fivetran``.
Values come from people, so they are written as Python literals and never
spliced into code. When the project's Fivetran secrets are set, the tables the
connection lands are read from Fivetran and written into the module, so the
asset's lineage names them before the first sync.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from phlo.capabilities import (
    WorkflowContributionMode,
    WorkflowWizardContribution,
    WorkflowWizardField,
)
from phlo.capabilities.specs import WorkflowAuthoringSpec
from phlo.logging import get_logger

from phlo_fivetran.decorator import (
    DEFAULT_API_KEY,
    DEFAULT_API_SECRET,
    NAME_PATTERN,
    SCHEDULES,
    TABLE_PATTERN,
)

logger = get_logger(__name__)

CONTRIBUTION_ID = "fivetran.source"
_DOMAIN = re.compile(r"^[a-z][a-z0-9_]*$")
_CONNECTION_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
# Fivetran keeps each table's key; the form names it because every source form must.
_KEY_OPTION = "fivetran_primary_key"


def get_workflow_wizard_contributions() -> list[WorkflowWizardContribution]:
    """Return the Sources page form for a Fivetran connection."""
    return [
        WorkflowWizardContribution(
            id=CONTRIBUTION_ID,
            package="phlo-fivetran",
            stage="source",
            label="Fivetran",
            description=(
                "Run or record syncs of a connection you set up in Fivetran, with lineage "
                "to the tables it lands."
            ),
            required_capabilities=[],
            fields=[
                WorkflowWizardField(
                    name="domain",
                    label="Domain",
                    required=True,
                    description="Folder under workflows/ingestion for the new source.",
                ),
                WorkflowWizardField(
                    name="table_name",
                    label="Source name",
                    required=True,
                    description="The asset is fivetran_<name>.",
                ),
                WorkflowWizardField(
                    name="connection_id",
                    label="Connection id",
                    required=True,
                    description=(
                        "From the connection's Setup tab in Fivetran, or phlo fivetran connections."
                    ),
                ),
                WorkflowWizardField(
                    name="tables",
                    label="Tables",
                    field_type="textarea",
                    description=(
                        "Landed tables as schema.table, one per line. Empty reads them from "
                        "Fivetran when FIVETRAN_API_KEY and FIVETRAN_API_SECRET are set."
                    ),
                ),
                WorkflowWizardField(
                    name="schedule_owner",
                    label="Who starts syncs",
                    field_type="select",
                    required=True,
                    default="phlo",
                    options=list(SCHEDULES),
                    description=(
                        "phlo: phlo starts each sync. fivetran: Fivetran keeps its schedule "
                        "and phlo records each sync it finishes."
                    ),
                ),
                WorkflowWizardField(
                    name="schedule",
                    label="Schedule",
                    description="Optional cron schedule when phlo starts syncs.",
                ),
                WorkflowWizardField(
                    name="unique_key",
                    label="Row key",
                    field_type="select",
                    required=True,
                    default=_KEY_OPTION,
                    options=[_KEY_OPTION],
                    description="Fivetran keeps each table's primary key.",
                ),
            ],
            modes={WorkflowContributionMode.APPLY},
            metadata={"generator": "phlo-fivetran workflow authoring"},
        )
    ]


def get_workflow_authoring_providers() -> list[WorkflowAuthoringSpec]:
    """Return the provider that writes Fivetran sources."""
    return [
        WorkflowAuthoringSpec(
            name="fivetran",
            provider=FivetranWorkflowAuthoringProvider(),
            metadata={"contribution_id": CONTRIBUTION_ID},
        )
    ]


def _tables(text: str) -> list[str]:
    tables = [item.strip() for item in re.split(r"[\n,]", text) if item.strip()]
    bad = [table for table in tables if not TABLE_PATTERN.match(table)]
    if bad:
        raise ValueError(f"Tables must be schema.table, not {', '.join(bad)}.")
    return list(dict.fromkeys(tables))


def discover_tables(project_root: Path, connection_id: str) -> tuple[list[str], str | None]:
    """Return the connection's enabled tables, or none and why they could not be read."""
    from phlo_fivetran.client import FivetranClient
    from phlo_fivetran.secrets import SecretLookup

    lookup = SecretLookup(project_root)
    try:
        client = FivetranClient(
            lookup.resolve(DEFAULT_API_KEY, what="Fivetran api_key"),
            lookup.resolve(DEFAULT_API_SECRET, what="Fivetran api_secret"),
        )
        return client.enabled_tables(connection_id), None
    except Exception as exc:  # noqa: BLE001 - discovery is a convenience; the run checks again
        logger.info("fivetran_table_discovery_skipped", reason=str(exc))
        return [], str(exc).splitlines()[0].split(": ", 1)[-1]


def _missing_secrets(project_root: Path) -> list[str]:
    """Return the default Fivetran secrets that are not set for this project."""
    from phlo_fivetran.secrets import SecretLookup, reference_name

    lookup = SecretLookup(project_root)
    missing = []
    for reference in (DEFAULT_API_KEY, DEFAULT_API_SECRET):
        name = reference_name(reference)
        try:
            if name and lookup.get(name) is None:
                missing.append(name)
        except Exception:  # noqa: BLE001 - an unreadable store counts as unset
            missing.append(str(name))
    return missing


class FivetranWorkflowAuthoringProvider:
    """Write a workflow module that declares one Fivetran connection."""

    def create_workflow(self, *, project_root: Path, request: Mapping[str, Any]) -> dict[str, Any]:
        """Write ``workflows/ingestion/<domain>/<name>_fivetran.py`` and return it.

        Raises: ValueError for missing or invalid values or another
        contribution; FileExistsError when the module already exists.
        """
        if request.get("contribution_id") not in {None, "", CONTRIBUTION_ID}:
            raise ValueError(f"phlo-fivetran cannot author {request.get('contribution_id')!r}")
        values = dict(request.get("values") or {})
        domain = str(values.get("domain") or request.get("domain") or "").strip()
        name = str(values.get("table_name") or request.get("table") or "").strip()
        connection_id = str(values.get("connection_id") or "").strip()
        schedule = str(values.get("schedule_owner") or "phlo").strip()
        cron = str(values.get("schedule") or "").strip()
        if not _DOMAIN.match(domain):
            raise ValueError("Domain must be lower case letters, digits and underscores.")
        if not NAME_PATTERN.match(name):
            raise ValueError(
                "Source name must start with a letter and use lower case letters, digits "
                "and underscores (at most 63)."
            )
        if not _CONNECTION_ID.match(connection_id):
            raise ValueError("Connection id must be the id from the connection's Setup tab.")
        if schedule not in SCHEDULES:
            raise ValueError("Who starts syncs must be phlo or fivetran.")
        if schedule == "fivetran" and cron:
            raise ValueError("A schedule only applies when phlo starts syncs.")
        tables = _tables(str(values.get("tables") or ""))
        discovery_problem = None
        if not tables:
            tables, discovery_problem = discover_tables(project_root, connection_id)

        path = project_root / "workflows" / "ingestion" / domain / f"{name}_fivetran.py"
        if path.exists():
            raise FileExistsError(f"Files already exist:\n  - {path}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_render(name, connection_id, tables, schedule, cron), encoding="utf-8")
        module = str(path.relative_to(project_root))
        next_steps = [f"Review workflow: {module}"]
        missing = _missing_secrets(project_root)
        if missing:
            next_steps.append(
                "Set secrets: " + " and ".join(f"phlo secrets set {name}" for name in missing)
            )
        if discovery_problem:
            next_steps.append(
                f"Tables were not read from Fivetran ({discovery_problem}); each sync "
                f"records them, or list them with phlo fivetran tables {connection_id}"
            )
        next_steps += [
            "Restart active services if needed: phlo services restart",
            f"Materialize: phlo materialize --select fivetran_{name}",
        ]
        return {
            "workflow_type": "ingestion",
            "provider": "fivetran",
            "domain": domain,
            "table": name,
            "files": [module],
            "next_steps": next_steps,
            # The workflow file is checked by phlo's shared workflow validation.
            "metadata": {"validate": {"workflows": [module]}},
        }


def _render(name: str, connection_id: str, tables: list[str], schedule: str, cron: str) -> str:
    arguments = [f"    {connection_id!r},"]
    if tables:
        arguments.append("    tables=[")
        arguments.extend(f"        {table!r}," for table in tables)
        arguments.append("    ],")
    if schedule != "phlo":
        arguments.append(f"    schedule={schedule!r},")
    if cron:
        arguments.append(f"    cron={cron!r},")
    body = "\n".join(arguments)
    return f'''"""Fivetran connection {name}: synced and recorded by phlo-fivetran."""

import phlo


@phlo.ingest.fivetran(
{body}
)
def {name}():
    """Tables landed by Fivetran connection {connection_id}."""
'''
