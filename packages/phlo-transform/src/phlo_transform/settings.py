"""Settings for the phlo-transform provider package.

All values are optional so a project works with zero configuration once the
CLI binary is on ``PATH`` or installed into ``.phlo/bin``. Environment names
follow the ``PHLO_TRANSFORM_*`` prefix used by the CLI itself.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from phlo.config.base import BaseConfig
from phlo.config.env import load_project_env, resolve_project_root
from phlo.exceptions import PhloCapabilitySetupError
from pydantic import AliasChoices, Field, ValidationError, field_validator

if TYPE_CHECKING:
    from pathlib import Path


class TransformSettings(BaseConfig):
    """Configuration for locating and running the phlo-transform engine."""

    binary: str | None = Field(
        default=None,
        validation_alias=AliasChoices("PHLO_TRANSFORM_BIN"),
        description="The phlo-transform program to use. Wins over the project's own and over PATH.",
    )
    root: str | None = Field(
        default=None,
        validation_alias=AliasChoices("PHLO_TRANSFORM_ROOT"),
        description="Folder that has phlo.toml. Without it, phlo looks for it.",
    )
    adapter: str | None = Field(
        default=None,
        validation_alias=AliasChoices("PHLO_TRANSFORM_ADAPTER"),
        description="The engine that runs the models: trino or duckdb. Without it, the project's query engine.",
    )
    duckdb_path: str | None = Field(
        default=None,
        validation_alias=AliasChoices("PHLO_TRANSFORM_DUCKDB_PATH"),
        description="DuckDB file to use when the engine is duckdb.",
    )
    trino_endpoint: str | None = Field(
        default=None,
        validation_alias=AliasChoices("PHLO_TRANSFORM_TRINO_ENDPOINT"),
        description="Address of Trino. Without it, the project's own.",
    )
    trino_user: str | None = Field(
        default=None,
        validation_alias=AliasChoices("PHLO_TRANSFORM_TRINO_USER"),
        description="Trino user name.",
    )
    trino_password: str | None = Field(
        default=None,
        validation_alias=AliasChoices("PHLO_TRANSFORM_TRINO_PASSWORD"),
        description="Password for Trino. Do not write it in a file that goes in Git.",
    )
    trino_catalog: str | None = Field(
        default=None,
        validation_alias=AliasChoices("PHLO_TRANSFORM_TRINO_CATALOG"),
        description="The Trino catalogue that models are written to. Without it, the project's own.",
    )
    trino_schema: str | None = Field(
        default=None,
        validation_alias=AliasChoices("PHLO_TRANSFORM_TRINO_SCHEMA"),
        description="Trino session schema.",
    )
    jobs: int = Field(
        default=4,
        ge=1,
        validation_alias=AliasChoices("PHLO_TRANSFORM_JOBS"),
        description="How many models are built at the same time.",
    )
    group_execution: bool = Field(
        default=True,
        validation_alias=AliasChoices("PHLO_TRANSFORM_GROUP_EXECUTION"),
        description="With true, models are built together, which is faster. With false, each model is a step of its own.",
    )
    asset_key: str = Field(
        default="leaf",
        validation_alias=AliasChoices("PHLO_TRANSFORM_ASSET_KEY"),
        description=(
            "How assets are named after models: leaf uses only the last part of the name, as dbt does, and logical uses the whole name."
        ),
    )
    state_url: str | None = Field(
        default=None,
        validation_alias=AliasChoices("PHLO_STATE_URL"),
        description=(
            "Where the engine remembers what it built: a SQLite file or a postgresql:// address; "
            "a file in the project when unset."
        ),
    )
    timeout_seconds: float = Field(
        default=900.0,
        gt=0,
        validation_alias=AliasChoices("PHLO_TRANSFORM_TIMEOUT_SECONDS"),
        description="How long one phlo-transform command may take, in seconds.",
    )

    @field_validator("asset_key")
    @classmethod
    def _known_asset_key(cls, value: str) -> str:
        mode = value.strip().lower()
        if mode not in {"leaf", "logical"}:
            raise ValueError("must be 'leaf' or 'logical'")
        return mode


_ENV_KEYS = (
    "PHLO_TRANSFORM_BIN",
    "PHLO_TRANSFORM_ROOT",
    "PHLO_TRANSFORM_ADAPTER",
    "PHLO_TRANSFORM_DUCKDB_PATH",
    "PHLO_TRANSFORM_TRINO_ENDPOINT",
    "PHLO_TRANSFORM_TRINO_USER",
    "PHLO_TRANSFORM_TRINO_PASSWORD",
    "PHLO_TRANSFORM_TRINO_CATALOG",
    "PHLO_TRANSFORM_TRINO_SCHEMA",
    "PHLO_TRANSFORM_JOBS",
    "PHLO_TRANSFORM_GROUP_EXECUTION",
    "PHLO_TRANSFORM_ASSET_KEY",
    "PHLO_TRANSFORM_TIMEOUT_SECONDS",
    "PHLO_STATE_URL",
)


def get_settings(project_root: Path | str | None = None) -> TransformSettings:
    """Return provider settings for a project root.

    ``phlo.yaml`` ``env:`` values are part of the project environment layered
    over ``.phlo/.env`` files, so they are read here too; a project can point
    at its workspace without exporting a shell variable.
    """

    root = resolve_project_root(project_root)
    env = load_project_env(root)
    values = {key: env[key] for key in _ENV_KEYS if env.get(key)}
    try:
        return TransformSettings.model_validate(values)
    except ValidationError as exc:
        # The project's models depend on it, so this must not pass as an
        # optional provider that is not set up.
        raise PhloCapabilitySetupError(
            capability="transform",
            required=True,
            message="; ".join(
                f"{error['loc'][0]}: {error['msg'].removeprefix('Value error, ')}, "
                f"but it is '{error['input']}'"
                for error in exc.errors()
            ),
            suggestions=["Correct it in phlo.yaml, .phlo/.env or the shell, or take it out"],
        ) from None


__all__ = ["TransformSettings", "get_settings"]
