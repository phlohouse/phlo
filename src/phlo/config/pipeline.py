"""Pipeline settings loaded from ``phlo.yaml`` and local environment overrides.

For a namespace, ``settings.<namespace>`` is laid over the shared ``settings``. A block that
is not a mapping raises PipelineSettingsError.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any, overload

from pydantic import BaseModel, ValidationError

from phlo.config.env import load_project_env
from phlo.config.project import load_project_config


class PipelineSettingsError(ValueError):
    """Raised when pipeline settings cannot be validated."""


def _settings_defaults(project_config: dict[str, Any], namespace: str | None) -> dict[str, Any]:
    # Values of the shared block count for every namespace, and the block of the
    # namespace replaces them by key.
    settings_config = project_config.get("settings", {})
    if settings_config is None:
        settings_config = {}
    if not isinstance(settings_config, dict):
        raise PipelineSettingsError("phlo.yaml settings must be a mapping")

    if namespace is None:
        return dict(settings_config)

    values = {key: value for key, value in settings_config.items() if not isinstance(value, dict)}

    namespace_defaults = settings_config.get(namespace, {})
    if namespace_defaults is None:
        namespace_defaults = {}
    if not isinstance(namespace_defaults, dict):
        raise PipelineSettingsError(f"phlo.yaml settings.{namespace} must be a mapping")
    values.update(namespace_defaults)

    return values


def _normalized_key(value: str) -> str:
    return value.lower().replace("-", "_")


def _field_names(schema: type[BaseModel] | None, values: dict[str, Any]) -> set[str]:
    if schema is not None:
        return set(schema.model_fields)
    return {_normalized_key(key) for key in values}


def _env_overrides(
    project_root: Path,
    namespace: str | None,
    field_names: set[str],
) -> dict[str, str]:
    normalized_env = {
        _normalized_key(key): value for key, value in load_project_env(project_root).items()
    }
    # A setting's own name counts in the project's files. A shell has a PATH, a USER and
    # many more that have nothing to do with a setting called the same.
    own_env = {
        _normalized_key(key): value
        for key, value in load_project_env(project_root, include_os=False).items()
    }
    overrides: dict[str, str] = {}

    for field_name in field_names:
        candidates = [f"phlo_settings__{field_name}"]
        if namespace:
            normalized_namespace = _normalized_key(namespace)
            candidates.extend(
                [
                    f"{normalized_namespace}_{field_name}",
                    f"phlo_settings__{normalized_namespace}__{field_name}",
                ]
            )
        if field_name in own_env:
            overrides[field_name] = own_env[field_name]
        # Candidates are ordered least to most qualified, and later matches
        # overwrite earlier ones: the fully qualified
        # phlo_settings__<namespace>__<field> spelling wins when present.
        for candidate in candidates:
            if candidate in normalized_env:
                overrides[field_name] = normalized_env[candidate]

    return overrides


def _format_validation_error(namespace: str | None, exc: ValidationError) -> PipelineSettingsError:
    missing = [
        ".".join(str(part) for part in error["loc"])
        for error in exc.errors()
        if error.get("type") == "missing"
    ]
    scope = f" for namespace '{namespace}'" if namespace else ""
    if missing:
        return PipelineSettingsError(
            f"pipeline settings missing required value{scope}: {', '.join(missing)}"
        )
    return PipelineSettingsError(f"pipeline settings invalid{scope}: {exc}")


@overload
def pipeline_settings[SchemaT: BaseModel](
    namespace: str | None = None,
    *,
    schema: type[SchemaT],
    project_root: Path | None = None,
) -> SchemaT: ...


@overload
def pipeline_settings(
    namespace: str | None = None,
    *,
    schema: None = None,
    project_root: Path | None = None,
) -> SimpleNamespace: ...


def pipeline_settings[SchemaT: BaseModel](
    namespace: str | None = None,
    *,
    schema: type[SchemaT] | None = None,
    project_root: Path | None = None,
) -> SchemaT | SimpleNamespace:
    """Return pipeline settings from committed defaults plus local overrides.

    Defaults are read from the root ``settings`` block in ``phlo.yaml``. When a
    namespace is supplied, ``settings.<namespace>`` is laid over the shared settings.
    The project's environment files override committed defaults, by the setting's own name
    or as ``PHLO_SETTINGS__<NAME>``. OS environment variables do too, but only as
    ``PHLO_SETTINGS__<NAME>``, ``PHLO_SETTINGS__<NAMESPACE>__<NAME>`` or
    ``<NAMESPACE>_<NAME>``.
    """
    root = project_root or Path.cwd()
    project_config = load_project_config(root)
    values = _settings_defaults(project_config, namespace)
    values.update(_env_overrides(root, namespace, _field_names(schema, values)))

    if schema is None:
        return SimpleNamespace(**values)

    try:
        return schema.model_validate(values)
    except ValidationError as exc:
        raise _format_validation_error(namespace, exc) from exc


settings = pipeline_settings
