"""Framework definitions builder for Phlo-Dagster projects.

Primary entry point for building Dagster Definitions in Phlo projects: loads
configuration and logging, discovers user workflows from the configured
``workflows/`` directory, merges in Dagster extensions collected from plugins
(via the ``phlo.plugins.dagster`` entry point group), adds WAP sensors when
the catalog capability supports a WAP strategy (each tick honours the current
``wap`` policy), and ensures core resources such as Trino. WAP sensors require
a ``VersionedCatalog`` or ``SnapshotPromotionCatalog`` provider; incompatible
or unavailable providers log warnings instead of raising.

Executor selection honors the ``PHLO_FORCE_IN_PROCESS_EXECUTOR`` and
``PHLO_FORCE_MULTIPROCESS_EXECUTOR`` overrides first, then falls back to
the ``PHLO_HOST_PLATFORM`` setting and finally ``platform.system()``.
Darwin/macOS hosts default to the in-process executor because multiprocess
execution crashes (SIGBUS) under Docker Desktop/Colima on macOS.

The module exposes ``build_definitions()`` as the programmatic entry point
and a global ``defs`` instance that Dagster loads via ``workspace.yaml``
(``load_from: - python_module: phlo_dagster.framework.definitions``).

Example:
    Basic usage::

        from phlo_dagster.framework.definitions import build_definitions

        defs = build_definitions()

    Custom workflows path::

        defs = build_definitions(workflows_path="custom_workflows")
"""

from __future__ import annotations

import platform
from pathlib import Path
from typing import Any

import dagster as dg
from phlo.capabilities.interfaces import SnapshotPromotionCatalog, VersionedCatalog
from phlo.capabilities.registry import get_capability_registry
from phlo.capabilities.resolver import resolve_capability
from phlo.config.env import resolve_project_root
from phlo.config.process import get_process_settings
from phlo.exceptions import PhloCapabilitySetupError
from phlo.logging import get_logger, setup_logging

from phlo_dagster import startup_gc
from phlo_dagster.asset_diagnostics import merge_definitions_with_duplicate_diagnostics
from phlo_dagster.framework import assembly
from phlo_dagster.framework.asset_check_inventory import add_asset_check_inventory
from phlo_dagster.framework.discovery import discover_user_workflows
from phlo_dagster.framework.schema_contracts import maybe_refresh_contracts
from phlo_dagster.incident_sensor import phlo_incident_signal_sensor
from phlo_dagster.run_end import noting_run_end
from phlo_dagster.settings import get_settings
from phlo_dagster.step_threads import step_thread_executor

logger = get_logger(__name__)


def _ensure_core_resources(definitions: Any) -> Any:
    resources = dict(definitions.resources or {})
    if "trino" not in resources:
        trino_resource = _default_trino_resource()
        if trino_resource is not None:
            resources["trino"] = trino_resource
    if resources == (definitions.resources or {}):
        return definitions
    return dg.Definitions.merge(definitions, dg.Definitions(resources=resources))


def _default_trino_resource() -> Any | None:
    # Only auto-wire a trino resource if a provider has already registered one.
    registry = get_capability_registry()
    for resource in registry.list("resource"):
        if resource.name == "trino":
            return resource.resource
    return None


def _collect_wap_definitions() -> dg.Definitions | None:
    """Load WAP sensors when a catalog capability matching the strategy is available.

    The shared code server builds definitions once, so neither ``wap.enabled``
    nor ``wap.strategy`` gates registration: each sensor tick re-reads both and
    skips when WAP is disabled or the strategy selects another sensor. Changing
    either in ``phlo.yaml`` therefore needs no code reload. Registration only
    requires a catalog that supports some WAP strategy.
    """
    resolution = resolve_capability("catalog")
    if resolution is None:
        return None

    support = resolution.support
    provider = resolution.provider
    # Snapshot promotion catalogs deliberately do not implement branch
    # semantics; they must expose snapshot-based release promotion instead.
    branch_ok = (
        support.supports_refs
        and support.supports_promote
        and isinstance(provider, VersionedCatalog)
    )
    snapshot_ok = (
        support.supports_promote
        and support.supports_snapshots
        and isinstance(provider, SnapshotPromotionCatalog)
    )
    if not (branch_ok or snapshot_ok):
        if support.supports_promote and (support.supports_refs or support.supports_snapshots):
            logger.warning(
                "dagster_wap_catalog_provider_incompatible",
                capability_name=resolution.name,
                provider_type=type(provider).__name__,
            )
        return None

    try:
        from phlo_dagster.wap_sensors import get_wap_definitions
    except Exception:
        logger.warning(
            "dagster_wap_definitions_unavailable",
            capability_name=resolution.name,
            exc_info=True,
        )
        return None

    logger.info(
        "dagster_wap_definitions_enabled",
        capability_name=resolution.name,
    )
    return get_wap_definitions()


def _default_executor() -> dg.ExecutorDefinition | None:
    """Choose an executor suited to the current environment.

    Explicit force-in-process and force-multiprocess overrides win, followed
    by the configured host platform and finally ``platform.system()``.
    The default runs steps on threads (:mod:`phlo_dagster.step_threads`); on
    Darwin/macOS hosts only in the run's own process, because DuckDB has been
    crashing (SIGBUS) when multiprocessing runs under Docker Desktop/Colima.
    """
    settings = get_settings()

    # Priority 1: Explicit force in-process
    if settings.phlo_force_in_process_executor:
        logger.info("Using in-process executor (forced via PHLO_FORCE_IN_PROCESS_EXECUTOR)")
        return noting_run_end(dg.in_process_executor)

    # Priority 2: Explicit force multiprocess
    if settings.phlo_force_multiprocess_executor:
        logger.info("Using multiprocess executor (forced via PHLO_FORCE_MULTIPROCESS_EXECUTOR)")
        return noting_run_end(dg.multiprocess_executor).configured({"max_concurrent": 4})

    # Priority 3: Check host platform (for Docker on macOS detection)
    host_platform = settings.phlo_host_platform
    if host_platform is None:
        # Priority 4: Fall back to container/local platform
        host_platform = platform.system()
        logger.debug("phlo_host_platform_detected", host_platform=host_platform)
    else:
        logger.info("using_phlo_host_platform", host_platform=host_platform)

    # On macOS hosts no worker processes: DuckDB crashed (SIGBUS) in forked
    # workers under Docker Desktop/Colima. Steps still share the run's process
    # on threads, which forks nothing.
    if host_platform == "Darwin":
        logger.info("using_step_thread_executor_in_process", host_platform=host_platform)
        return noting_run_end(step_thread_executor).configured({"workers": 1})

    # Default for Linux: steps on threads of the run's process, with batches
    # of ready steps spread over warm worker processes (see
    # phlo_dagster.step_threads).
    logger.info("using_step_thread_executor", host_platform=host_platform)
    return noting_run_end(step_thread_executor)


def _cede_cron_assets_to_project_sensors(merged: dg.Definitions) -> list[Any]:
    """Drop assets another automation sensor already owns from Phlo's cron sensor.

    Dagster refuses to load two automation condition sensors that select the
    same asset, so a project or extension sensor keeps the assets it targets.
    """
    from phlo_dagster.adapter import CRON_SENSOR_NAME

    sensors = list(merged.sensors or [])
    cron_sensor = next((s for s in sensors if s.name == CRON_SENSOR_NAME), None)
    others = [
        s
        for s in sensors
        if s is not cron_sensor
        and isinstance(s, dg.AutomationConditionSensorDefinition)
        and s.asset_selection is not None
    ]
    if cron_sensor is None or cron_sensor.asset_selection is None or not others:
        return sensors
    graph = dg.Definitions(assets=merged.assets).resolve_asset_graph()
    claimed = set().union(*(s.asset_selection.resolve(graph, allow_missing=True) for s in others))
    cron_keys = cron_sensor.asset_selection.resolve(graph, allow_missing=True)
    remaining = sorted(cron_keys - claimed)
    logger.info(
        "cron_sensor_cedes_assets_to_project_sensors",
        ceded=[key.to_user_string() for key in sorted(cron_keys & claimed)],
    )
    sensors.remove(cron_sensor)
    if remaining:
        sensors.append(
            dg.AutomationConditionSensorDefinition(
                CRON_SENSOR_NAME,
                target=dg.AssetSelection.assets(*remaining),
                default_status=dg.DefaultSensorStatus.RUNNING,
            )
        )
    return sensors


def build_definitions(
    workflows_path: Path | str | None = None,
) -> Any:
    """Build Dagster definitions by merging user workflows with framework resources.

    Main entry point for user projects: loads configuration, discovers user
    workflows from ``workflows_path`` (falling back to the configured default
    of "workflows"), loads core Phlo resources, and merges everything together.

    Example:
        ```python
        # In your project's workspace.yaml:
        # load_from:
        #   - python_module:
        #       module_name: phlo_dagster.framework.definitions

        # Basic usage (loads workflows from ./workflows)
        defs = build_definitions()

        # Custom workflows path
        defs = build_definitions(workflows_path="custom_workflows")

        defs = build_definitions()
        ```
    """
    setup_logging()
    settings = get_settings()

    # Determine workflows path
    if workflows_path is None:
        workflows_path = resolve_project_root() / settings.workflows_path
    else:
        workflows_path = Path(workflows_path)

    logger.info("building_phlo_definitions", workflows_path=str(workflows_path))

    # Discover user workflows
    try:
        user_defs = discover_user_workflows(workflows_path, clear_registries=True)
        maybe_refresh_contracts(workflows_path, logger)
        user_assets = list(getattr(user_defs, "assets", []) or [])
        user_checks = list(getattr(user_defs, "asset_checks", []) or [])
        logger.info("Discovered %d user assets, %d checks", len(user_assets), len(user_checks))
    except PhloCapabilitySetupError as exc:
        if exc.required:
            logger.error(
                "required_capability_setup_failed",
                capability=exc.capability,
                error=str(exc),
                workflows_path=str(workflows_path),
                exc_info=True,
            )
            raise
        logger.warning(
            "optional_capability_degraded",
            capability=exc.capability,
            error=str(exc),
            workflows_path=str(workflows_path),
        )
        user_defs = dg.Definitions()
    dagster_defs = assembly.collect_dagster_extension_definitions()
    definitions_to_merge = [user_defs]
    definitions_to_merge.append(dg.Definitions(sensors=[phlo_incident_signal_sensor]))
    from phlo.alerts import alerts_enabled

    if alerts_enabled():
        from phlo_dagster.alerts_sensor import phlo_alerts_sensor

        definitions_to_merge.append(dg.Definitions(sensors=[phlo_alerts_sensor]))
    if get_process_settings().phlo_observatory_environment:
        from phlo.plugins.observatory_settings import operational_environment_target

        from phlo_dagster.alerting_sensor import email_digest_sensor
        from phlo_dagster.maintenance_sensor import get_policy_maintenance_definitions

        operational_environment_target(get_process_settings()["PHLO_OBSERVATORY_ENVIRONMENT"])
        definitions_to_merge.append(dg.Definitions(sensors=[email_digest_sensor]))
        definitions_to_merge.append(get_policy_maintenance_definitions())
    if dagster_defs is not None:
        definitions_to_merge.append(dagster_defs)
    wap_defs = _collect_wap_definitions()
    if wap_defs is not None:
        definitions_to_merge.append(wap_defs)

    merged = merge_definitions_with_duplicate_diagnostics(*definitions_to_merge)
    merged = _ensure_core_resources(merged)

    executor = _default_executor()
    final_defs = dg.Definitions(
        assets=merged.assets,
        asset_checks=merged.asset_checks,
        schedules=merged.schedules,
        sensors=_cede_cron_assets_to_project_sensors(merged),
        resources=merged.resources,
        jobs=merged.jobs,
        executor=executor,
    )
    final_defs = add_asset_check_inventory(final_defs)

    final_assets = list(final_defs.assets or [])
    final_checks = list(final_defs.asset_checks or [])
    final_jobs = list(final_defs.jobs or [])
    final_schedules = list(final_defs.schedules or [])
    logger.info(
        "Built Phlo definitions: %d assets, %d checks, %d jobs, %d schedules",
        len(final_assets),
        len(final_checks),
        len(final_jobs),
        len(final_schedules),
    )

    return final_defs


# Global definitions instance for Dagster to load.
defs = build_definitions()
# A process that paused the collector for its startup can collect again.
startup_gc.resume()
