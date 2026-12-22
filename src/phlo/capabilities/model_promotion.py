"""Turn a notebook query into a transformation model of the project's provider.

Observatory notebooks can promote a SQL cell into a model. What a model looks
like (dbt SQL with ``ref()``, a Phlo Transform model, ...) and where it lives is
the transformation provider's business, so core only defines the contract: a
provider returns a :class:`ModelPromotion` from
``TransformationProviderPlugin.get_model_promotion()``. The API asks the
project's active provider for it and writes the planned files with
:func:`write_promoted`, which keeps them inside the provider's folder.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Protocol, runtime_checkable

from phlo.config.transformation import active_transformation_provider
from phlo.installed_packages import entry_points

TRANSFORMATION_PROVIDER_GROUP = "phlo.plugins.transformation_providers"
# `phlo services init` records the active provider's folder here so the API
# container can mount it writable; without one the API mounts an empty folder.
NOTEBOOK_MODELS_ENV = "PHLO_NOTEBOOK_MODELS_DIR"
NO_NOTEBOOK_MODELS_DIR = ".phlo/notebook-models"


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
    """How one transformation provider turns a notebook query into a model."""

    @property
    def directory(self) -> str:
        """Project-relative folder every promoted file is written to."""
        ...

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
        notebook: str,
        cell_name: str | None,
        sql: str,
        model: str,
        catalog: str,
        dialect: str,
    ) -> list[PromotedFile]:
        """Return the files that would make ``sql`` a model called ``model``.

        Raise :class:`ModelPromotionInvalid` or :class:`ModelPromotionConflict`.
        """
        ...


def check_directory(directory: str) -> str:
    """Return a provider's promotion folder if it is a plain project-relative path."""
    path = PurePosixPath(directory)
    if (
        not directory
        or path.is_absolute()
        or ".." in path.parts
        or path.as_posix() != directory
        or directory == "."
        or path.parts[0] == ".phlo"
    ):
        raise ValueError(f"model promotion folder must be a project-relative path: {directory!r}")
    return directory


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
            check_directory(promotion.directory)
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


def write_promoted(project: Path, directory: str, files: list[PromotedFile]) -> None:
    """Write planned files into the provider's folder, refusing to replace any."""
    folder = project / check_directory(directory)
    if any(item.exists or (project / item.path).exists() for item in files):
        raise ModelPromotionConflict("A model with that name already exists.")
    folder.mkdir(parents=True, exist_ok=True)
    for item in files:
        target = project / item.path
        if target.parent.resolve() != folder.resolve():
            raise ModelPromotionInvalid("Promoted models stay in the provider's notebooks folder.")
    for item in files:
        with (project / item.path).open("x", encoding="utf-8") as stream:
            stream.write(item.content)


__all__ = [
    "NOTEBOOK_MODELS_ENV",
    "NO_NOTEBOOK_MODELS_DIR",
    "ModelPromotion",
    "ModelPromotionConflict",
    "ModelPromotionInvalid",
    "ModelPromotionUnavailable",
    "PromotedFile",
    "active_model_promotion",
    "check_directory",
    "write_promoted",
]
