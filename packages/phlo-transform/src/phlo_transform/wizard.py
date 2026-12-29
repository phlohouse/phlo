"""Pipeline wizard contribution: scaffold a Phlo Transform model for a new source.

The Observatory pipeline wizard offers this as a transform stage. Its scaffold
writes a cleaned model over the ingested table (one row per key, the newest
load kept when the source has a load timestamp) and two workspace tests on the
key, in the domain's ``transform/`` and ``checks/``.
"""

from __future__ import annotations

import re

from phlo.capabilities import (
    PipelineContributionMode,
    PipelineFilePreview,
    PipelineScaffold,
    PipelineScaffoldContext,
    PipelineWizardContribution,
    PipelineWizardField,
)
from phlo.project_layout import CHECKS, TRANSFORM, part_of

CONTRIBUTION_ID = "phlo-transform.model"
_IDENTIFIER = re.compile(r"[^a-z0-9_]+")


def _slug(value: str) -> str:
    slug = _IDENTIFIER.sub("_", value.strip().lower()).rstrip("_")
    return slug or "model"


def _relation(value: str) -> str:
    parts = [_slug(part) for part in value.split(".") if part.strip()]
    return ".".join(parts) or "raw.source"


def scaffold(context: PipelineScaffoldContext) -> PipelineScaffold:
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
    checks = part_of(context.domain, CHECKS)
    return PipelineScaffold(
        files=[
            PipelineFilePreview(
                path=(part_of(context.domain, TRANSFORM) / schema / f"{model}.sql").as_posix(),
                content=body,
            ),
            PipelineFilePreview(
                path=(checks / f"{model}_{key}_not_null.sql").as_posix(),
                content=f"select * from {relation} where {key} is null\n",
            ),
            PipelineFilePreview(
                path=(checks / f"{model}_{key}_unique.sql").as_posix(),
                content=(
                    f"select {key} from {relation} where {key} is not null "
                    f"group by {key} having count(*) > 1\n"
                ),
            ),
        ],
        planned_models=[relation],
    )


def get_pipeline_wizard_contributions() -> list[PipelineWizardContribution]:
    """Return the transform stage phlo-transform adds to the pipeline wizard."""

    return [
        PipelineWizardContribution(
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
                PipelineWizardField(
                    name="model_name",
                    label="Model name",
                    description="Defaults to <table>_clean.",
                ),
                PipelineWizardField(
                    name="schema",
                    label="Schema",
                    default="staging",
                    description="Schema the model is built in.",
                ),
                PipelineWizardField(
                    name="source_relation",
                    label="Source table",
                    description="Defaults to raw.<table>, where ingestion lands it.",
                ),
                PipelineWizardField(
                    name="unique_key",
                    label="Key column",
                    description="Defaults to the pipeline's unique key.",
                ),
                PipelineWizardField(
                    name="order_by",
                    label="Newest row by",
                    description=(
                        "A load timestamp column. With it, the newest row per key is kept; "
                        "without it, duplicate rows are removed."
                    ),
                ),
            ],
            modes={PipelineContributionMode.PROPOSAL, PipelineContributionMode.APPLY},
            metadata={"generator": "phlo-transform pipeline wizard model scaffold"},
            scaffold=scaffold,
        )
    ]


__all__ = ["CONTRIBUTION_ID", "get_pipeline_wizard_contributions", "scaffold"]
