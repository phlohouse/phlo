"""Answer where the project's object store is, for any installed provider.

1. Inside a generated container the stack sets the addressing from the bound
   ``object_store`` role (``PHLO_OBJECT_STORE_ROOT``, ``S3_ENDPOINT``,
   ``AWS_REGION``, ``S3_PATH_STYLE_ACCESS``).
2. Elsewhere (the host, or a container the stack does not configure) the
   selected ``object_store`` capability answers through ``addressing()``.
   phlo.yaml selects it with ``capabilities.defaults.object_store``, an
   ``object_store`` block, or by enabling the service that provides it
   (``services.enabled: [seaweedfs]``, as in-stack services are bound).
3. Without either, the bundled MinIO layout applies, as it always has.

A provider that phlo.yaml selects but this process cannot load is an error,
never a fall back to MinIO. The shared types live in
``phlo.config.object_store``.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any

from phlo.capabilities.registry import get_capability_registry, register_capability
from phlo.capabilities.resolver import configured_capability_name, resolve_capability
from phlo.config.object_store import (
    AddressableObjectStore,
    ObjectStoreAddressing,
    ObjectStoreClients,
    addressing_from_environment,
    bundled_addressing,
    selected_store_from_environment,
)
from phlo.exceptions import PhloConfigError


def _register_object_stores() -> None:
    """Register installed object store providers, without a full capability discovery.

    Code outside a pipeline (the CLI, the API) may ask before anything has
    discovered plugins; only the ``object_store`` family is needed here.
    """
    from phlo.plugins.discovery._plugin_loading import discover_plugins
    from phlo.plugins.discovery.registry import get_global_registry

    discover_plugins(plugin_type="resource_provider", auto_register=True)
    registry = get_global_registry()
    for name in registry.list("resource_provider"):
        plugin = registry.get("resource_provider", name)
        get_object_stores = getattr(plugin, "get_object_stores", None)
        if callable(get_object_stores):
            for spec in get_object_stores():
                register_capability("object_store", spec)


def _refuse_missing_selection() -> None:
    """Fail closed when phlo.yaml picks an object store this process cannot load.

    Falling back to the bundled MinIO layout would read and write the wrong
    place, so a selected but missing provider is an error, not a default.
    """
    try:
        name = configured_capability_name("object_store")
    except Exception:  # an unreadable phlo.yaml is reported where it is loaded
        return
    if name:
        raise PhloConfigError(
            message=(
                f"phlo.yaml selects the {name!r} object store, but no installed package "
                f"provides it; install it (for example `uv add phlo-{name}`)"
            )
        )


def _enabled_store_name() -> str | None:
    """The object store whose service phlo.yaml enables, when exactly one is.

    Enabling a store's service (and disabling MinIO) is how a project swaps its
    in-stack store, and every in-stack service follows it. Clients outside the
    stack must follow it too, not the installed default.
    """
    from phlo.config.project import load_project_config

    try:
        services = load_project_config().get("services")
    except Exception:  # an unreadable phlo.yaml is reported where it is loaded
        return None
    if not isinstance(services, Mapping):
        return None
    enabled = services.get("enabled") or []
    disabled = set(services.get("disabled") or [])
    if not isinstance(enabled, list):
        return None
    if not get_capability_registry().list("object_store"):
        _register_object_stores()
    stores = {spec.name for spec in get_capability_registry().list("object_store")}
    names = [name for name in enabled if name in stores and name not in disabled]
    return names[0] if len(set(names)) == 1 else None


def _resolved_provider() -> Any | None:
    if not get_capability_registry().list("object_store"):
        _register_object_stores()
    name = None if configured_capability_name("object_store") else _enabled_store_name()
    resolution = resolve_capability("object_store", name)
    if resolution is None:
        _refuse_missing_selection()
    return resolution.provider if resolution else None


def selected_object_store() -> Any | None:
    """The object store provider phlo.yaml selects, or None when it selects none."""
    if not configured_capability_name("object_store") and not _enabled_store_name():
        return None
    return _resolved_provider()


def enabled_object_store() -> Any | None:
    """The provider of the in-stack store phlo.yaml switches on by name, or None.

    Only ``services.enabled`` counts here, not a capability default or an
    ``object_store`` block: the store runs with the stack, so its own keys
    reach it. A generated container is told by the stack, so it needs neither
    the store's package nor its settings.
    """
    if addressing_from_environment(os.environ) is not None:
        return selected_store_from_environment(os.environ)
    if configured_capability_name("object_store") or not _enabled_store_name():
        return None
    return _resolved_provider()


def object_store_addressing(
    env: Mapping[str, str] | None = None, *, use_capability: bool = True
) -> ObjectStoreAddressing:
    """Return where the project's object store is (see the module docstring)."""
    found = addressing_from_environment(os.environ if env is None else env)
    if found is None and use_capability:
        provider = _resolved_provider()
        if isinstance(provider, AddressableObjectStore):
            found = provider.addressing()
    return found or bundled_addressing()


def object_store_clients(
    addressing: ObjectStoreAddressing | None = None,
) -> ObjectStoreClients | None:
    """The selected provider when it configures phlo's storage clients itself, else None.

    None means the store speaks S3 and clients configure themselves from the
    addressing. A store that speaks anything else without a provider here to
    configure the clients is an error, never an S3 client pointed at it.
    """
    store = addressing or object_store_addressing()
    if store.protocol == "s3":
        return None
    provider = selected_object_store()
    if isinstance(provider, ObjectStoreClients):
        return provider
    raise PhloConfigError(
        message=(
            f"The object store at {store.root} is reached over {store.protocol}://, "
            "but no installed provider configures phlo's storage clients for it"
        ),
        suggestions=["Install the provider phlo.yaml's object_store block names"],
    )


__all__ = [
    "enabled_object_store",
    "object_store_addressing",
    "object_store_clients",
    "selected_object_store",
]
