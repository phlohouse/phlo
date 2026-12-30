"""Capability resolver for runtime provider selection.

Resolution is deterministic and never raises: an explicit name wins, then
runtime/env/config overrides, then a family-level deterministic default
(object_store resolves to the store phlo.yaml enables, else MinIO), and an unnamed request only falls back to
positional resolution when exactly one provider is installed — otherwise it
returns None so callers can surface guidance. Also reports unsatisfied plugin
capability requirements.
Imported by phlo core (capabilities package, migrations executor) and phlo-dagster to resolve
runtime capability providers deterministically.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

from phlo.capabilities.read_only_query import ReadOnlyQueryEngine, ReadOnlyQueryUnavailable
from phlo.capabilities.registry import CapabilityRegistry, get_capability_registry
from phlo.capabilities.runtime import RuntimeContext, routing_from_context
from phlo.config.project import (
    get_capability_defaults_from_config,
    get_service_selection_from_config,
)
from phlo.config.settings import get_settings
from phlo.logging_context import get_logger

if TYPE_CHECKING:
    from collections.abc import Collection

    from phlo.capabilities.sql_write import SqlWriteEngine
    from phlo.capabilities.support import CapabilitySupport

logger = get_logger(__name__)

# Deterministic defaults when no explicit choice is configured and several
# providers of a family are installed (for example Polaris next to Nessie, or
# RustFS next to MinIO). This avoids ambiguity and install-order-dependent
# resolution; phlo.yaml capabilities.defaults or PHLO_DEFAULT_CAPABILITIES
# still pick another provider.
FAMILY_DEFAULT_CAPABILITIES: dict[str, str] = {
    "object_store": "minio",
    "catalog": "nessie",
    "catalog_scanner": "nessie",
    "query_engine": "trino",
    "table_store": "iceberg",
}

# Families a project picks by switching on the service that provides them.
PICKED_BY_ENABLING = frozenset({"object_store"})


class CapabilityRequirements(Protocol):
    """Metadata needed to check requirements, independent of plugin loading."""

    @property
    def name(self) -> str: ...

    @property
    def requires_capabilities(self) -> list[str]: ...


@dataclass(frozen=True)
class ResolutionResult:
    """Resolved provider object and metadata."""

    capability_type: str
    name: str
    provider: Any
    metadata: dict[str, Any]
    support: CapabilitySupport


def list_capabilities(
    capability_type: str,
    *,
    registry: CapabilityRegistry | None = None,
) -> list[str]:
    """List registered capability names for a given capability type."""
    registry = registry or get_capability_registry()
    specs = registry.list(capability_type)
    logger.debug(
        "capability_listed",
        capability_type=capability_type,
        capability_count=len(specs),
    )
    return [spec.name for spec in specs]


def resolve_capability(
    capability_type: str,
    name: str | None = None,
    *,
    runtime: RuntimeContext | None = None,
    registry: CapabilityRegistry | None = None,
) -> ResolutionResult | None:
    """Resolve a capability provider by type and optional name.

    If ``name`` is omitted and exactly one provider is installed, resolve it.
    Otherwise return ``None`` so callers can surface deterministic guidance.
    """
    registry = registry or get_capability_registry()

    requested_name = name or configured_capability_name(capability_type, runtime=runtime)
    specs = registry.list(capability_type)
    if requested_name is None and len(specs) != 1:
        # An ambiguous (or empty) unnamed request uses the family's
        # deterministic default when that provider is installed.
        default_name = enabled_provider_name(
            capability_type, [spec.name for spec in specs]
        ) or FAMILY_DEFAULT_CAPABILITIES.get(capability_type)
        if default_name and any(spec.name == default_name for spec in specs):
            logger.debug(
                "capability_resolution_family_default",
                capability_type=capability_type,
                default_name=default_name,
                candidate_names=[spec.name for spec in specs],
            )
            requested_name = default_name
    if requested_name is not None:
        for spec in specs:
            if spec.name == requested_name:
                logger.debug(
                    "capability_resolved",
                    capability_type=capability_type,
                    capability_name=spec.name,
                )
                return ResolutionResult(
                    capability_type=capability_type,
                    name=spec.name,
                    provider=spec.provider,
                    metadata=spec.metadata,
                    support=spec.support,
                )
        logger.debug(
            "capability_resolution_name_not_found",
            capability_type=capability_type,
            requested_name=requested_name,
            available_names=[spec.name for spec in specs],
        )
        return None

    if len(specs) != 1:
        logger.debug(
            "capability_resolution_ambiguous",
            capability_type=capability_type,
            candidate_count=len(specs),
            candidate_names=[spec.name for spec in specs],
        )
        return None
    spec = specs[0]
    logger.debug(
        "capability_resolved_default",
        capability_type=capability_type,
        capability_name=spec.name,
    )
    return ResolutionResult(
        capability_type=capability_type,
        name=spec.name,
        provider=spec.provider,
        metadata=spec.metadata,
        support=spec.support,
    )


def enabled_provider_name(capability_type: str, installed: Collection[str]) -> str | None:
    """Return the provider whose service phlo.yaml switches on by name, when just one is.

    Enabling a store's service (``services.enabled: [rustfs]``) swaps the
    stack's object store, so phlo's own code follows the same choice. Other
    families run side by side, so enabling one of them picks nothing.
    """
    if capability_type not in PICKED_BY_ENABLING:
        return None
    enabled, _ = get_service_selection_from_config()
    names = [name for name in installed if name in enabled]
    return names[0] if len(names) == 1 else None


def configured_capability_name(
    capability_type: str,
    *,
    runtime: RuntimeContext | None = None,
) -> str | None:
    """Return the configured provider name for a capability type, if any."""
    if runtime is not None:
        routing = routing_from_context(runtime)
        override = routing.capability_overrides.get(capability_type)
        if override:
            return override
    env_override = get_settings().phlo_default_capabilities.get(capability_type)
    if env_override:
        return env_override
    return get_capability_defaults_from_config().get(capability_type)


def missing_required_capabilities(
    plugin: CapabilityRequirements,
    *,
    registry: CapabilityRegistry | None = None,
) -> list[str]:
    """Return capability requirements that are currently unsatisfied."""
    registry = registry or get_capability_registry()
    missing: list[str] = []

    for capability in plugin.requires_capabilities:
        if ":" in capability:
            capability_type, expected_name = capability.split(":", 1)
            if resolve_capability(capability_type, expected_name, registry=registry) is None:
                missing.append(capability)
            continue

        if not list_capabilities(capability, registry=registry):
            missing.append(capability)

    if missing:
        logger.debug(
            "plugin_required_capabilities_missing",
            plugin_name=plugin.name,
            missing_capabilities=missing,
        )
    return missing


def resolve_read_only_query(name: str | None = None) -> tuple[str, ReadOnlyQueryEngine]:
    """Return the read-only path of the selected query engine (or of ``name``).

    Raises ``ReadOnlyQueryUnavailable`` naming the engine and what is installed
    when the selected engine offers no read-only path.
    """
    engine = name
    if engine is None:
        selected = resolve_capability("query_engine")
        if selected is None:
            raise ReadOnlyQueryUnavailable(
                "No query engine is selected. Install one, or set "
                "capabilities.defaults.query_engine in phlo.yaml."
            )
        engine = selected.name
    resolved = resolve_capability("read_only_query", engine)
    if resolved is None:
        installed = ", ".join(sorted(list_capabilities("read_only_query"))) or "none"
        raise ReadOnlyQueryUnavailable(
            f"The query engine {engine!r} has no read-only query path "
            f"(engines that do: {installed})."
        )
    return engine, resolved.provider


def resolve_sql_write(engine: str) -> SqlWriteEngine | None:
    """Return the path for people's changes on ``engine``, or None when it can only be read."""
    resolved = resolve_capability("sql_write", engine)
    return None if resolved is None else resolved.provider
