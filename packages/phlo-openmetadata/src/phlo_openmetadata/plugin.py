"""OpenMetadata service plugin.

Provides OpenMetadata as a managed service within the phlo plugin framework.
This plugin exposes service configuration and metadata for the OpenMetadata
data catalogue and governance platform.

Example:
    >>> from phlo_openmetadata.plugin import OpenMetadataServicePlugin
    >>> plugin = OpenMetadataServicePlugin()
    >>> plugin.metadata.name
    'openmetadata'

Loaded through the phlo plugin entry-point mechanism at startup rather than imported directly.
Registers the openmetadata service and wizard contributions via phlo.capabilities.
"""

from __future__ import annotations

from phlo.capabilities import (
    PipelineContributionMode,
    PipelineWizardContribution,
    PipelineWizardField,
)
from phlo.plugins import service_plugin_class


def get_pipeline_wizard_contributions() -> list[PipelineWizardContribution]:
    """Return provider-neutral pipeline wizard contributions for OpenMetadata."""

    return [
        PipelineWizardContribution(
            id="openmetadata.catalog",
            package="phlo-openmetadata",
            stage="publish",
            label="OpenMetadata catalogue",
            description="Create catalogue metadata for generated tables, owners, tags, and lineage handoff.",
            required_capabilities=["metadata_catalog"],
            fields=[
                PipelineWizardField(
                    name="service_name",
                    label="Service name",
                    required=True,
                    default="phlo",
                    description="OpenMetadata service that owns the generated table.",
                ),
                PipelineWizardField(
                    name="database",
                    label="Database",
                    required=True,
                    default="warehouse",
                    description="Catalogue database name.",
                ),
                PipelineWizardField(
                    name="schema",
                    label="Schema",
                    required=True,
                    description="Catalogue schema or namespace.",
                ),
                PipelineWizardField(
                    name="owner",
                    label="Owner",
                    required=False,
                    description="Team or user owner to assign.",
                ),
                PipelineWizardField(
                    name="tags",
                    label="Tags",
                    field_type="fields",
                    required=False,
                    description="One tag per line.",
                ),
                PipelineWizardField(
                    name="description",
                    label="Description",
                    field_type="textarea",
                    required=False,
                    description="Human-readable catalogue description.",
                ),
            ],
            modes={PipelineContributionMode.PROPOSAL, PipelineContributionMode.APPLY},
            metadata={"generator": "phlo-api pipeline wizard OpenMetadata scaffold"},
        )
    ]


OpenMetadataServicePlugin = service_plugin_class(
    "OpenMetadataServicePlugin",
    name="openmetadata",
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="OpenMetadata data catalogue and governance",
    author="phlo Team",
    tags=["catalog", "governance", "metadata"],
)
