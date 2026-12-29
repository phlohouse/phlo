"""Dagster service plugins for Phlo infrastructure management.

This module provides ServicePlugin implementations that register Dagster
services with Phlo's infrastructure management system. It handles service
definition loading from YAML files and provides metadata for the
Dagster webserver and daemon components.

Service Components:
    - DagsterServicePlugin: Main webserver service
    - DagsterDaemonServicePlugin: Background scheduler/sensor daemon

Service Definitions:
    Services are defined in YAML files (service.yaml, dagster-daemon.yaml)
    that specify Docker Compose configuration, ports, dependencies, and
    startup behavior. These files are loaded from the package resources.

Plugin Registration:
    Plugins are auto-discovered via entry_points (group: phlo.plugins.services)
    and contribute service definitions to the infrastructure orchestrator.

Service Responsibilities:
    - Dagster Webserver: Serves UI, handles GraphQL queries, executes runs
    - Dagster Daemon: Runs schedules, sensors, and daemon loops

Example:
    Service definition structure (service.yaml)::

        service:
          name: dagster
          description: Data orchestration platform
          ports:
            - "3000:3000"
          depends_on:
            - postgres
            - trino


Loaded through the phlo plugin entry-point mechanism at startup rather than
imported directly.
"""

from __future__ import annotations

from phlo.capabilities import (
    PipelineContributionMode,
    PipelineWizardContribution,
    PipelineWizardField,
)
from phlo.plugins import service_plugin_class

from phlo_dagster.service_config import validate_service_file


def get_pipeline_wizard_contributions() -> list[PipelineWizardContribution]:
    """Return provider-neutral pipeline wizard contributions for Dagster."""

    return [
        PipelineWizardContribution(
            id="dagster.orchestration",
            package="phlo-dagster",
            stage="publish",
            label="Dagster orchestration",
            description="Create a Dagster definitions module that wires generated assets into a scheduled job.",
            required_capabilities=["orchestrator"],
            optional_capabilities=["asset_observability"],
            fields=[
                PipelineWizardField(
                    name="job_name",
                    label="Job name",
                    required=True,
                    description="Dagster job name for this pipeline.",
                ),
                PipelineWizardField(
                    name="asset_group",
                    label="Asset group",
                    required=True,
                    description="Group name for generated pipeline assets.",
                ),
                PipelineWizardField(
                    name="schedule",
                    label="Schedule",
                    required=True,
                    default="0 2 * * *",
                    description="Cron schedule for the generated Dagster schedule.",
                ),
                PipelineWizardField(
                    name="include_sensor",
                    label="Include sensor",
                    field_type="select",
                    required=True,
                    default="no",
                    options=["no", "yes"],
                    description="Whether to scaffold a placeholder sensor for external events.",
                ),
            ],
            modes={PipelineContributionMode.PROPOSAL, PipelineContributionMode.APPLY},
            metadata={"generator": "phlo-api pipeline wizard Dagster scaffold"},
        )
    ]


DagsterServicePlugin = service_plugin_class(
    "DagsterServicePlugin",
    name="dagster",
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="Data orchestration platform for pipelines and pipelines",
    author="Phlo Team",
    tags=["orchestration", "core"],
    file_validator=validate_service_file,
)


DagsterDaemonServicePlugin = service_plugin_class(
    "DagsterDaemonServicePlugin",
    name="dagster-daemon",
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="Dagster daemon for background scheduling and sensors",
    author="Phlo Team",
    tags=["orchestration", "core"],
    service_definition_file="dagster-daemon.yaml",
)


DagsterCodeServicePlugin = service_plugin_class(
    "DagsterCodeServicePlugin",
    name="dagster-code",
    version="0.1.0",
    plugin_api=">=1.0,<2",
    description="Dagster pipeline code server",
    author="Phlo Team",
    tags=["orchestration", "core"],
    service_definition_file="dagster-code.yaml",
)
