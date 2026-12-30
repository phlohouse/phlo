"""Load a project's pipelines into the capability registry, for any orchestrator.

Importing each module under the domains folder runs its phlo decorators,
which register asset, check and resource specs. Every orchestrator adapter
then reads the same specs from the capability registry, so this module is
the one place that decides how pipelines are found and imported.
"""

from __future__ import annotations

import importlib.util
import sys
import textwrap
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.exceptions import PhloDiscoveryError
from phlo.logging import get_logger
from phlo.project_layout import DOMAINS, importing, refuse_old_layout

if TYPE_CHECKING:
    from phlo.capabilities.registry import CapabilityRegistry
    from phlo.capabilities.specs import AssetCheckSpec, AssetSpec, ResourceSpec

logger = get_logger(__name__)


@dataclass(frozen=True)
class PipelineSpecs:
    """The specs a project's pipelines registered."""

    assets: list[AssetSpec]
    checks: list[AssetCheckSpec]
    resources: list[ResourceSpec]


def clear_capability_registries() -> None:
    """Forget registered specs, including those asset providers keep themselves."""
    from phlo.capabilities.registry import clear_all_capabilities
    from phlo.plugins.discovery._plugin_loading import discover_plugins
    from phlo.plugins.discovery.registry import get_global_registry

    clear_all_capabilities()
    discover_plugins(plugin_type="asset_provider", auto_register=True)
    registry = get_global_registry()
    for name in registry.list("asset_provider"):
        plugin = registry.get("asset_provider", name)
        clear_fn = getattr(plugin, "clear_registries", None) if plugin is not None else None
        if not callable(clear_fn):
            continue
        try:
            clear_fn()
        except Exception as exc:  # noqa: BLE001  # reason: one provider must not block the rest
            logger.warning(
                "asset_provider_registry_clear_failed",
                provider_name=name,
                error=str(exc),
                exc_info=True,
            )


def warn_unwatched_freshness(registry: CapabilityRegistry) -> None:
    """Say so when no asset writes a table whose age is limited, so nothing knows its age.

    Not an error: a provider may not have listed its assets yet, such as dbt
    before its first parse.
    """
    writers = registry.table_writers()
    for limit in registry.list("freshness_limit"):
        if not writers.of(limit.table):
            logger.warning(
                "freshness_hours is not watched: no asset writes the table", table=limit.table
            )


def check_publish_approvals(registry: CapabilityRegistry) -> None:
    """Refuse an approval that cannot hold, and say when one holds nothing yet.

    An engine that moves rows straight to their destination leaves nothing to
    hold. A table that no asset writes may still get one, such as a dbt model
    before the first parse.
    """
    from phlo.ingest_policies.direct_writes import refuse_direct_writes

    writers = registry.table_writers()
    assets = {asset.key: asset for asset in registry.list("asset")}
    for approval in registry.list("publish_approval"):
        keys = writers.named(approval.table)
        if not keys:
            logger.warning(
                "approve=True holds nothing: no asset writes the table", table=approval.table
            )
        for key in keys:
            refuse_direct_writes(assets[key], "approve=True")


def load_pipeline_specs(domains_path: Path | str, *, clear: bool = True) -> PipelineSpecs:
    """Import the project's pipelines and return the specs they registered."""
    from phlo.application.discovery import discover_capabilities
    from phlo.capabilities.external_refs import validate_external_asset_references
    from phlo.capabilities.registry import get_capability_registry
    from phlo.row_counts import validate_watched_tables

    path = Path(domains_path)
    if clear:
        clear_capability_registries()
    if not path.exists():
        refuse_old_layout(path.parent)
        logger.warning("domains_directory_missing", domains_path=str(path))
    elif not path.is_dir():
        raise ValueError(f"The domains path must be a directory, got: {path}")
    else:
        import_pipeline_modules(path)
    discover_capabilities()
    registry = get_capability_registry()
    assets = list(registry.list("asset"))
    checks = list(registry.list("check"))
    validate_external_asset_references(assets)
    keys = {asset.key for asset in assets}
    validate_watched_tables(checks, keys)
    _warn_of_checks_without_an_asset(checks, keys)
    warn_unwatched_freshness(registry)
    _warn_of_unknown_turned_off(assets)
    check_publish_approvals(registry)
    return PipelineSpecs(
        assets=assets,
        checks=checks,
        resources=list(registry.list("resource")),
    )


def _warn_of_unknown_turned_off(assets: list[AssetSpec]) -> None:
    """Say when ``turned_off`` is about nothing that runs here, such as a misspelt name."""
    from phlo.config.env import resolve_project_root
    from phlo.descriptions import described, project_descriptions

    root = resolve_project_root(None)
    off = {said.path for said in project_descriptions(root).values() if said.turned_off}
    if not off:
        return
    for spec in assets:
        said = described(root, spec.metadata.get("phlo/relation"), spec.key)
        if said is not None and spec.run is not None:
            off.discard(said.path)
    for path in sorted(off):
        logger.warning("Nothing is turned off by this file: no asset has its name", file=path)


def _warn_of_checks_without_an_asset(checks: list[AssetCheckSpec], keys: set[str]) -> None:
    from phlo.row_counts import CHECK_NAME

    for check in checks:
        if check.asset_key not in keys and check.name != CHECK_NAME:
            logger.warning(
                "A check runs with no asset: no single asset writes its table, or has its name",
                check=check.name,
                asset=check.asset_key,
                table=check.table,
            )


def domains_folder(root: Path) -> Path:
    """Where the project at ``root`` keeps its domains."""
    from phlo.config.env import load_project_env

    env = load_project_env(root)
    return root / (env.get("PHLO_DOMAINS_PATH") or env.get("DOMAINS_PATH") or DOMAINS)


def import_project_pipelines(project_root: Path | str | None = None) -> bool:
    """Import the project's own pipelines, for a command that reads what they declare.

    Returns False when the project has no domains folder. An import that
    fails raises: a command must not answer from half of the declarations,
    unless it only looks and says what it left out (``only_looking``).
    """
    from phlo.config.env import resolve_project_root

    root = resolve_project_root(project_root)
    folder = domains_folder(root)
    if not folder.is_dir():
        refuse_old_layout(root)
        return False
    import_pipeline_modules(folder)
    return True


def import_pipeline_modules(domains_path: Path) -> list[Any]:
    """Import every pipeline module or raise diagnostics for all import failures.

    While only looking (``only_looking``), a module that fails is left out instead.
    """
    from phlo.application.discovery import leave_out, left_out

    parent_dir = str(domains_path.parent.resolve())
    if parent_dir not in sys.path:
        sys.path.insert(0, parent_dir)
    imported_modules: list[Any] = []
    failures: list[tuple[str, Path, Exception]] = []

    # Find all Python files
    py_files = list(domains_path.rglob("*.py"))

    for py_file in py_files:
        # Skip __init__.py and files starting with underscore
        if py_file.name.startswith("_"):
            continue

        try:
            # Convert file path to module name
            # e.g., domains/weather/ingest/observations.py
            #    -> domains.weather.ingest.observations
            relative_path = py_file.relative_to(domains_path.parent)
            module_name = str(relative_path.with_suffix("")).replace("/", ".")

            logger.debug("importing_pipeline_module", module_name=module_name, path=str(py_file))

            # Import the module
            spec = importlib.util.spec_from_file_location(module_name, py_file)
            if spec is None or spec.loader is None:
                failure = ImportError("Python could not create an import loader")
                logger.error(
                    "pipeline_module_spec_load_failed",
                    module_name=module_name,
                    path=str(py_file),
                )
                failures.append((module_name, py_file, failure))
                continue

            module = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = module
            with importing(py_file, domains_path):
                spec.loader.exec_module(module)

            imported_modules.append(module)
            logger.debug("pipeline_module_import_succeeded", module_name=module_name)

        except Exception as exc:
            logger.error(
                "pipeline_module_import_failed",
                module_name=module_name,
                path=str(py_file),
                error=str(exc),
                exc_info=True,
            )
            sys.modules.pop(module_name, None)
            failures.append((module_name, py_file, exc))
            continue

    if failures and left_out() is not None:
        for _, path, error in failures:
            shown = path.relative_to(domains_path.parent)
            leave_out(
                PhloDiscoveryError(f"{shown} does not import: {type(error).__name__}: {error}")
            )
    elif failures:
        details = "\n".join(
            f"  - module={module_name}, path={path}, error={type(error).__name__}: {error}\n"
            f"{textwrap.indent(''.join(traceback.format_exception(error)).rstrip(), '    ')}"
            for module_name, path, error in failures
        )
        raise PhloDiscoveryError(
            message=(
                "Pipeline discovery failed; the code location was not loaded because one or more "
                f"pipeline modules could not be imported:\n{details}"
            ),
            suggestions=[
                "Fix each listed pipeline import error and reload the code location.",
                "Do not rely on a partial asset graph after pipeline discovery fails.",
            ],
            cause=failures[0][2],
        )

    return imported_modules
