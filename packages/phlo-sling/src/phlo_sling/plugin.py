"""Sling service and ingestion plugins.

This module provides plugin implementations that integrate Sling replication
capabilities into the phlo plugin system. It exposes both an AssetProviderPlugin
for discovering Sling-backed assets and an IngestionProviderPlugin for handling
Sling-based data ingestion.

Classes:
    SlingAssetProvider: Provides Sling replication assets to the phlo runtime.
    SlingIngestionProvider: Provides Sling-based ingestion capabilities.
Loaded through the phlo plugin entry-point mechanism at startup rather than imported directly.
Contributes Sling asset and ingestion providers plus wizard pipelines via phlo.capabilities.specs.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from phlo.capabilities import (
    PipelineContributionMode,
    PipelineWizardContribution,
    PipelineWizardField,
)
from phlo.capabilities.specs import (
    AssetCheckSpec,
    AssetSpec,
    ExportDestinationSpec,
    PipelineAuthoringSpec,
    ResourceSpec,
)
from phlo.plugins.base import (
    AssetProviderPlugin,
    IngestionPipeline,
    IngestionProviderPlugin,
    PipelineFinding,
    PluginMetadata,
    ResourceProviderPlugin,
)
from phlo.project_layout import INGEST, part_of

from phlo_sling.decorator import clear_sling_assets, get_sling_assets
from phlo_sling.registry import SLING_INGESTION_SUPPORT

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping
    from pathlib import Path

    from phlo.capabilities.support import IngestionSupport


def get_pipeline_wizard_contributions() -> list[PipelineWizardContribution]:
    """Return provider-neutral pipeline wizard contributions for Sling."""

    return [
        PipelineWizardContribution(
            id="sling.replication-source",
            package="phlo-sling",
            stage="source",
            label="Sling replication",
            description="Replicate database or file streams into a managed phlo table.",
            required_capabilities=["table_store"],
            fields=[
                PipelineWizardField(
                    name="domain",
                    label="Domain",
                    required=True,
                    description="Pipeline domain, such as customers or billing.",
                ),
                PipelineWizardField(
                    name="source_name",
                    label="Source name",
                    required=True,
                    description="Sling source connection name.",
                ),
                PipelineWizardField(
                    name="source_stream",
                    label="Source stream",
                    required=True,
                    description="Stream, table, or file path to replicate.",
                ),
                PipelineWizardField(
                    name="table_name",
                    label="Table name",
                    required=True,
                    description="Destination table and generated asset name.",
                ),
                PipelineWizardField(
                    name="unique_key",
                    label="Unique key",
                    required=True,
                    default="id",
                    description="Column used for incremental replication and deduplication.",
                ),
                PipelineWizardField(
                    name="replication_mode",
                    label="Replication mode",
                    field_type="select",
                    required=True,
                    default="incremental",
                    options=["incremental", "full-refresh", "snapshot"],
                    description="How Sling should keep the target table in sync.",
                ),
                PipelineWizardField(
                    name="update_key",
                    label="Update key",
                    required=False,
                    description="Timestamp or incrementing column; required for incremental mode.",
                ),
                PipelineWizardField(
                    name="schedule",
                    label="Schedule",
                    default="0 2 * * *",
                    description="Cron schedule for the generated replication asset.",
                ),
            ],
            modes={PipelineContributionMode.PROPOSAL, PipelineContributionMode.APPLY},
            metadata={"generator": "phlo-api pipeline wizard Sling scaffold"},
        )
    ]


class SlingAssetProvider(AssetProviderPlugin):
    """Provide Sling-defined replication assets and checks to phlo.

    This plugin class discovers and exposes Sling replication assets registered
    via decorators to the phlo orchestration runtime. It manages the lifecycle
    of Sling asset registrations.

    Example:
        The plugin is automatically discovered by the phlo plugin system::

            # No manual registration needed - discovered via entry points
            assets = SlingAssetProvider().get_assets()

    """

    @property
    def metadata(self) -> PluginMetadata:
        """Return plugin metadata for discovery and registration."""
        return PluginMetadata(
            name="sling",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Sling-based replication engine for phlo",
        )

    def get_assets(self) -> Iterable[AssetSpec]:
        """Return registered Sling replication assets.

        Retrieves all Sling replication assets that have been registered
        via the @phlo_sling_replication or @phlo_sling_assets decorators.
        """
        return get_sling_assets()

    def get_checks(self) -> Iterable[AssetCheckSpec]:
        """Return asset checks exposed by this provider.

        Currently empty: Sling replication assets do not expose any
        built-in asset checks through this provider.
        """
        return []

    def clear_registries(self) -> None:
        """Clear in-memory Sling replication asset registrations.

        Typically called during testing or plugin reload scenarios.
        """
        clear_sling_assets()


class SlingResourceProvider(ResourceProviderPlugin):
    """Provides the ``connection://`` export destination, loaded through Sling."""

    @property
    def metadata(self) -> PluginMetadata:
        """Return plugin metadata for resource provider registration."""
        return PluginMetadata(
            name="sling",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Sling loads of export outputs into phlo.yaml connections",
        )

    def get_resources(self) -> list[ResourceSpec]:
        """No resources: the provider only adds an export destination."""
        return []

    def get_export_destinations(self) -> list[ExportDestinationSpec]:
        """Load ``@phlo.export`` outputs into a ``connections:`` database's tables."""
        from phlo_sling.export_destination import ConnectionTableDestination

        return [
            ExportDestinationSpec(name="connection_table", provider=ConnectionTableDestination())
        ]


class SlingIngestionProvider(IngestionProviderPlugin):
    """Sling-based ingestion provider for phlo.

    This plugin class exposes Sling replication as an ingestion mechanism
    within the phlo platform. It provides the decorator and asset retrieval
    functions needed to define and execute Sling-based data replication.

    Example:
        The provider exposes the replication decorator::

            decorator = SlingIngestionProvider().get_decorator()
            @decorator(stream_name="source", table_name="target", ...)
            def my_replication():
                pass

    """

    @property
    def metadata(self) -> PluginMetadata:
        """Return plugin metadata."""
        return PluginMetadata(
            name="sling",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Sling-based replication provider with database replication",
        )

    @property
    def ingestion_support(self) -> IngestionSupport:
        """Sling stages parquet that phlo reads, transforms and commits."""
        return SLING_INGESTION_SUPPORT

    def get_decorator(self) -> Callable:
        """Return the @phlo_sling_replication decorator.

        The returned decorator registers Sling-backed replication assets.
        """
        from phlo_sling.decorator import phlo_sling_replication

        return phlo_sling_replication

    def check_pipeline(self, pipeline: IngestionPipeline) -> Iterable[PipelineFinding]:
        """Check the replications a pipeline file defines."""
        from phlo_sling.pipeline_checks import check_sling_pipeline

        return check_sling_pipeline(pipeline)

    def get_asset_retriever(self) -> Callable[[], list[Any]]:
        """Return callable that lists registered replication assets."""
        return get_sling_assets

    def get_pipeline_wizard_contributions(self) -> list[PipelineWizardContribution]:
        """Return pipeline wizard contributions exposed by Sling."""
        return get_pipeline_wizard_contributions()

    def get_pipeline_authoring_providers(self) -> list[PipelineAuthoringSpec]:
        """Return pipeline authoring capabilities exposed by Sling."""
        return [
            PipelineAuthoringSpec(
                name="sling",
                provider=SlingPipelineAuthoringProvider(),
                metadata={"contribution_id": "sling.replication-source"},
            )
        ]


class SlingPipelineAuthoringProvider:
    """Create Sling-backed replication pipeline files."""

    def create_pipeline(self, *, project_root: Path, request: Mapping[str, Any]) -> dict[str, Any]:
        """Write the Sling ingestion asset module and replication config for
        a new pipeline, returning created files and next steps.

        Raises: ValueError when required values are missing or the requested
        contribution is not Sling's; FileExistsError when target files exist.
        """
        values = dict(request.get("values") or {})
        contribution_id = request.get("contribution_id")
        if contribution_id not in {None, "", "sling.replication-source"}:
            raise ValueError(f"Sling cannot author contribution {contribution_id!r}")

        domain = _slug(str(values.get("domain") or request.get("domain") or ""))
        table = _slug(
            str(
                values.get("table_name")
                or values.get("target_table")
                or values.get("table")
                or request.get("table")
                or ""
            )
        )
        source_name = str(values.get("source_name") or "")
        source_stream = str(values.get("source_stream") or table)
        primary_key = str(
            values.get("unique_key") or values.get("primary_key") or request.get("unique_key") or ""
        )
        replication_mode = str(values.get("replication_mode") or "incremental")
        update_key = str(values.get("update_key") or "")
        cron = str(values.get("schedule") or request.get("cron") or "0 2 * * *")

        if not domain or not table or not source_name or not source_stream or not primary_key:
            raise ValueError(
                "Sling pipeline creation requires domain, table_name, source_name, source_stream, and unique_key."
            )
        if replication_mode == "incremental" and not update_key:
            raise ValueError(
                "Incremental Sling replication needs an update key: a timestamp or "
                "incrementing column. Set update_key or choose full-refresh or snapshot."
            )

        asset_path = project_root / part_of(domain, INGEST) / f"{table}_sling.py"
        asset_path.parent.mkdir(parents=True, exist_ok=True)
        if asset_path.exists():
            raise FileExistsError(f"Files already exist:\n  - {asset_path}")

        asset_path.write_text(
            _render_sling_asset(
                domain,
                table,
                primary_key,
                source_name,
                source_stream,
                replication_mode,
                cron,
                update_key,
            ),
            encoding="utf-8",
        )
        files = [str(asset_path.relative_to(project_root))]
        return {
            "pipeline_type": "ingestion",
            "provider": "sling",
            "domain": domain,
            "table": table,
            "files": files,
            "next_steps": [
                f"Review pipeline: {files[0]}",
                "Restart active services if needed: phlo services restart",
                f"Run: phlo run sling_{table}",
                "Inspect status: phlo status",
            ],
            # The pipeline file is checked by phlo's shared pipeline validation.
            "metadata": {"validate": {"pipelines": files}},
        }


def _render_sling_asset(
    domain: str,
    table: str,
    primary_key: str,
    source_name: str,
    source_stream: str,
    replication_mode: str,
    cron: str,
    update_key: str = "",
) -> str:
    # Values come from people (CLI or Observatory), so they are written as
    # Python string literals and never spliced into code.
    update_key_line = f"    update_key={update_key!r},\n" if update_key else ""
    return f'''"""Sling replication asset for {domain}.{table}."""

from phlo_sling import phlo_sling_replication


@phlo_sling_replication(
    stream_name={source_stream!r},
    table_name={table!r},
    source_conn={source_name!r},
    group={domain!r},
    mode={replication_mode!r},
    primary_key={primary_key!r},
{update_key_line}    cron={cron!r},
)
def {table}_sling(context):
    """Replicate the stream above into {table}."""
    # Return a dict of Sling overrides (for example a partition-specific
    # "where"), or None to use the settings above.
    return None
'''


def _slug(value: str) -> str:
    import re

    slug = re.sub(r"[^a-zA-Z0-9_]+", "_", value.strip().lower()).strip("_")
    return slug or "pipeline"
