"""Typed settings for the phlo-api service.

Declares the ``PHLO_API_*`` environment variables the service reads, so each
one has a single type, default and description and appears in the generated
settings reference. Values come from the process environment and the
project's generated ``.phlo`` env files, as for every other ``BaseConfig``.
Deployment assertions use a separate process-only model to preserve their
original precedence and exact enabling values.

``get_settings`` builds a fresh model on each call rather than caching it:
the call sites previously read the environment per request, and keeping that
behaviour means a changed limit applies without a restart.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated

from phlo.config.base import BaseConfig
from phlo.config.process import ProcessOverrides
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

DEFAULT_CORS_ORIGINS = (
    "http://localhost:3000,http://127.0.0.1:3000,"
    "http://localhost:3001,http://127.0.0.1:3001,"
    "http://localhost:3005,http://127.0.0.1:3005,"
    "http://localhost:4000,http://127.0.0.1:4000"
)


class ApiSettings(BaseConfig):
    """CORS, audit journal and mutation rate-limit settings for phlo-api."""

    phlo_api_operation_controls_db_url: str | None = Field(
        default=None,
        description="PostgreSQL address through which several copies of the API agree on who does what.",
    )
    phlo_api_operation_controls_namespace: str = Field(
        default="",
        description="A name for the project in that database, the same on every copy of the API.",
    )
    phlo_api_cors_origins: str = Field(
        default=DEFAULT_CORS_ORIGINS,
        description=(
            "The websites whose pages may call the API from a browser, separated by commas. * allows any, without sign-in."
        ),
    )
    phlo_api_audit_max_bytes: int = Field(
        default=10 * 1024 * 1024,
        description="How big the API's audit file may get before a new one starts, in bytes. 0 means one file.",
    )
    phlo_api_audit_max_files: int = Field(
        default=5,
        description=(
            "How many full audit files to keep, up to 20. 0 means one file that is never closed."
        ),
    )
    phlo_api_rate_limit_materialize: int = Field(
        default=10,
        description="How many runs one person may start in a minute.",
    )
    phlo_api_rate_limit_retry: int = Field(
        default=30, description="How many failed runs one person may retry in a minute."
    )
    phlo_api_rate_limit_cancel: int = Field(
        default=60, description="How many runs one person may stop in a minute."
    )
    phlo_api_rate_limit_mutation: int = Field(
        default=60, description="How many other changes one person may make in a minute."
    )

    @field_validator(
        "phlo_api_audit_max_bytes",
        "phlo_api_audit_max_files",
        "phlo_api_rate_limit_materialize",
        "phlo_api_rate_limit_retry",
        "phlo_api_rate_limit_cancel",
        "phlo_api_rate_limit_mutation",
        mode="before",
    )
    @classmethod
    def _parse_integer_string(cls, value: object) -> object:
        # Preserve int(env_value): Pydantic also accepts decimal strings such as "0.0".
        return int(value) if isinstance(value, str) else value

    def cors_origins(self) -> list[str]:
        """Return the configured CORS origins with blanks removed."""
        return [
            origin.strip() for origin in self.phlo_api_cors_origins.split(",") if origin.strip()
        ]


def get_settings() -> ApiSettings:
    """Return the current phlo-api settings, read fresh from the environment."""
    return ApiSettings()


class ApiDeploymentSettings(BaseSettings):
    """Process-only deployment assertions, not project dotenv configuration.

    These gates attest to running infrastructure. Keep exact, case-sensitive
    environment keys and values rather than accepting general boolean syntax.
    """

    model_config = SettingsConfigDict(case_sensitive=True, extra="ignore")

    workers: int = Field(
        1,
        ge=1,
        validation_alias="WEB_CONCURRENCY",
        description="How many processes the API runs as. More than one needs a shared database.",
    )
    on_host: bool = Field(
        False,
        validation_alias="PHLO_API_ON_HOST",
        description="The API runs on the lakehouse's computer itself, not in a container, so it can start phlo's helper. Phlo sets this.",
    )
    actions_single_replica: bool = Field(
        False,
        validation_alias="PHLO_V1_ACTIONS_SINGLE_REPLICA",
        description="With 1, you state that only one copy of the API runs. Starting runs from the API needs this, unless its copies share a database.",
    )
    actions_single_process: bool = Field(
        False,
        validation_alias="PHLO_V1_ACTIONS_SINGLE_PROCESS",
        description="With 1, you state that the API runs as one process. Starting runs from the API needs this, unless its copies share a database.",
    )
    actions_ref_tag_contract: bool = Field(
        False,
        validation_alias="PHLO_V1_ACTIONS_REF_TAG_CONTRACT",
        description="With 1, you state that every run reads the branch in its phlo/ref tag. Starting runs from the API needs this.",
    )
    query_single_replica: bool = Field(
        False,
        validation_alias="PHLO_V1_QUERY_SINGLE_REPLICA",
        description="With 1, you state that only one copy of the API runs. The Query page needs this.",
    )
    query_single_process: bool = Field(
        False,
        validation_alias="PHLO_V1_QUERY_SINGLE_PROCESS",
        description="With 1, you state that the API runs as one process. The Query page needs this.",
    )
    web_concurrency: int = Field(
        1,
        validation_alias="WEB_CONCURRENCY",
        ge=1,
        description="How many processes the API runs as. More than one needs a shared database.",
    )
    notebook_kernels: bool = Field(
        False,
        validation_alias="PHLO_NOTEBOOK_KERNELS",
        description=("With 1, notebooks in Observatory can run Python."),
    )
    notebook_kernel_dir: str | None = Field(
        None,
        validation_alias="PHLO_NOTEBOOK_KERNEL_DIR",
        description=(
            "Private folder for running notebooks. Without it, one in the system's temporary folder."
        ),
    )
    notebook_packages: bool = Field(
        False,
        validation_alias="PHLO_NOTEBOOK_PACKAGES",
        description=("With 1, a notebook can list Python packages to install for itself."),
    )
    notebook_gateway_url: str | None = Field(
        None,
        validation_alias="PHLO_NOTEBOOK_GATEWAY_URL",
        description=(
            "Address of the service that runs notebooks, such as http://phlo-notebook-kernels:8890 inside the stack. Without it, notebooks cannot run."
        ),
    )
    notebook_gateway_token_value: str | None = Field(
        None,
        validation_alias="PHLO_NOTEBOOK_GATEWAY_TOKEN",
        description="Bearer token the notebook kernel host requires; generated by phlo services init.",
    )
    notebook_gateway_token_file: str | None = Field(
        None,
        validation_alias="PHLO_NOTEBOOK_GATEWAY_TOKEN_FILE",
        description="File holding the notebook kernel host token; wins over the variable.",
    )
    notebook_schedule_key_value: str | None = Field(
        None,
        validation_alias="PHLO_NOTEBOOK_SCHEDULE_KEY",
        description=(
            "Key that protects notebook schedules from being changed by hand. `phlo services init` makes it. Without it, notebooks cannot have a schedule."
        ),
    )
    notebook_schedule_key_file: str | None = Field(
        None,
        validation_alias="PHLO_NOTEBOOK_SCHEDULE_KEY_FILE",
        description="File holding the notebook schedule key; wins over the variable.",
    )
    catalog_proxy_key_value: str | None = Field(
        None,
        validation_alias="PHLO_CATALOG_PROXY_KEY",
        description=(
            "Key the API signs proxied data catalogue requests with; generated by "
            "phlo services init while the catalogue is enabled."
        ),
    )
    catalog_proxy_key_file: str | None = Field(
        None,
        validation_alias="PHLO_CATALOG_PROXY_KEY_FILE",
        description="File holding the data catalogue proxy key; wins over the variable.",
    )
    notebook_max_rows: int = Field(
        10_000,
        ge=1,
        le=100_000,
        validation_alias="PHLO_NOTEBOOK_MAX_ROWS",
        description="Most rows a notebook Trino cell loads into its kernel.",
    )
    notebook_cell_timeout: int = Field(
        1800,
        ge=10,
        le=6 * 3600,
        validation_alias="PHLO_NOTEBOOK_CELL_TIMEOUT",
        description="Seconds a notebook cell may run before it is interrupted.",
    )
    notebook_output_days: int = Field(
        14,
        ge=1,
        le=365,
        validation_alias="PHLO_NOTEBOOK_OUTPUT_DAYS",
        description="Days a notebook cell's last output is kept for reopening.",
    )
    notebook_schedules: bool = Field(
        False,
        validation_alias="PHLO_NOTEBOOK_SCHEDULES",
        description=("With 1, notebooks run on the schedule saved with them."),
    )
    notebook_git_commit: bool = Field(
        False,
        validation_alias="PHLO_NOTEBOOK_GIT_COMMIT",
        description="With 1, people can commit notebooks to Git from Observatory.",
    )
    notebook_git_protected_branches: str = Field(
        "main,master",
        validation_alias="PHLO_NOTEBOOK_GIT_PROTECTED_BRANCHES",
        description="Comma-separated branches notebooks are never committed to from Observatory.",
    )
    preview_server_limits_configured: bool = Field(
        False,
        validation_alias="PHLO_V1_PREVIEW_SERVER_LIMITS_CONFIGURED",
        description="With 1, you state that the Trino behind the Query page has its own limits on time and memory.",
    )
    staging_single_replica: bool = Field(
        False,
        validation_alias="PHLO_STAGING_SINGLE_REPLICA",
        description="With true, you state that only one copy of the API runs. Promoting code from staging needs this.",
    )

    def notebook_gateway_token(self) -> str | None:
        """The kernel host token, reread from its file on each use so it can rotate."""
        if self.notebook_gateway_token_file:
            try:
                return Path(self.notebook_gateway_token_file).read_text(encoding="utf-8").strip()
            except OSError:
                return None
        return self.notebook_gateway_token_value or None

    def notebook_schedule_key(self) -> str | None:
        """The schedule signing key, at least 32 characters, or ``None``."""
        key = self.notebook_schedule_key_value or None
        if self.notebook_schedule_key_file:
            try:
                key = Path(self.notebook_schedule_key_file).read_text(encoding="utf-8").strip()
            except OSError:
                return None
        return key if key and len(key) >= 32 else None

    def catalog_proxy_key(self) -> str | None:
        """The data catalogue proxy signing key, at least 32 characters, or ``None``."""
        key = self.catalog_proxy_key_value or None
        if self.catalog_proxy_key_file:
            try:
                key = Path(self.catalog_proxy_key_file).read_text(encoding="utf-8").strip()
            except OSError:
                return None
        return key if key and len(key) >= 32 else None

    @field_validator(
        "actions_single_replica",
        "actions_single_process",
        "actions_ref_tag_contract",
        "query_single_replica",
        "query_single_process",
        "preview_server_limits_configured",
        "notebook_kernels",
        "notebook_packages",
        "notebook_schedules",
        "notebook_git_commit",
        mode="before",
    )
    @classmethod
    def _parse_one(cls, value: object) -> bool:
        return value is True or value == "1"

    @field_validator("staging_single_replica", mode="before")
    @classmethod
    def _parse_true(cls, value: object) -> bool:
        return value is True or value == "true"


def get_deployment_settings() -> ApiDeploymentSettings:
    """Read deployment assertions afresh for each request evaluation."""
    return ApiDeploymentSettings()


class ApiProcessSettings(ProcessOverrides):
    """Read process overrides for decoding and validation by the selected API operation."""

    phlo_api_tokens: str | None = Field(
        None,
        validation_alias="PHLO_API_TOKENS",
        description="Tokens that may use the API, as JSON.",
    )
    phlo_maintenance_read_model: str | None = Field(
        None,
        validation_alias="PHLO_MAINTENANCE_READ_MODEL",
        description="The package that reports on maintenance, if you installed more than one.",
    )
    phlo_observability_backend: str | None = Field(
        None,
        validation_alias="PHLO_OBSERVABILITY_BACKEND",
        description="The package that answers questions about monitoring, if you installed more than one.",
    )
    phlo_lineage_sink: str | None = Field(
        None,
        validation_alias="PHLO_LINEAGE_SINK",
        description="The package that stores lineage, if you installed more than one.",
    )
    phlo_v1_branch_check_jobs: str | None = Field(
        None,
        validation_alias="PHLO_V1_BRANCH_CHECK_JOBS",
        description="The jobs that check a branch before it is merged, for each environment, as JSON.",
    )
    phlo_v1_git_review_repository: str | None = Field(
        None,
        validation_alias="PHLO_V1_GIT_REVIEW_REPOSITORY",
        description="The GitHub repository where proposed checks are opened as pull requests. Without it, that is not possible.",
    )
    phlo_v1_git_review_base_branch: str | None = Field(
        None,
        validation_alias="PHLO_V1_GIT_REVIEW_BASE_BRANCH",
        description="The Git branch that proposed checks are merged into.",
    )
    phlo_v1_git_review_token: str | None = Field(
        None,
        validation_alias="PHLO_V1_GIT_REVIEW_TOKEN",
        description="GitHub token that opens pull requests for proposed checks.",
    )
    phlo_v1_maintenance_windows: str | None = Field(
        None,
        validation_alias="PHLO_V1_MAINTENANCE_WINDOWS",
        description="The times when maintenance is planned, as JSON.",
    )
    phlo_promotion_dagster_check_jobs: Annotated[list[str], NoDecode] = Field(
        default_factory=list,
        validation_alias="PHLO_PROMOTION_DAGSTER_CHECK_JOBS",
        description="The three Dagster jobs that must pass before code is promoted, separated by commas, in the order tests, contracts, audits.",
    )
    phlo_promotion_prod_worktree: str | None = Field(
        None,
        validation_alias="PHLO_PROMOTION_PROD_WORKTREE",
        description="Folder with the production version of the code, for promoting code.",
    )
    phlo_promotion_staging_worktree: str | None = Field(
        None,
        validation_alias="PHLO_PROMOTION_STAGING_WORKTREE",
        description="Folder with the staging version of the code, for promoting code.",
    )
    phlo_promotion_prod_ref: str | None = Field(
        None,
        validation_alias="PHLO_PROMOTION_PROD_REF",
        description="The Nessie branch of production, for promoting code. It must be the one in phlo.yaml.",
    )
    phlo_promotion_staging_ref: str | None = Field(
        None,
        validation_alias="PHLO_PROMOTION_STAGING_REF",
        description="The Nessie branch of staging, for promoting code. It must be the one in phlo.yaml.",
    )
    phlo_promotion_dagster_location: str | None = Field(
        None,
        validation_alias="PHLO_PROMOTION_DAGSTER_LOCATION",
        description="The Dagster code location of production, for promoting code. It must be the one in phlo.yaml.",
    )
    phlo_compose_project: str | None = Field(
        None,
        validation_alias="PHLO_COMPOSE_PROJECT",
        description="The name of the Docker Compose project. Without it, Phlo uses COMPOSE_PROJECT_NAME, then works it out.",
    )
    phlo_workflow_wizard_secret: str | None = Field(
        None,
        validation_alias="PHLO_WORKFLOW_WIZARD_SECRET",
        description="Secret that signs the workflows proposed in Observatory. Without it, Phlo makes one and keeps it in the project.",
    )
    phlo_uv_project: str | None = Field(
        None,
        validation_alias="PHLO_UV_PROJECT",
        description="The folder with the pyproject.toml that Observatory installs packages into. Without it, Phlo uses UV_PROJECT, then works it out.",
    )
    phlo_v1_preview_catalogs: str | None = Field(
        None,
        validation_alias="PHLO_V1_PREVIEW_CATALOGS",
        description="The Trino catalogue that the Query page reads in each environment, as JSON.",
    )
    phlo_v1_preview_trino_url: str | None = Field(
        None,
        validation_alias="PHLO_V1_PREVIEW_TRINO_URL",
        description="The https address of the Trino that serves the Query page. It is separate from the one that loads data.",
    )
    phlo_v1_preview_trino_ca_file: str | None = Field(
        None,
        validation_alias="PHLO_V1_PREVIEW_TRINO_CA_FILE",
        description="Certificate file to trust for the Trino that serves the Query page. Without it, the certificates of the system.",
    )
    phlo_v1_preview_trino_password_files: str | None = Field(
        None,
        validation_alias="PHLO_V1_PREVIEW_TRINO_PASSWORD_FILES",
        description="The file with the Query page's password for each environment, as JSON. Phlo reads them again when they change.",
    )
    phlo_v1_preview_state_dir: str | None = Field(
        None,
        validation_alias="PHLO_V1_PREVIEW_STATE_DIR",
        description="Private folder where the API makes the generated local preview Trino's TLS and passwords.",
    )
    phlo_v1_preview_password_key: str | None = Field(
        None,
        validation_alias="PHLO_V1_PREVIEW_PASSWORD_KEY",
        description="Key the generated preview Trino's per-environment passwords are derived from.",
    )
    phlo_v1_preview_trino_password_prod: str | None = Field(
        None,
        validation_alias="PHLO_V1_PREVIEW_TRINO_PASSWORD_PROD",
        description="Password with which the Query page reads production.",
    )
    phlo_v1_preview_trino_password_staging: str | None = Field(
        None,
        validation_alias="PHLO_V1_PREVIEW_TRINO_PASSWORD_STAGING",
        description="Password with which the Query page reads staging.",
    )
    phlo_v1_usage_trino_sources: str | None = Field(
        None,
        validation_alias="PHLO_V1_USAGE_TRINO_SOURCES",
        description="The Trino servers that report which tables were read, as JSON.",
    )

    @field_validator("phlo_promotion_dagster_check_jobs", mode="before")
    @classmethod
    def _check_jobs(cls, value: object) -> object:
        return [part.strip() for part in value.split(",")] if isinstance(value, str) else value


def get_process_settings() -> ApiProcessSettings:
    """Read API process overrides afresh without loading project dotenv files."""
    return ApiProcessSettings()


_READER = "PHLO_API_READER_"


def api_readers() -> dict[str, str]:
    """The tools that read tables through the API, each with its token.

    A tool hands its token over in its ``client_settings``, so the API need not know which
    tools there are.
    """
    return {
        name.removeprefix(_READER).lower(): token
        for name, token in os.environ.items()
        if name.startswith(_READER) and token
    }
