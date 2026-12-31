"""Validated project configuration shared by domain and application consumers."""

from __future__ import annotations

import json
import time
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import yaml
from pydantic import TypeAdapter, ValidationError

from phlo.config.cache import project_root_cached
from phlo.config.env import resolve_project_root
from phlo.config.process import get_process_settings
from phlo.config.project_file import (
    PROJECT_FILE,
    read_project_document,
    read_project_files,
    settings_or_empty,
)
from phlo.config_schema import (
    ApiAuthorizationConfig,
    BackupConfig,
    EnvironmentId,
    EnvironmentTarget,
    InfrastructureConfig,
    ProjectConfig,
    SchedulesConfig,
    WapConfig,
    validate_environment_targets,
)
from phlo.logging_context import get_logger

logger = get_logger(__name__)


class ProjectConfigError(ValueError):
    """The project configuration violates a core-owned schema."""


def _default_project_root() -> Path:
    """Resolve the default project root from environment or current working directory."""
    project_root = get_process_settings().phlo_project_path
    if project_root:
        raw_path = Path(project_root)
        if ".." in raw_path.parts:
            logger.warning(
                "project_path_traversal_rejected",
                raw=project_root,
                reason="path_traversal_sequence",
            )
            raise ValueError(f"PHLO_PROJECT_PATH contains path traversal: {project_root}")
        return raw_path.resolve()
    return Path.cwd()


_read_older_format_in_memory = False


@contextmanager
def read_older_format_in_memory() -> Generator[None, None, None]:
    """Read an older phlo.yaml format as its migrated form inside this block.

    Only ``phlo upgrade`` uses this: its plan reviews generated files against
    the rewrite apply will make, and apply and rollback read the project with
    this release while ``phlo.yaml`` is still (or again) in the older format.
    Everything else refuses an older format that needs rewriting rather than
    guessing.
    """
    global _read_older_format_in_memory
    previous = _read_older_format_in_memory
    _read_older_format_in_memory = True
    clear_config_cache()
    try:
        yield
    finally:
        _read_older_format_in_memory = previous
        clear_config_cache()


def as_current_format(document: dict[str, Any]) -> dict[str, Any]:
    """Refuse a phlo.yaml whose format this release reads differently."""
    from phlo.config.migrations import (
        CURRENT_FORMAT_VERSION,
        FORMAT_KEY,
        STEPS,
        ConfigFormatError,
        format_version,
        migrate_document,
    )

    try:
        version = format_version(document)
    except ConfigFormatError as exc:
        raise ProjectConfigError(str(exc)) from exc
    if version > CURRENT_FORMAT_VERSION:
        raise ProjectConfigError(
            f"phlo.yaml is format {version}, written by a newer phlo; this release reads "
            f"format {CURRENT_FORMAT_VERSION}"
        )
    if version == CURRENT_FORMAT_VERSION:
        return document
    migrated = migrate_document(document)
    unchanged = {key: value for key, value in migrated.items() if key != FORMAT_KEY} == {
        key: value for key, value in document.items() if key != FORMAT_KEY
    }
    # An older file that means the same in this format is read as it is.
    if unchanged:
        return document
    if _read_older_format_in_memory:
        return migrated
    changes = "; ".join(
        step.summary
        for step in STEPS
        if step.version > version and step.transform(document) != document
    )
    raise ProjectConfigError(
        f"phlo.yaml is format {version} and needs rewriting for this release ({changes}); "
        "run `phlo migrate config` to review the change and `phlo migrate config --write` "
        "to make it (phlo upgrade apply does this for you)"
    )


@project_root_cached
def load_project_model(project_root: Path) -> ProjectConfig:
    """Read and validate phlo.yaml once for all core configuration consumers."""
    return project_model_now(project_root)


def project_model_now(project_root: Path) -> ProjectConfig:
    """The same as phlo.yaml is this moment, for a process that outlives a change to it."""
    started = time.perf_counter()
    config_path = project_root / "phlo.yaml"
    logger.debug(
        "project_config_load_started",
        project_root=str(project_root),
        path=str(config_path),
    )

    if not config_path.exists():
        logger.debug(
            "project_config_load_completed",
            source="default",
            reason="missing_file",
            elapsed_ms=round((time.perf_counter() - started) * 1000, 2),
        )
        return ProjectConfig()

    try:
        project_config = read_project_document(project_root)
    except yaml.YAMLError as exc:
        logger.error("invalid_phlo_yaml", path=str(config_path), error=str(exc))
        raise ProjectConfigError(str(exc)) from exc

    if not project_config:
        return ProjectConfig()
    project_config = as_current_format(project_config)
    try:
        validated = ProjectConfig.model_validate(project_config)
    except ValidationError as exc:
        files = read_project_files(project_root)

        def described(loc: tuple[Any, ...]) -> str:
            file = files.file_of(loc)
            return ".".join(map(str, loc)) + ("" if file == PROJECT_FILE else f" (in {file})")

        fields = ", ".join(
            described(error["loc"]) if error["loc"] else error["msg"] for error in exc.errors()
        )
        raise ProjectConfigError(f"Invalid phlo.yaml fields: {fields}") from exc

    logger.debug(
        "project_config_load_completed",
        source="file",
        key_count=len(project_config),
        elapsed_ms=round((time.perf_counter() - started) * 1000, 2),
    )
    return validated


@project_root_cached
def load_project_config(project_root: Path) -> dict[str, Any]:
    """Legacy dictionary adapter over the validated project model."""
    model = load_project_model(project_root)
    payload = model.model_dump(exclude_unset=True)
    if "services" in payload:
        services = model.services.overrides
        payload["services"] = {
            name: service.model_dump(exclude_unset=True) for name, service in services.items()
        }
        for name, service in services.items():
            if service.type == "installed":
                payload["services"][name].pop("type", None)
        for key in ("enabled", "disabled"):
            value = getattr(model.services, key)
            if value is not None:
                payload["services"][key] = value
    return payload


@project_root_cached
def load_infrastructure_config(project_root: Path) -> InfrastructureConfig:
    """Load infrastructure configuration from phlo.yaml."""
    started = time.perf_counter()
    logger.debug("infrastructure_config_load_started", project_root=str(project_root))

    try:
        project_config = load_project_config(project_root)
        if not project_config:
            logger.debug(
                "infrastructure_config_load_completed",
                source="default",
                reason="missing_project_config",
                services_count=0,
                elapsed_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            return InfrastructureConfig()

        infra_config_data = load_project_model(project_root).infrastructure

        if not infra_config_data:
            logger.debug(
                "infrastructure_config_load_completed",
                source="default",
                reason="missing_infrastructure_section",
                services_count=0,
                elapsed_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            return InfrastructureConfig()
        config = infra_config_data
        logger.debug(
            "infrastructure_config_load_completed",
            source="file",
            services_count=len(config.services),
            elapsed_ms=round((time.perf_counter() - started) * 1000, 2),
        )
        return config

    except ValidationError as exc:
        logger.error(
            "invalid_infrastructure_config",
            path=str(project_root / "phlo.yaml"),
            error=str(exc),
        )
        raise


@project_root_cached
def runs_without_containers(project_root: Path | None = None) -> bool:
    """Whether the project's services are processes on this machine, not containers.

    A file that cannot be read says nothing about this; whoever needs the rest of it
    reports what is wrong.
    """
    root = _default_project_root() if project_root is None else project_root
    infrastructure = settings_or_empty(root).get("infrastructure")
    return isinstance(infrastructure, dict) and infrastructure.get("container_backend") == "none"


@project_root_cached
def load_wap_config(project_root: Path | None = None) -> WapConfig:
    """Load the project-level WAP policy from ``phlo.yaml``.

    Keeping this separate from infrastructure configuration makes the policy
    available to both the host CLI and the Dagster process running in ``/app``.
    """
    root = project_root or _default_project_root()
    return load_project_model(root).wap


def project_timezone(project_root: Path | None = None) -> ZoneInfo:
    """The time zone of the project's days and schedules: ``timezone`` in phlo.yaml, or UTC."""
    root = project_root or _default_project_root()
    return ZoneInfo(load_project_model(root).timezone)


def load_schedules_config(project_root: Path | None = None) -> SchedulesConfig:
    """The project's ``schedules:`` block; absent means its defaults."""
    root = project_root or _default_project_root()
    return load_project_model(root).schedules


@project_root_cached
def load_backup_config(project_root: Path | None = None) -> BackupConfig:
    """Load the project's ``backup:`` block; absent means local backups only."""
    root = project_root or _default_project_root()
    return load_project_model(root).backup


def get_project_name_from_config(project_root: Path | None = None) -> str | None:
    """Get project name from phlo.yaml."""
    if project_root is None:
        project_root = _default_project_root()

    return load_project_model(project_root).name


def get_capability_defaults_from_config(project_root: Path | None = None) -> dict[str, str]:
    """Return capability defaults declared in phlo.yaml.

    Invalid entries fail during project-model validation. An ``object_store``
    block selects its provider as the ``object_store`` default too, so one
    setting picks the bucket for the stack's services and for phlo's own code.
    """
    model = load_project_model(project_root)
    defaults = dict(model.capabilities.defaults)
    if model.object_store is not None:
        defaults["object_store"] = model.object_store.provider
    return defaults


def get_service_selection_from_config(
    project_root: Path | None = None,
) -> tuple[set[str], set[str]]:
    """Return the service names the active project's phlo.yaml switches on and off."""
    return get_enabled_disabled_service_names(
        load_project_config(resolve_project_root(project_root))
    )


def configured_role_providers(config: Mapping[str, Any] | None) -> dict[str, str]:
    """Return the service providers phlo.yaml picks for roles, keyed by role.

    Only ``object_store`` is chosen this way: its block names the provider
    (``object_store: {provider: s3, ...}``), which then replaces every other
    provider of the role, the bundled MinIO included.
    """
    block = (config or {}).get("object_store")
    if isinstance(block, Mapping) and isinstance(block.get("provider"), str):
        return {"object_store": str(block["provider"]).strip()}
    return {}


def get_authentication_config(project_root: Path | None = None) -> dict[str, Any]:
    """Return the root-level authentication config from phlo.yaml.

    Expected shape:

        authentication:
          provider: proxy
          proxy:
            trusted_proxies:
              - 127.0.0.1/32

    Returns {} when unconfigured; raises ValueError when the block is not a
    mapping.
    """
    if project_root is None:
        project_root = _default_project_root()

    auth_config = load_project_model(project_root).authentication
    if auth_config is None:
        return {}
    return auth_config.model_dump(exclude_unset=True)


def get_regulated_config(project_root: Path | None = None) -> bool | None:
    """Return the root-level regulated mode setting from phlo.yaml.

    Expected shape:

        regulated: true

    Returns True/False when configured, otherwise None; raises ValueError
    when the value is not a boolean.
    """
    if project_root is None:
        project_root = _default_project_root()

    return load_project_model(project_root).regulated


def get_api_audit_config(project_root: Path | None = None) -> bool:
    """Return whether phlo.yaml opts in to durable API audit.

    Expected shape:

        api:
          audit: true
    """
    if project_root is None:
        project_root = _default_project_root()
    project = load_project_model(project_root)
    return bool(project.api is not None and project.api.audit)


def get_second_factor_config(project_root: Path | None = None) -> bool:
    """Return whether phlo.yaml asks for a second sign-in factor for the most careful changes.

    Expected shape:

        api:
          second_factor: true
    """
    if project_root is None:
        project_root = _default_project_root()
    project = load_project_model(project_root)
    return bool(project.api is not None and project.api.second_factor)


def get_authentication_provider_config(project_root: Path | None = None) -> str | None:
    """Return the configured authentication provider name from phlo.yaml.

    Expected shape:

        authentication:
          provider: proxy

    Returns None when unconfigured; raises ValueError when the provider is
    empty or invalid.
    """
    if project_root is None:
        project_root = _default_project_root()

    auth_config = get_authentication_config(project_root)
    if not auth_config:
        return None

    provider = auth_config.get("provider")
    if provider is None:
        return None
    if not isinstance(provider, str):
        raise ValueError("phlo.yaml authentication.provider must be a string")

    normalized = provider.strip()
    if not normalized:
        raise ValueError("phlo.yaml authentication.provider cannot be empty")
    return normalized


def get_configured_authentication_provider_name(project_root: Path | None = None) -> str | None:
    """Return the one authentication provider that is selected.

    A project and an environment that name different ones are refused, so that
    the check at startup and every request use the same. While ``phlo share``
    gives a project without sign-in an address, its own sign-in is used.
    """
    from phlo.config.sharing import PROVIDER, shared

    root = _default_project_root() if project_root is None else project_root
    provider = get_process_settings().get("PHLO_AUTHENTICATION_PROVIDER", "").strip()
    configured = (get_authentication_provider_config(project_root) or "").strip()
    selections = [
        ("PHLO_AUTHENTICATION_PROVIDER", provider),
        ("phlo.yaml authentication.provider", configured),
    ]
    selected = [(source, value) for source, value in selections if value]
    if selected and any(value.lower() != selected[0][1].lower() for _, value in selected[1:]):
        raise ValueError(
            "Conflicting authentication settings: provider selection must match across "
            "environment and phlo.yaml"
        )
    chosen = selected[0][1] if selected else None
    if shared(root) is None:
        return chosen
    if chosen is not None and chosen.lower() != "static":
        raise ValueError(
            f"Conflicting authentication settings: this project signs people in with {chosen}, "
            "and phlo share does too. Run phlo share off."
        )
    return PROVIDER


def get_environment_targets(project_root: Path | None = None) -> dict[str, EnvironmentTarget]:
    """Resolve deployed targets from YAML or a legacy runtime override, never merge.

    A nonempty PHLO_V1_ENVIRONMENTS is an explicit full replacement. A YAML
    default must still exist in that replacement. Empty/missing configuration
    fails closed rather than inventing a target from a catalogue branch.
    """
    project = load_project_model(project_root)
    raw = get_process_settings().get("PHLO_V1_ENVIRONMENTS", "")
    targets = (
        TypeAdapter(dict[EnvironmentId, EnvironmentTarget]).validate_python(json.loads(raw))
        if raw
        else project.environments
    )
    if not targets:
        raise ValueError("Configure environments in phlo.yaml")
    validate_environment_targets(targets)
    if project.default_environment is not None and project.default_environment not in targets:
        raise ValueError("default_environment is absent from the runtime environment map")
    return targets


def get_default_environment(project_root: Path | None = None) -> str:
    """Return the explicit default or the first configured target, even during outage."""
    targets = get_environment_targets(project_root)
    return load_project_model(project_root).default_environment or next(iter(targets))


# What `phlo init`'s local onboarding calls the one environment it declares.
LOCAL_ENVIRONMENT = "sandbox"
_LIVE_REF = "main"


def _declares_environments(project_root: Path | None) -> bool:
    return bool(
        load_project_model(project_root).environments
        or get_process_settings().get("PHLO_V1_ENVIRONMENTS")
    )


def get_default_environment_ref(project_root: Path | None = None) -> tuple[str, str]:
    """The default environment's name and the ref it reads and publishes to.

    A project that declares no environments, such as a stack without services,
    has its one local lake and nothing else to mistake it for.
    """
    if not _declares_environments(project_root):
        return LOCAL_ENVIRONMENT, _LIVE_REF
    name = get_default_environment(project_root)
    return name, get_environment_targets(project_root)[name].nessie_ref


def get_configured_authorization_backend_name(project_root: Path | None = None) -> str | None:
    """Return the one runtime authorization backend selection.

    Environment and project configuration are separate inputs to startup, so
    disagreement must fail rather than letting validation inspect one backend
    while enforcement silently resolves another.
    """
    from_config = get_api_authorization_config(project_root)
    configured = (from_config.backend if from_config and from_config.backend else "").strip()
    from_env = get_process_settings().get("PHLO_AUTHORIZATION_BACKEND", "").strip()
    if from_env and configured and from_env.lower() != configured.lower():
        raise ValueError(
            "Conflicting authorization settings: PHLO_AUTHORIZATION_BACKEND and "
            "phlo.yaml authorization backend must match"
        )
    return from_env or configured or None


def get_api_authorization_config(project_root: Path | None = None) -> ApiAuthorizationConfig | None:
    """Return validated phlo-api authorization settings from phlo.yaml.

    Precedence inside phlo.yaml is:
    1. infrastructure.services.phlo-api.authorization
    2. services.phlo-api.authorization
    3. api.authorization
    """
    project = load_project_model(project_root)
    for overrides in (project.infrastructure.services, project.services.overrides):
        service = overrides.get("phlo-api")
        if service is not None and service.authorization is not None:
            return service.authorization
    return project.api.authorization if project.api is not None else None


def clear_config_cache() -> None:
    """Clear the configuration cache."""
    load_project_model.cache_clear()
    load_project_config.cache_clear()
    load_infrastructure_config.cache_clear()
    load_wap_config.cache_clear()
    load_backup_config.cache_clear()
    runs_without_containers.cache_clear()


def _clean_service_name(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip()
    return normalized or None


def _service_names_from_list(value: object) -> set[str]:
    if not isinstance(value, list):
        return set()
    return {normalized for name in value if (normalized := _clean_service_name(name)) is not None}


def get_enabled_disabled_service_names(config: dict | None) -> tuple[set[str], set[str]]:
    """Return the names of the services that phlo.yaml turns on and off.

    Supports both state formats:
    - list form: ``services.enabled`` / ``services.disabled``
    - mapping form: ``services.<name>.enabled: true|false``, also under
      ``infrastructure.services``, which wins

    A service named both ways is disabled, as in the generated stack.
    """
    if not isinstance(config, dict):
        return set(), set()

    services_config = config.get("services", {})
    if not isinstance(services_config, dict):
        return set(), set()

    enabled_names = _service_names_from_list(services_config.get("enabled"))
    disabled_names = _service_names_from_list(services_config.get("disabled"))

    infrastructure = config.get("infrastructure")
    wins = infrastructure.get("services") if isinstance(infrastructure, dict) else None
    mappings = dict(services_config)
    for name, service_config in (wins if isinstance(wins, dict) else {}).items():
        if isinstance(service_config, dict) and "enabled" in service_config:
            mappings[name] = service_config

    for name, service_config in mappings.items():
        if not isinstance(service_config, dict):
            continue
        normalized_name = _clean_service_name(name)
        if not normalized_name:
            continue
        if service_config.get("enabled") is False:
            disabled_names.add(normalized_name)
        elif service_config.get("enabled") is True:
            enabled_names.add(normalized_name)

    enabled_names.difference_update(disabled_names)
    return enabled_names, disabled_names
