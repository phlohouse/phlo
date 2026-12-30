"""Configuration settings for Dagster orchestration.

This module defines the DagsterSettings class for configuring the
Dagster adapter behavior. Settings control executor selection,
pipeline discovery paths, and service port configuration.

Configuration Sources:
    - Environment variables (PHLO_* prefix)
    - .phlo/.env and .phlo/.env.local files
    - Default values defined in DagsterSettings

Key Settings:
    - dagster_port: Webserver port (default: 10006)
    - domains_path: User pipeline discovery path (default: pipelines)
    - phlo_force_in_process_executor: Force single-process execution
    - phlo_force_multiprocess_executor: Force multiprocess execution
    - phlo_host_platform: Override platform detection

Executor Selection:
    The module implements platform-aware executor selection to handle
    Docker Desktop/Colima on macOS where multiprocessing can cause
    DuckDB crashes. Priority:
    1. PHLO_FORCE_IN_PROCESS_EXECUTOR
    2. PHLO_FORCE_MULTIPROCESS_EXECUTOR
    3. PHLO_HOST_PLATFORM detection
    4. platform.system() fallback

Example:
    Accessing settings::

        from phlo_dagster.settings import get_settings

        settings = get_settings()
        port = settings.dagster_port

    Environment configuration::

        PHLO_DAGSTER_PORT=3000
        PHLO_DOMAINS_PATH=./custom_domains


        Settings for the phlo_dagster pipelines package, built on the shared phlo.config base/cache helpers.
        Loaded within phlo_dagster by framework and CLI-log code through get_settings().
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated

from phlo.config.base import BaseConfig
from phlo.config.cache import project_root_cached
from phlo.config.process import ProcessOverrides
from pydantic import AliasChoices, Field, ValidationInfo, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

if TYPE_CHECKING:
    from pathlib import Path


class DagsterSettings(BaseConfig):
    """Dagster orchestration configuration."""

    dagster_port: int = Field(default=10006, description="Dagster webserver port")
    domains_path: str = Field(
        default="domains",
        validation_alias=AliasChoices("PHLO_DOMAINS_PATH", "DOMAINS_PATH", "domains_path"),
        description="Folder with your pipelines.",
    )
    phlo_force_in_process_executor: bool = Field(
        default=False, description="With true, all the steps of a run share one process."
    )
    phlo_force_multiprocess_executor: bool = Field(
        default=False, description="With true, each step of a run has its own process."
    )
    phlo_host_platform: str | None = Field(
        default=None,
        description="The system that the stack runs on: Darwin (macOS), Linux or Windows. phlo usually works it out.",
    )

    @model_validator(mode="after")
    def validate_executor_flags(self) -> DagsterSettings:
        """Reject settings where both executor force flags are set."""
        if self.phlo_force_in_process_executor and self.phlo_force_multiprocess_executor:
            raise ValueError(
                "phlo_force_in_process_executor and phlo_force_multiprocess_executor "
                "cannot both be True"
            )
        return self


@project_root_cached
def get_settings(project_root: Path) -> DagsterSettings:
    """Return cached Dagster settings."""
    return DagsterSettings()


class DagsterProcessSettings(ProcessOverrides):
    """Read process overrides while retaining operation-local parsing and errors."""

    phlo_dagster_allowed_service_ids: Annotated[list[str], NoDecode] = Field(
        ["phlo-api"],
        validation_alias="PHLO_DAGSTER_ALLOWED_SERVICE_IDS",
        description="The services that may call Dagster, separated by commas. An empty value allows none.",
    )
    phlo_dagster_access_token: str | None = Field(
        None,
        validation_alias="PHLO_DAGSTER_ACCESS_TOKEN",
        description="Token with which the phlo command signs in to Dagster.",
    )
    phlo_launched_by: str | None = Field(
        None,
        validation_alias="PHLO_LAUNCHED_BY",
        description="Set by phlo: who typed `phlo run`.",
    )
    phlo_auto_refresh_contracts: bool = Field(
        False,
        validation_alias="PHLO_AUTO_REFRESH_CONTRACTS",
        description="With 1, true or yes, contracts are refreshed when their tables are built.",
    )
    phlo_contract_refresh_selection: str | None = Field(
        None,
        validation_alias="PHLO_CONTRACT_REFRESH_SELECTION",
        description="The assets whose contracts phlo refreshes by itself, written as for --select.",
    )
    phlo_dagster_incident_location_env_map: str | None = Field(
        None,
        validation_alias="PHLO_DAGSTER_INCIDENT_LOCATION_ENV_MAP",
        description="Which environment each Dagster code location belongs to, as JSON, for reporting failed runs.",
    )
    phlo_incident_api_url: str | None = Field(
        None,
        validation_alias="PHLO_INCIDENT_API_URL",
        description="Address to which Dagster reports failed runs, so that they become incidents.",
    )
    phlo_observatory_maintenance_execute: bool = Field(
        False,
        validation_alias="PHLO_OBSERVATORY_MAINTENANCE_EXECUTE",
        description="With 1, planned maintenance changes the tables. Otherwise it only says what it would do.",
    )
    phlo_dagster_oidc_issuer: str | None = Field(
        None,
        validation_alias="PHLO_DAGSTER_OIDC_ISSUER",
        description="The sign-in service that a token for Dagster must come from.",
    )
    phlo_dagster_oidc_audience: str | None = Field(
        None,
        validation_alias="PHLO_DAGSTER_OIDC_AUDIENCE",
        description="The audience that a token for Dagster must name.",
    )
    phlo_dagster_oidc_jwks_url: str | None = Field(
        None,
        validation_alias="PHLO_DAGSTER_OIDC_JWKS_URL",
        description="Address of the sign-in service's public keys, for Dagster.",
    )
    phlo_dagster_oidc_ca_file: str | None = Field(
        None,
        validation_alias="PHLO_DAGSTER_OIDC_CA_FILE",
        description="Certificate file to trust when Dagster talks to the sign-in service.",
    )
    phlo_dagster_oidc_groups_claim: str | None = Field(
        None,
        validation_alias="PHLO_DAGSTER_OIDC_GROUPS_CLAIM",
        description="The part of the token that lists a person's groups. Without it, groups.",
    )
    phlo_dagster_oidc_allow_insecure_http: bool = Field(
        False,
        validation_alias="PHLO_DAGSTER_OIDC_ALLOW_INSECURE_HTTP",
        description="With true, allows http instead of https for a sign-in service on this computer.",
    )
    phlo_dagster_oidc_required: bool = Field(
        False,
        validation_alias="PHLO_DAGSTER_OIDC_REQUIRED",
        description="With true, Dagster refuses anyone without a token.",
    )

    @field_validator("phlo_auto_refresh_contracts", mode="before")
    @classmethod
    def _refresh(cls, value: object) -> bool:
        return (
            value is True
            or isinstance(value, str)
            and value.strip().lower() in {"1", "true", "yes"}
        )

    @field_validator("phlo_dagster_allowed_service_ids", mode="before")
    @classmethod
    def _services(cls, value: object) -> object:
        return (
            [part.strip() for part in value.split(",") if part.strip()]
            if isinstance(value, str)
            else value
        )

    @field_validator("phlo_observatory_maintenance_execute", mode="before")
    @classmethod
    def _execute(cls, value: object) -> bool:
        return value is True or value == "1"

    @field_validator(
        "phlo_dagster_oidc_allow_insecure_http", "phlo_dagster_oidc_required", mode="before"
    )
    @classmethod
    def _true(cls, value: object, info: ValidationInfo) -> bool:
        if isinstance(value, str):
            return (
                value.strip() if info.field_name == "phlo_dagster_oidc_required" else value
            ).lower() == "true"
        return value is True


def get_process_settings() -> DagsterProcessSettings:
    """Read current Dagster process overrides without dotenv or caching."""
    return DagsterProcessSettings()


class WapSensorSettings(BaseSettings):
    """Read sensor intervals at sensor module import as before."""

    model_config = SettingsConfigDict(case_sensitive=True, extra="ignore", env_file=None)
    cleanup_interval_seconds: int = Field(
        3600,
        validation_alias="PHLO_WAP_CLEANUP_INTERVAL_SECONDS",
        description="How often phlo looks for old branches to delete, in seconds.",
    )
    promotion_interval_seconds: int = Field(
        60,
        validation_alias="PHLO_WAP_PROMOTION_INTERVAL_SECONDS",
        description="How often phlo looks for data to put live, in seconds.",
    )

    @field_validator("cleanup_interval_seconds", "promotion_interval_seconds", mode="before")
    @classmethod
    def _integer(cls, value: object) -> object:
        return int(value) if isinstance(value, str) else value


class WapBackfillSettings(BaseSettings):
    """Read timeouts only when waiting for a WAP backfill lifecycle."""

    model_config = SettingsConfigDict(case_sensitive=True, extra="ignore", env_file=None)
    timeout_seconds: float = Field(
        3600,
        validation_alias="PHLO_WAP_BACKFILL_TIMEOUT_SECONDS",
        description="How long a backfill waits for each partition to go live, in seconds.",
    )
    poll_seconds: float = Field(
        2,
        validation_alias="PHLO_WAP_BACKFILL_POLL_SECONDS",
        description="How often a backfill looks whether a partition is live, in seconds.",
    )


class DagsterOidcTimingSettings(BaseSettings):
    """Validate OIDC timing only after the identity configuration gate."""

    model_config = SettingsConfigDict(case_sensitive=True, extra="ignore", env_file=None)
    leeway_seconds: int = Field(
        30,
        validation_alias="PHLO_DAGSTER_OIDC_LEEWAY_SECONDS",
        description="How many seconds a token may be past its time, because clocks differ. At most 300.",
    )
    jwks_cache_ttl_seconds: int = Field(
        300,
        validation_alias="PHLO_DAGSTER_OIDC_JWKS_CACHE_TTL_SECONDS",
        description="How long Dagster keeps the sign-in service's public keys, from 1 to 86400 seconds.",
    )
    refresh_min_interval_seconds: int = Field(
        5,
        validation_alias="PHLO_DAGSTER_OIDC_REFRESH_MIN_INTERVAL_SECONDS",
        description="The least time between two downloads of the sign-in service's public keys, from 1 to 300 seconds.",
    )

    @field_validator(
        "leeway_seconds", "jwks_cache_ttl_seconds", "refresh_min_interval_seconds", mode="before"
    )
    @classmethod
    def _integer(cls, value: object, info: ValidationInfo) -> object:
        assert info.field_name is not None
        name = cls.model_fields[info.field_name].validation_alias
        try:
            parsed = int(value) if isinstance(value, str) else value
        except ValueError as exc:
            raise ValueError(f"{name} must be an integer") from exc
        minimum, maximum = {
            "leeway_seconds": (0, 300),
            "jwks_cache_ttl_seconds": (1, 86400),
            "refresh_min_interval_seconds": (1, 300),
        }[info.field_name]
        if isinstance(parsed, int) and not minimum <= parsed <= maximum:
            raise ValueError(f"{name} must be between {minimum} and {maximum}")
        return parsed


class DagsterWebsocketSettings(BaseSettings):
    """Validate websocket timeout at middleware construction, not other settings reads."""

    model_config = SettingsConfigDict(case_sensitive=True, extra="ignore", env_file=None)
    init_timeout_seconds: float = Field(
        10.0,
        validation_alias="PHLO_DAGSTER_GRAPHQL_WS_INIT_TIMEOUT_SECONDS",
        description="How long a browser may take to open a live connection to Dagster, up to 60 seconds.",
    )

    @field_validator("init_timeout_seconds", mode="before")
    @classmethod
    def _timeout(cls, value: object) -> object:
        name = "PHLO_DAGSTER_GRAPHQL_WS_INIT_TIMEOUT_SECONDS"
        try:
            parsed = float(value) if isinstance(value, str) else value
        except ValueError as exc:
            raise ValueError(f"{name} must be numeric") from exc
        if isinstance(parsed, float | int) and not 0 < parsed <= 60:
            raise ValueError(f"{name} must be greater than 0 and at most 60")
        return parsed
