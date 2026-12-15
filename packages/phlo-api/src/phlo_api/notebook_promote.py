"""Turn a notebook's lakehouse SQL cell into a model of the project's transformation provider.

The provider decides what the model looks like and where it goes (dbt writes
``models/notebooks/<name>.sql`` with ``ref()``/``source()``, for example); see
``phlo.capabilities.model_promotion``. Nothing here names a provider.
"""

from __future__ import annotations

from pathlib import Path

from phlo.capabilities.model_promotion import (
    ModelPromotion,
    ModelPromotionConflict,
    ModelPromotionInvalid,
    ModelPromotionUnavailable,
    PromotedFile,
    active_model_promotion,
    write_promoted,
)

PromoteInvalid = ModelPromotionInvalid
PromoteConflict = ModelPromotionConflict
PromoteUnavailable = ModelPromotionUnavailable


def promotion(project: Path) -> ModelPromotion:
    """Return the project's model promotion, or raise when its provider has none."""
    found = active_model_promotion(project)
    if found is None:
        raise PromoteUnavailable(
            "The project's transformation provider cannot take notebook models. "
            "Select one that can with PHLO_TRANSFORMATION_PROVIDER."
        )
    return found


def plan(
    project: Path,
    *,
    notebook: str,
    cell_name: str | None,
    sql: str,
    model: str,
    catalog: str,
    dialect: str,
) -> tuple[ModelPromotion, list[PromotedFile]]:
    """Return the provider and the files promoting ``sql`` would write."""
    found = promotion(project)
    files = found.plan(
        project,
        notebook=notebook,
        cell_name=cell_name,
        sql=sql,
        model=model,
        catalog=catalog,
        dialect=dialect,
    )
    return found, files


def apply(project: Path, found: ModelPromotion, files: list[PromotedFile]) -> None:
    """Write the planned files, refusing to replace any that exist."""
    write_promoted(project, found.directory, files)


__all__ = [
    "PromoteConflict",
    "PromoteInvalid",
    "PromoteUnavailable",
    "PromotedFile",
    "apply",
    "plan",
    "promotion",
]
