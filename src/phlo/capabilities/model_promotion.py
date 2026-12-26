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

from collections.abc import Mapping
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

    def prepare(self, project: Path) -> None:
        """Give the project what its first model needs, such as an empty models project.

        Called once a planned model is about to be kept. Does nothing when it is all
        there, and raises :class:`ModelPromotionInvalid` when the project cannot take one.
        """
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
        about: str = "",
        columns: Mapping[str, str] | None = None,
    ) -> list[PromotedFile]:
        """Return the files that would make ``sql`` a model called ``model``.

        ``origin`` says where the query comes from, and ``about`` what the table
        is for, for the model's description. ``columns`` describes its columns.

        Raise :class:`ModelPromotionInvalid` or :class:`ModelPromotionConflict`.
        """
        ...


def _promotions(project_root: Path) -> dict[str, tuple[ModelPromotion, bool]]:
    """Each provider's promotion, and whether the project has models of that provider."""
    found: dict[str, tuple[ModelPromotion, bool]] = {}
    for entry_point in entry_points(group=TRANSFORMATION_PROVIDER_GROUP):
        try:
            provider = entry_point.load()()
            promotion = provider.get_model_promotion()
            used = any(folder.is_dir() for folder in provider.get_model_folders(project_root))
        # reason: one broken provider must not hide another's promotion.
        except Exception:  # noqa: BLE001
            continue
        if promotion is not None:
            found[entry_point.name] = (promotion, used)
    return found


def active_model_promotion(project_root: Path) -> ModelPromotion | None:
    """Return the promotion of the project's transformation provider, if it has one.

    With a provider selected (``PHLO_TRANSFORMATION_PROVIDER`` or ``phlo
    transform use``) only that provider counts. With none selected, the only
    installed provider that supports promotion is used, or the only one the
    project has models of. Otherwise the choice is the project's, so there is none.
    """
    promotions = _promotions(project_root)
    selected = active_transformation_provider(project_root)
    if selected is not None:
        return promotions[selected][0] if selected in promotions else None
    candidates = [item for item in promotions.values() if item[1]] or list(promotions.values())
    return candidates[0][0] if len(candidates) == 1 else None


__all__ = [
    "ModelPromotion",
    "ModelPromotionConflict",
    "ModelPromotionInvalid",
    "ModelPromotionUnavailable",
    "PromotedFile",
    "active_model_promotion",
]
