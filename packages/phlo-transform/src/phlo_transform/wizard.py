"""Workflow wizard contribution: scaffold a Phlo Transform model for a new source.

The Observatory workflow wizard offers this as a transform stage. Its scaffold
writes a cleaned model over the ingested table (one row per key, the newest
load kept when the source has a load timestamp) and two workspace tests on the
key, in the project's workspace layout (``transforms/`` and ``tests/`` beside
``phlo.toml``).
"""

from __future__ import annotations

import re

from phlo.capabilities import (
    WorkflowContributionMode,
    WorkflowFilePreview,
    WorkflowScaffold,
    WorkflowScaffoldContext,
    WorkflowWizardContribution,
    WorkflowWizardField,
)

CONTRIBUTION_ID = "phlo-transform.model"
_IDENTIFIER = re.compile(r"[^a-z0-9_]+")


def _slug(value: str) -> str:
    slug = _IDENTIFIER.sub("_", value.strip().lower()).rstrip("_")
    return slug or "model"


def _relation(value: str) -> str:
    parts = [_slug(part) for part in value.split(".") if part.strip()]
    return ".".join(parts) or "raw.source"


def scaffold(context: WorkflowScaffoldContext) -> WorkflowScaffold:
    """Write the cleaned model and its key tests for one ingested table."""

    values = context.values
    table = _slug(context.table_name)
    schema = _slug(str(values.get("schema") or "staging"))
    model = _slug(str(values.get("model_name") or f"{table}_clean"))
    source = _relation(str(values.get("source_relation") or f"raw.{table}"))
    key = _slug(str(values.get("unique_key") or context.unique_key or "id"))
    order_by = str(values.get("order_by") or "").strip()
    columns = [_slug(name) for name in context.fields if name.strip()] or ["*"]
    projection = ",\n    ".join(columns)
    if order_by:
        order = _slug(order_by)
        body = (
            f"select\n    {projection}\nfrom (\n"
            f"    select *, row_number() over (partition by {key} order by {order} desc) as _phlo_row\n"
            f"    from {source}\n) as ranked\nwhere _phlo_row = 1\n"
        )
    else:
        body = f"select distinct\n    {projection}\nfrom {source}\n"
    relation = f"{schema}.{model}"
    return WorkflowScaffold(
        files=[
            WorkflowFilePreview(path=f"transforms/{schema}/{model}.sql", content=body),
            WorkflowFilePreview(
                path=f"tests/{model}_{key}_not_null.sql",
                content=f"select * from {relation} where {key} is null\n",
            ),
            WorkflowFilePreview(
                path=f"tests/{model}_{key}_unique.sql",
                content=(
                    f"select {key} from {relation} where {key} is not null "
                    f"group by {key} having count(*) > 1\n"
                ),
            ),
        ],
        planned_models=[relation],
    )


def get_workflow_wizard_contributions() -> list[WorkflowWizardContribution]:
    """Return the transform stage phlo-transform adds to the workflow wizard."""

    return [
        WorkflowWizardContribution(
            id=CONTRIBUTION_ID,
            package="phlo-transform",
            stage="transform",
            label="Phlo Transform model",
            description=(
                "A cleaned model over the ingested table, one row per key, with not-null "
                "and unique tests on the key."
            ),
            required_capabilities=["query_engine"],
            fields=[
                WorkflowWizardField(
                    name="model_name",
                    label="Model name",
                    description="Defaults to <table>_clean.",
                ),
                WorkflowWizardField(
                    name="schema",
                    label="Schema",
                    default="staging",
                    description="Schema the model is built in.",
                ),
                WorkflowWizardField(
                    name="source_relation",
                    label="Source table",
                    description="Defaults to raw.<table>, where ingestion lands it.",
                ),
                WorkflowWizardField(
                    name="unique_key",
                    label="Key column",
                    description="Defaults to the workflow's unique key.",
                ),
                WorkflowWizardField(
                    name="order_by",
                    label="Newest row by",
                    description=(
                        "A load timestamp column. With it, the newest row per key is kept; "
                        "without it, duplicate rows are removed."
                    ),
                ),
            ],
            modes={WorkflowContributionMode.PROPOSAL, WorkflowContributionMode.APPLY},
            metadata={"generator": "phlo-transform workflow wizard model scaffold"},
            scaffold=scaffold,
        )
    ]


__all__ = ["CONTRIBUTION_ID", "get_workflow_wizard_contributions", "scaffold"]
