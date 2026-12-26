"""Base configuration classes for Phlo.

This module provides the foundational configuration infrastructure used across
all Phlo components. It defines the base configuration class with common
settings for environment variable loading and validation.
"""

from collections.abc import Mapping
from typing import ClassVar

from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict
from pydantic_settings.sources import EnvSettingsSource

from phlo.config.env import parse_project_config_env, resolve_project_root, use_project_root
from phlo.config.project_secrets import settings_layers


class ProjectFilesSettingsSource(EnvSettingsSource):
    """The project's generated settings and its secrets, wherever it keeps them.

    Read by phlo rather than by pydantic, whose reader fills in ``$NAME`` from other
    variables, so that a password is the same in a setting as in a service.
    """

    def _load_env_vars(self) -> Mapping[str, str | None]:
        result: dict[str, str | None] = {}
        for values in settings_layers(resolve_project_root() / ".phlo"):
            result.update(_settings_values(self, values))
        return result


class ProjectConfigSettingsSource(EnvSettingsSource):
    """The ``env:`` block of the project's ``phlo.yaml``.

    ``phlo services init`` copies the block into ``.phlo/.env``, but a project
    that needs no services never runs it. Read last, so the generated files win,
    as they do in ``load_project_env``. Containers and ``load_project_env`` take
    names as they are written, so only a setting's real, upper-case name counts.
    """

    def _load_env_vars(self) -> Mapping[str, str | None]:
        written = parse_project_config_env(resolve_project_root())
        return _settings_values(
            self, {name: value for name, value in written.items() if name == name.upper()}
        )


def _settings_values(source: EnvSettingsSource, values: Mapping[str, str]) -> dict[str, str | None]:
    """Return ``values`` as ``source`` would read them from the process environment."""
    result: dict[str, str | None] = {}
    for key, value in values.items():
        if source.env_ignore_empty and value == "":
            continue
        parsed = None if value == source.env_parse_none_str else value
        result[key if source.case_sensitive else key.lower()] = parsed
    return result


class BaseConfig(BaseSettings):
    """Base configuration class with common settings for all config domains.

    Standardized foundation for all Phlo configuration classes: loads
    environment variables, the project's secrets, `.phlo/.env` and the `env:`
    block of `phlo.yaml` with case-insensitive matching, ignoring extra fields. Project env files
    are selected per instance via ``_project_root``.

    Example:
        ```python
        from phlo.config.base import BaseConfig
        from pydantic import Field

        class DatabaseConfig(BaseConfig):
            postgres_host: str = Field(default="localhost")
            postgres_port: int = Field(default=5432)
        ```

    """

    # They have an order of their own, so ``source_cache.fall_back_on`` leaves these models out.
    reads_project_files: ClassVar[bool] = True

    model_config = SettingsConfigDict(
        env_file=None,
        case_sensitive=False,
        extra="ignore",
    )

    def __init__(self, _project_root=None, **values):
        """Load settings from the selected project's generated environment files.

        ``_project_root`` is intentionally an initialization-only argument so
        callers and tests can select a project without changing process-wide
        working-directory state. When omitted, ``PHLO_PROJECT_PATH`` is used,
        followed by the current working directory for CLI compatibility.
        """
        project_root = resolve_project_root(_project_root)
        with use_project_root(project_root):
            super().__init__(**values)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Add the project's decrypted secrets, and the ``env:`` block of its ``phlo.yaml``."""
        return (
            init_settings,
            env_settings,
            ProjectFilesSettingsSource(settings_cls),
            dotenv_settings,
            ProjectConfigSettingsSource(settings_cls),
            file_secret_settings,
        )
