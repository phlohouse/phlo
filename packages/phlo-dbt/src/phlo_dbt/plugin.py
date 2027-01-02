"""phlo plugin implementations for dbt integration.

This module provides the phlo plugin classes that register dbt capabilities
with the phlo platform. It includes both an AssetProviderPlugin (for exposing
dbt models as phlo assets) and a TransformationProviderPlugin (for dbt-based
data transformations).

Example:
    >>> from phlo_dbt.plugin import DbtAssetProvider, DbtTransformationProvider
    >>>
    >>> # Get dbt assets
    >>> asset_provider = DbtAssetProvider()
    >>> assets = asset_provider.get_assets()
    >>>
    >>> # Get transformation provider
    >>> transform_provider = DbtTransformationProvider()
    >>> cli_plugin = transform_provider.get_cli_plugin()


    dbt plugin module; its asset and transformation providers register via phlo plugin entry points.
    Builds on phlo.capabilities.specs and the phlo.plugins.base plugin interfaces.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from phlo.capabilities import (
    EvidenceProfileContributionSpec,
    PipelineContributionMode,
    PipelineWizardContribution,
    PipelineWizardField,
)
from phlo.capabilities.specs import AssetCheckSpec, AssetSpec
from phlo.column_origins import ModelQuery
from phlo.description_files import PlannedFile, WordsFor
from phlo.exceptions import PhloConfigError
from phlo.plugins.base import (
    AssetProviderPlugin,
    PluginMetadata,
    TransformationProviderPlugin,
)

from phlo_dbt.assets import build_dbt_asset_specs, build_dbt_source_checks


def get_pipeline_wizard_contributions() -> list[PipelineWizardContribution]:
    """Return provider-neutral pipeline wizard contributions for dbt."""

    return [
        PipelineWizardContribution(
            id="dbt.transform",
            package="phlo-dbt",
            stage="transform",
            label="dbt transform",
            description="Configure dbt project setup, source metadata, models, tests, and transformation operations.",
            required_capabilities=["query_engine"],
            fields=[
                PipelineWizardField(
                    name="project_name",
                    label="Project name",
                    required=True,
                    description="dbt project name to write into dbt_project.yml.",
                ),
                PipelineWizardField(
                    name="source_name",
                    label="Source name",
                    required=True,
                    description="dbt source name, usually raw.",
                    default="raw",
                ),
                PipelineWizardField(
                    name="source_table",
                    label="Source table",
                    required=True,
                    description="Raw table exposed to dbt.",
                ),
                PipelineWizardField(
                    name="staging_model_name",
                    label="Staging model",
                    required=True,
                    description="Name for the generated staging model.",
                ),
                PipelineWizardField(
                    name="staging_source_relation",
                    label="Staging source relation",
                    required=True,
                    description="Relation used by the staging model.",
                ),
                PipelineWizardField(
                    name="enable_rename",
                    label="Rename columns",
                    field_type="select",
                    required=True,
                    description="Whether to generate a rename projection model.",
                    options=["no", "yes"],
                    default="no",
                ),
                PipelineWizardField(
                    name="renames",
                    label="Renames",
                    field_type="fields",
                    required=False,
                    description="Optional mappings as source_name:target_name.",
                ),
                PipelineWizardField(
                    name="enable_cast",
                    label="Cast columns",
                    field_type="select",
                    required=True,
                    description="Whether to generate a type casting model.",
                    options=["no", "yes"],
                    default="no",
                ),
                PipelineWizardField(
                    name="casts",
                    label="Casts",
                    field_type="fields",
                    required=False,
                    description="Optional casts as column:type.",
                ),
                PipelineWizardField(
                    name="filter_model_name",
                    label="Filter model",
                    required=True,
                    description="Name for the optional filtered model.",
                ),
                PipelineWizardField(
                    name="where",
                    label="Where clause",
                    field_type="textarea",
                    required=False,
                    description="Optional SQL predicate without the where keyword.",
                ),
                PipelineWizardField(
                    name="dedupe_model_name",
                    label="Clean model",
                    required=True,
                    description="Name for the optional deduplicated model.",
                ),
                PipelineWizardField(
                    name="partition_by",
                    label="Deduplicate by",
                    required=True,
                    description="Comma-separated columns that identify duplicates.",
                ),
                PipelineWizardField(
                    name="order_by",
                    label="Keep latest by",
                    required=True,
                    description="Column or expression used to keep the latest row.",
                ),
                PipelineWizardField(
                    name="enable_aggregate",
                    label="Aggregate output",
                    field_type="select",
                    required=True,
                    description="Whether to generate an aggregate model.",
                    options=["no", "yes"],
                    default="no",
                ),
                PipelineWizardField(
                    name="aggregate_model_name",
                    label="Aggregate model",
                    required=False,
                    description="Name for the optional aggregate model.",
                ),
                PipelineWizardField(
                    name="group_by",
                    label="Group by",
                    required=False,
                    description="Comma-separated grouping columns.",
                ),
                PipelineWizardField(
                    name="metrics",
                    label="Metrics",
                    field_type="fields",
                    required=False,
                    description="Optional metrics as name:sql_expression.",
                ),
                PipelineWizardField(
                    name="test_model_name",
                    label="Test model",
                    required=True,
                    description="dbt model to document and test.",
                ),
                PipelineWizardField(
                    name="unique_key",
                    label="Unique key",
                    required=True,
                    description="Column that should be unique and not null.",
                    default="id",
                ),
            ],
            modes={PipelineContributionMode.PROPOSAL, PipelineContributionMode.APPLY},
            metadata={"generator": "phlo-api pipeline wizard dbt transform scaffold"},
        ),
    ]


class DbtAssetProvider(AssetProviderPlugin):
    def get_evidence_profile_contributions(self) -> list[EvidenceProfileContributionSpec]:
        """Declare this provider's blessed run-evidence contribution."""
        from phlo.run_evidence.profiles import EvidenceProfileContribution
        from phlo.run_evidence.reconciliation import RequiredEvidenceRecord, RequiredEvidenceStage

        from phlo_dbt.evidence import EVIDENCE_PROVIDER

        contribution = EvidenceProfileContribution(
            contribution_id="dbt.transform",
            provider=EVIDENCE_PROVIDER,
            profile_id="wap",
            profile_version="1",
            stages=(RequiredEvidenceStage(stage_type="transform", provider=EVIDENCE_PROVIDER),),
            required_records=(RequiredEvidenceRecord(family="artifact", minimum=1),),
        )
        return [EvidenceProfileContributionSpec(name="dbt.transform", provider=contribution)]

    """Asset provider plugin exposing dbt models as phlo assets.

    This plugin discovers dbt models from the project's manifest and exposes
    them as phlo AssetSpec objects. This enables dbt models to participate in
    phlo's orchestration, lineage tracking, and monitoring systems.

    The plugin uses the build_dbt_asset_specs() function to parse the dbt
    manifest and create corresponding asset specifications with proper
    dependencies, metadata, and execution configuration.

    Example:
        >>> from phlo_dbt.plugin import DbtAssetProvider
        >>> provider = DbtAssetProvider()
        >>>
        >>> # Get plugin metadata
        >>> metadata = provider.metadata
        >>> print(f"Plugin: {metadata.name} v{metadata.version}")
        >>>
        >>> # Get dbt assets
        >>> assets = provider.get_assets()
        >>> for asset in assets:
        ...     print(f"Asset: {asset.key}, Group: {asset.group}")

    """

    @property
    def metadata(self) -> PluginMetadata:
        """Return plugin metadata describing the dbt asset provider."""
        return PluginMetadata(
            name="dbt",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="dbt models as asset specs",
        )

    def get_assets(self) -> Iterable[AssetSpec]:
        """Return dbt-derived asset specifications."""
        return build_dbt_asset_specs()

    def get_checks(self) -> Iterable[AssetCheckSpec]:
        """Return the dbt tests of sources; the tests of models come with their asset."""
        return build_dbt_source_checks()


class DbtTransformationProvider(TransformationProviderPlugin):
    """Transformation provider plugin for dbt.

    This plugin registers dbt as a transformation provider in phlo, enabling
    dbt models to be executed as part of phlo's data pipeline transformations.

    The provider supplies both the asset retriever (for discovering transformable
    assets) and the CLI plugin (for dbt-related CLI commands). This allows phlo
    to integrate dbt runs into its orchestration and provide unified CLI access
    to dbt operations.

    Example:
        >>> from phlo_dbt.plugin import DbtTransformationProvider
        >>> provider = DbtTransformationProvider()
        >>>
        >>> # Get metadata
        >>> metadata = provider.metadata
        >>> print(f"Transform Provider: {metadata.name}")
        >>>
        >>> # Get asset retriever function
        >>> retriever = provider.get_asset_retriever()
        >>> assets = retriever()
        >>>
        >>> # Get CLI plugin for dbt commands
        >>> cli = provider.get_cli_plugin()
        >>> commands = cli.get_cli_commands()

    """

    @property
    def metadata(self) -> PluginMetadata:
        """Return plugin metadata describing the dbt transformation provider."""
        return PluginMetadata(
            name="dbt",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="dbt-based transformation provider",
        )

    def get_asset_retriever(self):
        """Return a callable that yields dbt transformation asset specs."""
        return build_dbt_asset_specs

    def get_view_builder(self):
        """Return how to create the dbt models that are views."""
        from phlo_dbt.views import build_views

        return build_views

    def get_model_folders(self, project: Path) -> list[Path]:
        """Return the model folders of every dbt project that is in use.

        Without any dbt project, the folder where the first model starts one.
        """
        from phlo_dbt.discovery import find_dbt_projects, model_folders
        from phlo_dbt.scaffold import DBT_ROOT
        from phlo_dbt.settings import get_settings

        settings = get_settings(project)
        folders = [
            folder
            for dbt_project in settings.dbt_project_paths
            for folder in model_folders(dbt_project)
        ]
        chosen = settings.dbt_project_dirs or settings.dbt_project_dir != DBT_ROOT
        if folders or chosen or find_dbt_projects(project):
            return folders
        return [project / DBT_ROOT / "models"]

    def get_model_queries(self, project: Path) -> tuple[ModelQuery, ...]:
        """Return the SQL of the models in every dbt project that is in use."""
        from phlo_dbt.project_queries import model_queries
        from phlo_dbt.settings import get_settings

        return model_queries(get_settings(project).dbt_project_paths)

    def get_column_lineage(self, manifest: Path) -> list[dict[str, Any]]:
        """Return what each column is made from, by dbt's ``manifest.json``."""
        from phlo_dbt.column_lineage import extract_column_lineage
        from phlo_dbt.lineage_import import load_dbt_manifest
        from phlo_dbt.model_queries import project_variables

        written = load_dbt_manifest(manifest)
        if written is None:
            raise PhloConfigError(
                f"{manifest} is not a manifest that dbt wrote",
                suggestions=["Run phlo dbt compile to write one."],
            )
        return extract_column_lineage(written, project_variables(manifest.parent.parent))

    def before_models(self, project: Path, paths: list[str]) -> None:
        """Start an empty dbt project for its first model."""
        from phlo.config.project import get_project_name_from_config

        from phlo_dbt.scaffold import DBT_ROOT, start_dbt_project

        if (project / DBT_ROOT / "dbt_project.yml").is_file():
            return
        if any(Path(path).is_relative_to(DBT_ROOT) for path in paths):
            start_dbt_project(project, get_project_name_from_config(project) or project.name)

    def is_working_table(self, table: str) -> bool:
        """Return whether dbt named ``table`` itself, as it does while it builds a model."""
        return "__dbt_" in table.lower()

    def plan_descriptions(
        self, project: Path, several: Sequence[WordsFor]
    ) -> tuple[list[PlannedFile], list[WordsFor]]:
        """Return the dbt YAML with the new words in it, and those for no dbt model."""
        from phlo_dbt.descriptions import plan_descriptions

        return plan_descriptions(project, self.get_model_folders(project), several)

    def get_model_promotion(self):
        """Return how a query becomes a dbt model."""
        from phlo_dbt.query_models import DbtModelPromotion

        return DbtModelPromotion()

    def get_cli_plugin(self):
        """Return the CLI plugin exposing dbt commands."""
        from phlo_dbt.cli_plugin import DbtCliPlugin

        return DbtCliPlugin
