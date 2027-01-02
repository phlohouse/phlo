"""What the columns of the project's models are made from, whichever tool builds them.

Each transformation provider gives the SQL of its models
(:meth:`~phlo.plugins.base.transformation_provider.TransformationProviderPlugin.get_model_queries`),
and :mod:`phlo.column_origins` reads it.
"""

from __future__ import annotations

import operator
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from phlo.capabilities.model_promotion import TRANSFORMATION_PROVIDER_GROUP
from phlo.column_origins import CannotFollow, Made, ModelQuery, made_from
from phlo.config.transformation import active_transformation_provider
from phlo.exceptions import PhloConfigError
from phlo.installed_packages import entry_points
from phlo.logging import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class ModelColumns:
    """One model, and what its columns are made from."""

    table: str
    reads: tuple[str, ...]
    # ``None`` when its SQL cannot be followed; ``why`` then says what is in the way.
    made: Made | None
    why: str | None = None
    # False when it is only a part of the SQL of other models.
    built: bool = True


@dataclass(frozen=True, eq=False)
class ProjectModels:
    """Every model of a project by its table. Equal only to itself, to cache by."""

    models: Mapping[str, ModelColumns]


_read: dict[Path, tuple[list[tuple[ModelQuery, ...]], ProjectModels]] = {}


def project_models(root: Path) -> ProjectModels:
    """The models of the project as they are now; the same object while none changes.

    Raises what a provider raises that cannot list its models.
    """
    queries = _queries(root)
    known, models = _read.get(root, ([], None))
    same = len(known) == len(queries) and all(map(operator.is_, known, queries))
    if models is not None and same:
        return models
    models = ProjectModels(
        {query.table: followed(query) for several in queries for query in several}
    )
    _read[root] = (queries, models)
    return models


def _queries(root: Path) -> list[tuple[ModelQuery, ...]]:
    selected = active_transformation_provider(root)
    found = []
    providers = sorted(entry_points(group=TRANSFORMATION_PROVIDER_GROUP), key=lambda one: one.name)
    if selected is not None and all(one.name != selected for one in providers):
        raise PhloConfigError(
            f"This project's models are built with {selected}, which is not installed here"
        )
    for entry_point in providers:
        try:
            found.append(entry_point.load()().get_model_queries(root))
        except Exception:
            # Tables that a tool built before the project chose another can still be there.
            if selected in (None, entry_point.name):
                raise
            logger.warning("model_queries_unknown", provider=entry_point.name, exc_info=True)
    return found


def followed(query: ModelQuery) -> ModelColumns:
    """``query`` with what its columns are made from, or why that cannot be told."""
    made, why = None, None
    try:
        made = made_from(query)
    except CannotFollow as exc:
        why = str(exc)
    return ModelColumns(query.table, query.reads, made, why, query.built)
