"""Plugins that expose phlo-transform to the phlo capability system."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from phlo.capabilities import (
    AssetSpec,
    EvidenceProfileContributionSpec,
    PipelineWizardContribution,
)
from phlo.column_origins import ModelQuery
from phlo.plugins.base import AssetProviderPlugin, PluginMetadata, TransformationProviderPlugin
from phlo.plugins.base.transformation_provider import ViewBuilder

from phlo_transform import __version__
from phlo_transform.assets import build_transform_asset_specs
from phlo_transform.cli_plugin import TransformCliPlugin
from phlo_transform.evidence import evidence_profile_contributions
from phlo_transform.wizard import get_pipeline_wizard_contributions


def _metadata() -> PluginMetadata:
    return PluginMetadata(
        name="transform",
        version=__version__,
        plugin_api=">=1.0,<2",
        description="SQL models from phlo-transform workspaces",
        homepage="https://github.com/phlohouse/phlo-transform",
    )


class TransformAssetProvider(AssetProviderPlugin):
    """Expose compiled workspace models as assets."""

    @property
    def metadata(self) -> PluginMetadata:
        """Return plugin metadata."""

        return _metadata()

    def get_assets(self) -> Iterable[AssetSpec]:
        """Return every transform-backed asset spec."""

        return build_transform_asset_specs()

    def get_evidence_profile_contributions(self) -> list[EvidenceProfileContributionSpec]:
        """Declare the transform stage this provider fills in the WAP evidence profile."""

        return evidence_profile_contributions()


class TransformProvider(TransformationProviderPlugin):
    """Supply the ``transform`` transformation provider contract."""

    @property
    def metadata(self) -> PluginMetadata:
        """Return plugin metadata."""

        return _metadata()

    def get_asset_retriever(self) -> Callable[[], list[AssetSpec]]:
        """Return the function that builds transform asset specs."""

        return build_transform_asset_specs

    def get_view_builder(self) -> ViewBuilder:
        """Return how to create the workspace's models that are views."""
        from phlo_transform.views import build_views

        return build_views

    def get_model_folders(self, project: Path) -> list[Path]:
        """Return the native workspace's folders of models and of their checks."""
        from phlo.project_layout import CHECKS, TRANSFORM, folders_of, part_of

        from phlo_transform.settings import get_settings
        from phlo_transform.workspace import find_workspace

        workspace = find_workspace(project, get_settings(project))
        if workspace is None:
            return []
        of_domains = [
            folder for part in (TRANSFORM, CHECKS) for folder in folders_of(workspace, part)
        ]
        # Where a query becomes a model before there is any.
        new = workspace / part_of(None, TRANSFORM)
        return [workspace / "transforms", workspace / "tests", new, *of_domains]

    def get_model_queries(self, project: Path) -> tuple[ModelQuery, ...]:
        """Return the SQL of the workspace's models."""
        from phlo_transform.model_queries import model_queries

        return model_queries(project, self.get_model_folders(project))

    def get_model_promotion(self) -> Any:
        """Return how a query becomes a native model."""
        from phlo_transform.query_models import QueryModels

        return QueryModels()

    def get_cli_plugin(self) -> type:
        """Return the ``phlo transform`` command plugin."""

        return TransformCliPlugin

    def get_pipeline_wizard_contributions(self) -> list[PipelineWizardContribution]:
        """Offer a phlo-transform model as the wizard's transform stage."""

        return get_pipeline_wizard_contributions()


__all__ = ["TransformAssetProvider", "TransformProvider"]
