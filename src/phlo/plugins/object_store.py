"""Answer where the project's object store is, for any installed provider.

1. Inside a generated container the stack sets the addressing from the bound
   ``object_store`` role (``PHLO_OBJECT_STORE_ROOT``, ``S3_ENDPOINT``,
   ``AWS_REGION``, ``S3_PATH_STYLE_ACCESS``).
2. Elsewhere (the host, or a container the stack does not configure) the
   selected ``object_store`` capability answers through ``addressing()``.
3. Without either, the bundled MinIO layout applies, as it always has.

A provider that phlo.yaml selects but this process cannot load is an error,
never a fall back to MinIO. The shared types live in
``phlo.config.object_store``.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any

from phlo.capabilities.interfaces import ObjectStore
from phlo.capabilities.registry import get_capability_registry, register_capability
from phlo.capabilities.resolver import configured_capability_name, resolve_capability
from phlo.config.network import inside_container
from phlo.config.object_store import (
    AddressableObjectStore,
    ObjectStoreAddressing,
    ObjectStoreClients,
    addressing_from_environment,
    bundled_addressing,
)
from phlo.config.secrets import MissingSecretError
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


def _resolved_provider() -> Any | None:
    if not get_capability_registry().list("object_store"):
        _register_object_stores()
    resolution = resolve_capability("object_store")
    if resolution is None:
        _refuse_missing_selection()
    return resolution.provider if resolution else None


def selected_object_store() -> Any | None:
    """The object store provider phlo.yaml selects, or None when it selects none."""
    if not configured_capability_name("object_store"):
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


def project_credentials(access_key: str, secret_key: str) -> tuple[str, str]:
    """Return the object store's own credentials when these came from the caller's shell.

    A generated container sets ``AWS_ACCESS_KEY_ID`` to the project's key. On
    the host the same variable is the user's own cloud login, which the
    project's store refuses, so there the store's provider answers instead.
    Without a provider that knows its credentials, the given ones are kept.
    """
    if inside_container() or access_key != os.environ.get("AWS_ACCESS_KEY_ID"):
        return access_key, secret_key
    provider = _resolved_provider()
    if not isinstance(provider, ObjectStore):
        return access_key, secret_key
    try:
        connection = provider.to_sling_connection()
    except MissingSecretError:
        return access_key, secret_key
    own = connection.get("access_key_id"), connection.get("secret_access_key")
    return (str(own[0]), str(own[1])) if all(own) else (access_key, secret_key)


__all__ = [
    "project_credentials",
    "object_store_addressing",
    "object_store_clients",
    "selected_object_store",
]
