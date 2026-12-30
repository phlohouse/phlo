"""Fail-closed WAP routing for a single configured code location/backend.

Environment selection selects a publication ref, not a provider factory.
Only providers with a known non-secret backend identity can participate.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any

from phlo.capabilities.resolver import ResolutionResult, resolve_capability
from phlo.capabilities.runtime import capability_overrides_from_tags
from phlo.config.project import get_default_environment, get_environment_targets
from phlo.infrastructure.config import load_wap_config
from phlo.wap_identity import canonical_endpoint

if TYPE_CHECKING:
    from phlo.config_schema import EnvironmentTarget

WAP_BINDING_TAG = "phlo/wap_binding"


def _backend_identity(resolution: ResolutionResult) -> str:
    """Hash the facts the catalogue provider declares about its backend."""
    provider = resolution.provider
    declare = getattr(provider, "wap_backend_identity", None)
    if not callable(declare):
        raise ValueError("WAP cannot prove this catalogue's backend identity")
    identity: dict[str, Any] = {
        "provider": resolution.name,
        "class": f"{type(provider).__module__}.{type(provider).__qualname__}",
    }
    identity.update(declare())
    identity["endpoint"] = canonical_endpoint(identity["endpoint"])
    bind_writers = getattr(provider, "wap_writer_identity", None)
    if callable(bind_writers):
        # Bind process writers too; selecting a ref cannot rebuild them.
        identity["writers"] = bind_writers(identity["endpoint"], resolve_capability)
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()


@dataclass(frozen=True)
class WapContext:
    """Launch facts that configuration changes may block, but never redirect."""

    environment: str
    target_ref: str
    location: str
    backend_id: str
    strategy: str = "branch"
    require_candidate_bound_checks: bool = False

    def to_dict(self) -> dict[str, Any]:
        context = asdict(self)
        # Preserve existing launch bindings when the opt-in policy is disabled.
        if not self.require_candidate_bound_checks:
            context.pop("require_candidate_bound_checks")
        return context


def wap_location(wap: Any = None) -> str | None:
    """The code location WAP launches bind to.

    ``wap.repository_location_name`` when the project sets it; otherwise the
    active orchestrator's own code location (``phlo services init`` writes the
    same value as an environment's ``dagster_location``), so a plain
    ``wap.enabled: true`` works on every orchestrator. Without an orchestrator
    the setting's default (Dagster's code location) stands.
    """
    wap = wap if wap is not None else load_wap_config()
    configured = wap.repository_location_name
    explicit = "repository_location_name" in getattr(
        wap, "model_fields_set", {"repository_location_name"}
    )
    if explicit and configured:
        return configured
    return _orchestrator_code_location() or configured


def _orchestrator_code_location() -> str | None:
    """The active orchestrator's code location, from the capability discovery.

    In a process that has discovered capabilities (a run, a sensor), uses that
    shared, cached discovery rather than discovering orchestrators again: a
    fresh discovery changes the plugin registry, so the next capability
    resolution would build new providers, and a run's catalogue would no
    longer be the one promotion resolved. A process that has not (the CLI on
    the host) discovers only the orchestrators: building every asset there
    would need each engine installed on the host (a phlo-transform workspace
    needs its engine binary, which only the stack's images carry).
    """
    from phlo.application.discovery import capabilities_discovered, discover_capabilities
    from phlo.orchestrators.selection import active_orchestrator_name
    from phlo.plugins.discovery._plugin_loading import discover_plugins
    from phlo.plugins.discovery.registry import get_global_registry

    name = active_orchestrator_name()
    registry = get_global_registry()
    adapter = registry.get("orchestrator", name)
    if adapter is None:
        if capabilities_discovered():
            discover_capabilities()
        else:
            discover_plugins(plugin_type="orchestrator", auto_register=True)
        adapter = registry.get("orchestrator", name)
    code_location = getattr(adapter, "code_location", None)
    return code_location() if callable(code_location) else None


def select_wap_target(environment: str | None = None) -> tuple[str, EnvironmentTarget]:
    """Validate selection without probing availability."""
    targets = get_environment_targets()
    selected = get_default_environment() if environment is None else environment
    if selected not in targets:
        raise ValueError(f"Unknown WAP environment {selected!r}")
    target = targets[selected]
    wap = load_wap_config()
    location = wap_location(wap)
    if not location or target.dagster_location != location:
        raise ValueError(
            "WAP cross-location routing is unsupported; use the configured WAP location"
        )
    if wap.strategy == "snapshot" and target.nessie_ref != "main":
        raise ValueError("Snapshot WAP does not support environment-specific publication refs")
    return selected, target


def resolve_wap_context(
    environment: str | None = None, *, resolution: ResolutionResult | None = None
) -> WapContext:
    """Select configured explicit/default target without availability fallback."""
    selected, target = select_wap_target(environment)
    resolution = resolution or resolve_capability("catalog")
    if resolution is None:
        raise ValueError("WAP catalogue provider is unavailable")
    return WapContext(
        selected,
        target.nessie_ref,
        target.dagster_location,
        _backend_identity(resolution),
        load_wap_config().strategy,
        load_wap_config().require_candidate_bound_checks,
    )


def run_location(run: Any) -> str | None:
    """The code location a run executes in: its own ``location``, else Dagster's job origin."""
    location = getattr(run, "location", None)
    if isinstance(location, str) and location:
        return location
    origin = getattr(run, "remote_job_origin", None)
    repository = getattr(origin, "repository_origin", None)
    location = getattr(getattr(repository, "code_location_origin", None), "location_name", None)
    return location if isinstance(location, str) and location else None


def _validate_asset_selection(run: Any, sealed: Any) -> None:
    """Refuse a run that builds other assets than the launch sealed.

    A launch that named its assets binds them; a run carrying its tags with a
    different selection (or none, which may build any asset) is not that launch.
    """
    if sealed is None:
        return
    selection = getattr(run, "asset_selection", None)
    if not selection:
        raise ValueError("WAP run has no asset selection but its launch sealed one")
    keys = sorted(
        str(key.to_user_string()) if hasattr(key, "to_user_string") else str(key)
        for key in selection
    )
    if keys != sorted(sealed):
        raise ValueError("WAP run asset selection does not match its launch")


@dataclass(frozen=True)
class WapPartitioning:
    """Which partition a WAP launch builds, and of which of its assets.

    ``partitioned_assets`` share one partitioning and build ``partition_key``;
    every other selected asset is unpartitioned and is rebuilt whole in the
    same run. Sealed in the launch manifest so the run cannot build another
    partition, or treat an asset differently, from what was launched.
    """

    partition_key: str | None
    partitioned_assets: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.partitioned_assets and not self.partition_key:
            raise ValueError("A WAP launch of partitioned assets needs a partition key")
        if self.partition_key is not None and not self.partitioned_assets:
            raise ValueError("A WAP launch of unpartitioned assets takes no partition key")

    def to_dict(self) -> dict[str, Any]:
        return {
            "partition_key": self.partition_key,
            "partitioned_assets": sorted(self.partitioned_assets),
        }

    @classmethod
    def from_dict(cls, value: Any) -> WapPartitioning | None:
        if not isinstance(value, dict):
            return None
        return cls(
            partition_key=value.get("partition_key"),
            partitioned_assets=tuple(value.get("partitioned_assets") or ()),
        )


# The orchestrator tag that carries a run's partition (Dagster's own; other
# orchestrators expose ``partition_key`` on the run object instead).
_RUN_PARTITION_TAG = "dagster/partition"


def run_partition_key(run: Any) -> str | None:
    """The partition a run builds: its own ``partition_key``, else its partition tag."""
    key = getattr(run, "partition_key", None)
    if isinstance(key, str) and key:
        return key
    key = (getattr(run, "tags", None) or {}).get(_RUN_PARTITION_TAG)
    return key if isinstance(key, str) and key else None


def _validate_partitioning(run: Any, sealed: Any) -> None:
    """Refuse a run that builds another partition than its launch sealed."""
    partitioning = WapPartitioning.from_dict(sealed)
    if partitioning is None:
        return
    if run_partition_key(run) != partitioning.partition_key:
        raise ValueError("WAP run partition does not match its launch")


def validate_asset_partition(
    binding: dict[str, Any], asset_key: str, partition_key: str | None
) -> None:
    """Refuse an asset step whose partition differs from what the launch sealed for it.

    A sealed partitioned asset must build the sealed partition; any other
    selected asset must build unpartitioned. A definition that changed
    partitioning between launch and run is refused rather than published.
    """
    partitioning = WapPartitioning.from_dict(binding.get("partitioning"))
    if partitioning is None:
        return
    expected = partitioning.partition_key if asset_key in partitioning.partitioned_assets else None
    if partition_key != expected:
        raise ValueError(
            f"WAP asset {asset_key} builds partition {partition_key!r} but its launch "
            f"sealed {expected!r}; retain branch and relaunch"
        )


def validate_wap_context(run: Any, binding: dict[str, Any], catalog: Any = None) -> None:
    """Reject foreign runs, configuration drift and caller-controlled routing."""
    context = binding.get("context")
    if not isinstance(context, dict):
        raise ValueError("legacy_launch_context_missing: retain branch; review and relaunch")
    tags = run.tags or {}
    if capability_overrides_from_tags(tags):
        raise ValueError("WAP capability overrides are unsupported")
    if run_location(run) != context.get("location"):
        raise ValueError("WAP run code location does not match launch context")
    _validate_asset_selection(run, binding.get("asset_selection"))
    _validate_partitioning(run, binding.get("partitioning"))
    resolution = resolve_capability("catalog")
    # The same provider, not the same object: a later capability discovery in
    # this process (the environment or project files changed, as Airflow's task
    # runner does after parsing the DAGs) rebuilds every provider, so the
    # catalogue promotion loaded is an equal but older instance. Its settings
    # are compared with the launch below.
    if resolution is None or (
        catalog is not None and type(resolution.provider) is not type(catalog)
    ):
        raise ValueError("WAP process catalogue does not match launch context")
    current = resolve_wap_context(context.get("environment"), resolution=resolution)
    current_context = current.to_dict()
    if current_context != context:
        # Name what drifted (never the values) so an operator can see which
        # setting changed between launch and promotion.
        drifted = sorted(
            str(key)
            for key in {*current_context, *context}
            if current_context.get(str(key)) != context.get(key)
        )
        raise ValueError(
            "WAP launch context configuration drift in "
            f"{', '.join(drifted)}; retain branch and review"
        )
