"""Turn a query into a transformation model of the project's provider.

Observatory can make a model of a query, from the Query page or a notebook. What
a model looks like (dbt SQL with ``ref()``, a Phlo Transform model, ...) and
where it lives is the transformation provider's business, so core only defines
the contract: a provider returns a :class:`ModelPromotion` from
``TransformationProviderPlugin.get_model_promotion()``. The API asks the
project's active provider for it, and keeps the planned files as a change
(:mod:`phlo.changes`) until someone puts it live.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable

from phlo.config.transformation import active_transformation_provider
from phlo.installed_packages import entry_points

TRANSFORMATION_PROVIDER_GROUP = "phlo.plugins.transformation_providers"


class ModelPromotionInvalid(ValueError):
    """The SQL or model name cannot become a model."""


class ModelPromotionConflict(RuntimeError):
    """A model with that name already exists."""


class ModelPromotionUnavailable(RuntimeError):
    """The project's transformation provider cannot take promoted models."""


@dataclass(frozen=True)
class PromotedFile:
    """One file a promotion writes, relative to the project root."""

    path: str
    content: str
    exists: bool


@runtime_checkable
class ModelPromotion(Protocol):
    """How one transformation provider turns a query into a model."""

    @property
    def label(self) -> str:
        """What picks the model up, as people know it (for example ``dbt``)."""
        ...

    @property
    def notes(self) -> str:
        """One or two sentences on how the query is rewritten, shown before writing."""
        ...

    def plan(
        self,
        project: Path,
        *,
        origin: str,
        sql: str,
        model: str,
        catalog: str,
        dialect: str,
    ) -> list[PromotedFile]:
        """Return the files that would make ``sql`` a model called ``model``.

        ``origin`` says where the query comes from, for the model's description.

        Raise :class:`ModelPromotionInvalid` or :class:`ModelPromotionConflict`.
        """
        ...


def _promotions() -> dict[str, ModelPromotion]:
    found: dict[str, ModelPromotion] = {}
    for entry_point in entry_points(group=TRANSFORMATION_PROVIDER_GROUP):
        try:
            provider = entry_point.load()()
            promotion = provider.get_model_promotion()
        # reason: one broken provider must not hide another's promotion.
        except Exception:  # noqa: BLE001
            continue
        if promotion is not None:
            found[entry_point.name] = promotion
    return found


def active_model_promotion(project_root: Path) -> ModelPromotion | None:
    """Return the promotion of the project's transformation provider, if it has one.

    With a provider selected (``PHLO_TRANSFORMATION_PROVIDER`` or ``phlo
    transform use``) only that provider counts. With none selected, the single
    installed provider that supports promotion is used; when several do, the
    choice is the project's, so there is none.
    """
    promotions = _promotions()
    selected = active_transformation_provider(project_root)
    if selected is not None:
        return promotions.get(selected)
    return next(iter(promotions.values())) if len(promotions) == 1 else None


__all__ = [
    "ModelPromotion",
    "ModelPromotionConflict",
    "ModelPromotionInvalid",
    "ModelPromotionUnavailable",
    "PromotedFile",
    "active_model_promotion",
]
