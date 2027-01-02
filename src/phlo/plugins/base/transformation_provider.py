"""Transformation provider plugin classes.

TransformationProviderPlugin is the abstract contract core uses to talk to
transformation backends (dbt and similar) without importing them: only
metadata and the asset retriever are required; CLI, compiler, and manifest
hooks default to None. Concrete providers keep their imports lazy inside
methods so the base class stays dependency-free.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.plugins.base.plugin import Plugin, PluginMetadata

if TYPE_CHECKING:
    from phlo.column_origins import ModelQuery
    from phlo.description_files import PlannedFile, WordsFor


@dataclass(frozen=True, slots=True)
class BuiltView:
    """One view the provider tried to create; ``error`` says why it could not."""

    name: str
    error: str | None = None


ViewBuilder = Callable[[], list[BuiltView]]


class TransformationProviderPlugin(Plugin, ABC):
    """Base class for transformation provider plugins.

    Transformation provider plugins supply the core transformation primitives:
    - The @phlo_transformation decorator (or similar)
    - Asset spec generation from transformation models
    - CLI integration for running transformations
    - Compilation and manifest capabilities

    Example:
        ```python
        from phlo.plugins.base import TransformationProviderPlugin, PluginMetadata

        class DbtTransformationProvider(TransformationProviderPlugin):
            @property
            def metadata(self) -> PluginMetadata:
                return PluginMetadata(
                    name="dbt",
                    version="0.1.0",
                    description="dbt-based transformation provider",
                )

            def get_asset_retriever(self) -> Callable[[], list[Any]]:
                from phlo_dbt.assets import build_dbt_asset_specs
                return build_dbt_asset_specs

            def get_cli_plugin(self) -> Any:
                from phlo_dbt.cli_plugin import DbtCliPlugin
                return DbtCliPlugin
        ```

    """

    @property
    @abstractmethod
    def metadata(self) -> PluginMetadata:
        """Return plugin metadata."""

    @abstractmethod
    def get_asset_retriever(self) -> Callable[[], list[Any]]:
        """Return a function to retrieve transformation asset specs.

        Example:
            ```python
            def get_asset_retriever(self) -> Callable[[], list[Any]]:
                from phlo_dbt.assets import build_dbt_asset_specs
                return build_dbt_asset_specs
            ```
        """

    def get_cli_plugin(self) -> Any | None:
        """Return a CLI plugin class for transformation commands, or None if not available."""
        return None

    def get_compiler(self) -> Any | None:
        """Return a compiler function for the transformation, or None if not available."""
        return None

    def get_manifest_loader(self) -> Any | None:
        """Return a manifest loader function, or None if not available."""
        return None

    def get_view_builder(self) -> ViewBuilder | None:
        """Return how to create the project's views without a run of its assets, or None.

        Views do not move between table stores, so ``phlo migrate stack`` calls
        it on the new stack. It creates every model that is a view, in
        dependency order, on the selected query engine.
        """
        return None

    def get_model_folders(self, project: Path) -> list[Path]:
        """Return the folders of ``project`` that hold its models' SQL and descriptions.

        A change made in Observatory can only write there (``phlo.changes``). A folder that
        is not there yet is one where the first model may go.
        """
        return []

    def get_model_queries(self, project: Path) -> tuple[ModelQuery, ...]:
        """Return the SQL behind each model of ``project``, as it would run now.

        phlo follows labels from column to column through it (``phlo.security.labels``),
        and asks each time someone reads a table, so return the same tuple while
        nothing changed. A model whose SQL cannot be told is there too, with the reason.
        Raise when the models cannot be listed at all: what is hidden is then not known.
        """
        return ()

    def get_column_lineage(self, manifest: Path) -> list[dict[str, Any]]:
        """Return what each column is made from, by a file that the provider's tool wrote.

        Each mapping has ``source_asset``, ``source_column``, ``target_asset``,
        ``target_column`` and ``source_type``. Return none for a file of another tool.
        """
        return []

    def before_models(self, project: Path, paths: list[str]) -> None:
        """Make what the first model needs, before a change writes ``paths`` into ``project``."""

    def is_working_table(self, table: str) -> bool:
        """Return whether ``table`` (``schema.table``) is one that a build makes and drops again.

        Nobody wants such a table back, so lists of dropped tables leave it out.
        """
        return False

    def plan_descriptions(
        self, project: Path, several: Sequence[WordsFor]
    ) -> tuple[list[PlannedFile], list[WordsFor]]:
        """Return the provider's own files that would describe models, and what is left.

        ``model_file`` says which model each is for. Left are those whose model is not
        this provider's, or that have no home of their own for descriptions, so that
        they go in the project's ``descriptions/`` (``phlo.descriptions``).
        """
        return [], list(several)

    def get_model_promotion(self) -> Any | None:
        """Return how a query becomes this provider's models, or None.

        The object follows ``phlo.capabilities.model_promotion.ModelPromotion``.
        """
        return None
