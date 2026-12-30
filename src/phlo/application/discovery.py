"""Capability discovery for asset and resource providers.

discover_capabilities() registers built-in authentication, authorization,
and observability providers first, then auto-registers discovered
plugins and converts each provider's specs into capability registrations.
A provider that raises for missing required config is an expected
deployment shape: it is logged as a warning without a traceback and
does not abort discovery of other providers.
Imported by the phlo-api backend and phlo-dagster framework to populate the capability registry.
"""

from __future__ import annotations

import hashlib
import os
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from phlo.application.observability import (
    register_default_capability_providers as register_default_observability_providers,
)
from phlo.capabilities.authentication import (
    register_default_capability_providers as register_default_authentication_providers,
)
from phlo.capabilities.authorization import (
    register_default_capability_providers as register_default_authorization_providers,
)
from phlo.capabilities.registry import (
    get_capability_registry,
    iter_provider_capabilities,
    register_capability,
)
from phlo.capabilities.resolver import ResolutionResult, resolve_capability
from phlo.exceptions import (
    PhloCapabilitySetupError,
    PhloConfigError,
    PhloDiscoveryError,
    PhloError,
)
from phlo.logging_context import get_logger
from phlo.model_providers.defaults import register_default_model_providers
from phlo.plugins.discovery._plugin_loading import discover_plugins
from phlo.plugins.discovery.registry import get_global_registry

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

    from phlo.capabilities.specs import AssetSpec

logger = get_logger(__name__)


_DISCOVERY_LOCK = threading.RLock()
_PROVIDER_TYPES = (
    "resource_provider",
    "asset_provider",
    "quality_provider",
    "ingestion_provider",
    "orchestrator",
)
# (inputs fingerprint, capability registry revision) after the last discovery.
_last_discovery: tuple[tuple[Any, ...], int] | None = None
# What the last discovery left out, because only looking asked for it.
_skipped: tuple[str, ...] = ()


@dataclass
class _Looking:
    """Work that only looks: who hears about a part that does not load, and what they heard."""

    warn: Callable[[str], None]
    problems: list[str] = field(default_factory=list)

    def leave_out(self, problem: str) -> None:
        if problem not in self.problems:
            self.problems.append(problem)
            self.warn(problem)


_looking: ContextVar[_Looking | None] = ContextVar("phlo_only_looking", default=None)


@contextmanager
def only_looking(warn: Callable[[str], None]) -> Generator[None]:
    """Go on without the parts of the project that do not load, and ``warn`` of each once.

    For work that only looks: one model with a mistake in it is no reason to
    hide the rest. Work that runs or changes something stays strict, because
    there a missing part would quietly not run.
    """
    token = _looking.set(_Looking(warn))
    try:
        yield
    finally:
        _looking.reset(token)


def left_out() -> list[str] | None:
    """What was left out of the project so far, or None when nothing may be."""
    looking = _looking.get()
    return None if looking is None else list(looking.problems)


def leave_out(error: Exception) -> str:
    """Go on without the part that raised ``error``, or raise it when this is not only looking."""
    looking = _looking.get()
    if looking is None:
        raise error
    problem = error.message if isinstance(error, PhloError) else str(error)
    looking.leave_out(problem)
    return problem


def _discovery_inputs(authentication: bool) -> tuple[Any, ...]:
    """Return everything a discovery's result depends on, cheaply.

    Providers build their specs from the installed plugins, the environment
    and the project's configuration files, so discovery is repeated only when
    one of those changed (or someone changed the capability registry since).
    """
    from phlo.config.layout import POLICIES_FILE, ROLES_FILE
    from phlo.config.project import _default_project_root
    from phlo.config.project_file import project_file_stamps
    from phlo.project_layout import REPORTS, folders_of

    root = _default_project_root()
    stamps = []
    for path in (
        *(file for folder in folders_of(root, REPORTS) for file in sorted(folder.glob("*.*"))),
        root / ".env",
        root / ".phlo" / ".env",
        root / ".phlo",
        root / ROLES_FILE,
        root / POLICIES_FILE,
    ):
        try:
            stat = path.stat()
        except OSError:
            stamps.append(None)
        else:
            stamps.append((path.name, stat.st_mtime_ns, stat.st_size))
    environment = hashlib.sha256(
        "\0".join(f"{k}={v}" for k, v in sorted(os.environ.items())).encode()
    ).hexdigest()
    return (
        authentication,
        str(Path(root).resolve()),
        get_global_registry().version,
        environment,
        project_file_stamps(root),
        tuple(stamps),
    )


def discover_capabilities(*, authentication: bool = True) -> None:
    """Discover capability providers and register their specs.

    ``authentication=False`` skips the built-in authentication providers, whose
    OIDC provider fetches the identity provider's keys when it is built; the
    production readiness report checks that configuration itself and must not
    contact the network in its static stage.

    A repeat call whose inputs (installed plugins, environment, project
    configuration files) are unchanged, and after which nothing changed the
    capability registry, does nothing: the registry already holds its result.
    Each step of a run resolves its capabilities this way, so the steps of one
    run share one discovery.
    """
    global _last_discovery, _skipped
    with _DISCOVERY_LOCK:
        inputs = _discovery_inputs(authentication)
        looking = _looking.get()
        if _last_discovery == (inputs, get_capability_registry().revision) and (
            looking is not None or not _skipped
        ):
            if looking is not None:
                for problem in _skipped:
                    looking.leave_out(problem)
            return
        _skipped = tuple(_discover_capabilities(authentication))
        # Discovery itself registers plugins, which bumps the plugin registry's
        # version: fingerprint what it left, or the next call would discover
        # again and rebuild every provider (a resolved catalogue would then no
        # longer be the one a later step resolves).
        _last_discovery = (_discovery_inputs(authentication), get_capability_registry().revision)


def discover_resources() -> None:
    """Register only what resource providers offer: engines, stores, catalogues.

    For a command that needs the selected query engine but must also work while
    the project's assets do not load, such as ``phlo dbt compile``.
    """
    with _DISCOVERY_LOCK:
        discover_plugins(plugin_type="resource_provider", auto_register=True)
        _register_capabilities_for_plugin_type(get_global_registry(), "resource_provider", {}, [])


def capabilities_discovered() -> bool:
    """Whether this process has discovered capabilities (and so may hold resolved providers)."""
    return _last_discovery is not None


def _discover_capabilities(authentication: bool) -> list[str]:
    """Register everything, and return what had to be left out while only looking."""
    logger.debug("capability_discovery_started")
    if authentication:
        register_default_authentication_providers()
    from phlo.config.project import _default_project_root
    from phlo.rbac.config import RBACConfigLoader

    try:
        canonical_rbac = RBACConfigLoader(_default_project_root()).load()
    except (FileNotFoundError, ValueError):
        canonical_rbac = None
    register_default_authorization_providers(rbac=canonical_rbac)
    register_default_observability_providers()
    register_default_model_providers()
    # Resource providers first: asset providers (dbt) read the selected query
    # engine and table store while they build their specs.
    for plugin_type in _PROVIDER_TYPES:
        discover_plugins(plugin_type=plugin_type, auto_register=True)

    registry = get_global_registry()

    owners: dict[str, str] = {}
    skipped: list[str] = []
    provider_counts = {
        plugin_type: _register_capabilities_for_plugin_type(registry, plugin_type, owners, skipped)
        for plugin_type in _PROVIDER_TYPES
    }

    from phlo.reports.builds import register_report_assets
    from phlo.table_exports import register_table_exports

    # Last: a file's format follows the destinations installed, and a report needs a renderer.
    register_table_exports(_default_project_root())
    register_report_assets(_default_project_root())

    logger.debug(
        "capability_discovery_completed",
        asset_provider_count=provider_counts["asset_provider"],
        resource_provider_count=provider_counts["resource_provider"],
        quality_provider_count=provider_counts["quality_provider"],
        ingestion_provider_count=provider_counts["ingestion_provider"],
        orchestrator_provider_count=provider_counts["orchestrator"],
    )
    return skipped


def _refuse_taken_name(asset: AssetSpec, provider: str, owners: dict[str, str]) -> None:
    """Refuse an asset with the name of another provider's: only one of them would ever run."""
    owner = owners.setdefault(asset.key, provider)
    if owner != provider:
        raise PhloDiscoveryError(
            message=f"Two assets are called '{asset.key}': one from {owner}, one from {provider}",
            suggestions=["Rename one of them. A model is named after its file"],
        )


def _register_capabilities_for_plugin_type(
    registry: Any, plugin_type: str, owners: dict[str, str], skipped: list[str]
) -> int:
    """Register what the providers of one type offer.

    ``owners`` says which one has which asset; ``skipped`` receives what a
    provider that failed said, when only looking goes on without it.
    """
    provider_count = 0
    for name in registry.list(plugin_type):
        plugin = registry.get(plugin_type, name)
        if plugin is None:
            continue
        provider_count += 1
        try:
            for family, specs in iter_provider_capabilities(plugin):
                for spec in specs:
                    if family == "asset":
                        _refuse_taken_name(spec, name, owners)
                    register_capability(family, spec)
        except PhloDiscoveryError as exc:
            skipped.append(leave_out(exc))
        except PhloCapabilitySetupError as exc:
            if exc.required:
                # The project uses this provider (a dbt project is there) but it
                # cannot set up: building the rest without its assets would
                # quietly drop them from the orchestrator.
                skipped.append(leave_out(exc))
                continue
            logger.warning(
                "capability_provider_registration_failed",
                plugin_type=plugin_type,
                provider_name=name,
                error=str(exc),
            )
        except Exception as exc:
            # A resource provider that raises about missing required config is
            # an expected deployment shape, not a defect: keep the warning but
            # skip the traceback.
            missing_optional_config = (
                plugin_type == "resource_provider" and "must be provided" in str(exc)
            )
            logger.warning(
                "capability_provider_registration_failed",
                plugin_type=plugin_type,
                provider_name=name,
                error=str(exc),
                exc_info=not missing_optional_config,
            )
    return provider_count


def _did_not_load() -> str:
    """The installed plugins that fail to load and why, as a sentence, or nothing."""
    failures: list[dict[str, str]] = []
    for plugin_type in _PROVIDER_TYPES:
        # A scan with a failure is not kept, so this looks at the failed ones again.
        discover_plugins(plugin_type=plugin_type, failure_level="debug", failure_sink=failures)
    if not failures:
        return ""
    found = "; ".join(sorted({f"{one['plugin_name']} ({one['error']})" for one in failures}))
    return f". Installed, but did not load: {found}"


def require_capability(
    family: str,
    name: str | None = None,
    *,
    needed_for: str,
    install_hint: str,
) -> ResolutionResult:
    """Resolve a capability provider, discovering plugins once if none is registered.

    Fails closed with guidance when no provider exists, so a feature that needs
    a capability never silently falls back to a specific plugin.
    """
    resolved = resolve_capability(family, name)
    if resolved is None:
        discover_capabilities()
        resolved = resolve_capability(family, name)
    if resolved is None:
        raise PhloConfigError(
            message=f"{needed_for} needs a package with the {family!r} capability; {install_hint}"
            + _did_not_load()
        )
    return resolved
