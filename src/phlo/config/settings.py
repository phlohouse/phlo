"""Core application settings for Phlo.

This module defines the primary configuration settings used throughout the Phlo
framework. Settings are loaded from environment variables and `.phlo/.env` files
with validation via Pydantic.

All settings can be customized through environment variables or by creating
a `.phlo/.env` file in your project root.
"""

from pathlib import Path

from pydantic import AliasChoices, Field

from phlo.config.base import BaseConfig
from phlo.config.cache import project_root_cached

CONFIG_SCHEMA_VERSION = "1"


class Settings(BaseConfig):
    """Core configuration for Phlo.

    This class defines all configurable aspects of the Phlo framework including
    logging, orchestration, plugin management, and observability settings.
    Values are loaded from environment variables with sensible defaults.

    Environment variables are read with case-insensitive matching. Aliases
    are provided for common configuration patterns (e.g., OTEL_* variables).

    Example:
        ```python
        from phlo.config import get_settings

        settings = get_settings()
        print(f"Orchestrator: {settings.phlo_orchestrator}")
        print(f"Log level: {settings.phlo_log_level}")
        ```
    """

    phlo_orchestrator: str = Field(
        default="dagster",
        validation_alias=AliasChoices("PHLO_ORCHESTRATOR", "PHLO_ORCHESTRATOR_NAME"),
        description="The package that runs your assets: dagster, airflow or dbos.",
    )

    phlo_log_level: str = Field(
        default="WARNING",
        description="The lowest level of log message to show: DEBUG, INFO, WARNING or ERROR.",
    )
    phlo_log_export_level: str | None = Field(
        default=None,
        description="The lowest level of log message to send to a monitoring service, when that should be lower than PHLO_LOG_LEVEL. Without it, the service gets what the console shows. ClickStack sets it to INFO.",
    )
    phlo_log_format: str = Field(
        default="auto",
        description="How logs look: console for people, json for programs. auto chooses.",
    )
    phlo_log_router_enabled: bool = Field(
        default=True,
        description="With true, log messages also go to hooks, as telemetry.log events.",
    )
    phlo_log_service_name: str = Field(
        default="phlo",
        validation_alias=AliasChoices(
            "PHLO_SERVICE_NAME", "OTEL_SERVICE_NAME", "PHLO_LOG_SERVICE_NAME"
        ),
        description="The name of this process in logs and telemetry. Each service has its own name, and the command you type is phlo. If several of these names are set, the first one in this list is used.",
    )
    phlo_log_file_template: str = Field(
        default=".phlo/logs/{YMD}.log",
        description="Name of the log file, with the date in it. Empty means no file.",
    )
    phlo_environment: str = Field(
        default="dev",
        description="The environment that this is, such as dev or prod. It appears in the logs, and production turns on stricter checks.",
    )
    phlo_service_namespace: str = Field(
        default="phlo",
        validation_alias=AliasChoices("PHLO_SERVICE_NAMESPACE", "OTEL_SERVICE_NAMESPACE"),
        description="The group that the services belong to in telemetry.",
    )
    phlo_service_version: str | None = Field(
        default=None,
        validation_alias=AliasChoices("PHLO_SERVICE_VERSION", "OTEL_SERVICE_VERSION"),
        description="The version of the process in telemetry.",
    )
    phlo_service_instance_id: str | None = Field(
        default=None,
        validation_alias=AliasChoices("PHLO_SERVICE_INSTANCE_ID", "OTEL_SERVICE_INSTANCE_ID"),
        description="A name for this copy of the process in telemetry, when several run.",
    )
    phlo_project: str | None = Field(
        default=None,
        validation_alias=AliasChoices("PHLO_PROJECT"),
        description="The project's name in telemetry.",
    )
    phlo_catalog_url: str | None = Field(
        default=None,
        description="Base URL of the phlo-catalog service used by Phlo hooks, CLI, and phlo-api proxy",
    )
    phlo_default_capabilities: dict[str, str] = Field(
        default_factory=dict,
        validation_alias=AliasChoices("PHLO_DEFAULT_CAPABILITIES"),
        description=(
            'Which package does each job, when several can, as JSON. For example {"table_store": "iceberg"}.'
        ),
    )

    plugins_enabled: bool = Field(
        default=True, description="With false, Phlo loads no plugins at all."
    )
    plugins_auto_discover: bool = Field(
        default=True,
        description="With true, Phlo finds the installed plugins by itself.",
    )
    plugins_whitelist: list[str] = Field(
        default_factory=list,
        description="The only plugins that Phlo may load, as a JSON list of names. Empty means all of them.",
    )
    plugins_blacklist: list[str] = Field(
        default_factory=list,
        description="Plugins that Phlo must not load, as a JSON list of names.",
    )
    plugin_registry_url: str = Field(
        default="https://registry.phlohouse.com/plugins.json",
        description="Address of the list of packages that can be installed.",
    )
    plugin_registry_cache_ttl_seconds: int = Field(
        default=3600,
        description="How long Phlo keeps the list of packages that can be installed, in seconds.",
    )
    plugin_registry_timeout_seconds: int = Field(
        default=10,
        description="How long Phlo waits for the list of packages that can be installed, in seconds.",
    )


@project_root_cached
def _get_config(project_root: Path) -> Settings:
    """Build Settings for an already-resolved project root.

    Cached by ``project_root_cached`` (LRU, 16 entries) so repeated calls
    skip env-file I/O and validation. Internal; use :func:`get_settings`.
    """
    return Settings()


def reload_settings() -> None:
    """Read the settings again on next use, after this process changed its own environment."""
    _get_config.cache_clear()


def get_settings(project_root: Path | str | None = None) -> Settings:
    """Get application settings.

    This is the recommended way to access configuration in application code.
    It returns a cached Settings instance for the selected project root and
    supports future dependency injection patterns for testing.

    Example:
        ```python
        from phlo.config import get_settings

        settings = get_settings()
        if settings.phlo_environment == "production":
            # Apply production-specific logic
            pass
        ```
    """
    return _get_config(project_root)
