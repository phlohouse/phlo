"""Answer where the project's object store is, for any installed provider.

1. Inside a generated container the stack sets the addressing from the bound
   ``object_store`` role (``PHLO_OBJECT_STORE_ROOT``, ``S3_ENDPOINT``,
   ``AWS_REGION``, ``S3_PATH_STYLE_ACCESS``).
2. Elsewhere (the host, or a container the stack does not configure) the
   selected ``object_store`` capability answers through ``addressing()``.
   phlo.yaml selects it with ``capabilities.defaults.object_store``, an
   ``object_store`` block, or by enabling the service that provides it
   (``services.enabled: [rustfs]``, as in-stack services are bound).
3. Without either, the bundled MinIO layout applies, as it always has.

A provider that phlo.yaml selects but this process cannot load is an error,
never a fall back to MinIO. The shared types live in
``phlo.config.object_store``.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

from phlo.capabilities.registry import get_capability_registry, register_capability
from phlo.capabilities.resolver import (
    configured_capability_name,
    enabled_provider_name,
    resolve_capability,
)
from phlo.config.network import inside_container, resolve_url
from phlo.config.object_store import (
    BUNDLED_ENDPOINT,
    AddressableObjectStore,
    ObjectStoreAddressing,
    ObjectStoreClients,
    S3Access,
    S3AccessibleObjectStore,
    addressing_from_environment,
    bundled_addressing,
    selected_store_from_environment,
    stack_access_from_environment,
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


def _resolved_provider() -> Any | None:
    if not get_capability_registry().list("object_store"):
        _register_object_stores()
    resolution = resolve_capability("object_store")
    if resolution is None:
        _refuse_missing_selection()
    return resolution.provider if resolution else None


def _enabled_store_name() -> str | None:
    """The in-stack store phlo.yaml switches on by name, when just one is."""
    if not get_capability_registry().list("object_store"):
        _register_object_stores()
    stores = [spec.name for spec in get_capability_registry().list("object_store")]
    return enabled_provider_name("object_store", stores)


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
            "but no installed package configures phlo's storage clients for it"
        ),
        suggestions=["Install the package phlo.yaml's object_store block names"],
    )


def s3_client_access(
    *,
    endpoint: str | None = None,
    access_key: str | None = None,
    secret_key: str | None = None,
    secret_name: str,
) -> S3Access:
    """Fill in how this process reaches the project's S3 object store.

    Values the caller has (its own settings, which a generated container sets)
    win. In a generated container the rest come from the stack's environment,
    and elsewhere from the store's provider, so a command on the host
    reaches MinIO, RustFS or a bucket outside the stack at its published address
    with its own keys, without naming any store. The address the stack's
    services use for that store means nothing on the host, so there it is
    replaced by the provider's too. A key nobody has is empty, and the caller
    refuses to go on without it, naming ``secret_name``: the store's own secret
    when a provider answers, else the caller's setting passed here.
    """
    stack = stack_access_from_environment(os.environ)
    if stack is not None:
        endpoint = endpoint or stack.endpoint
        access_key = access_key or stack.access_key
        if not secret_key and stack.secret_key:
            secret_key, secret_name = stack.secret_key, stack.secret_name
    if not (endpoint and access_key and secret_key and inside_container()):
        provider = _resolved_provider()
        if isinstance(provider, S3AccessibleObjectStore):
            own = provider.s3_access()
            if not endpoint or (
                not inside_container() and _same_server(endpoint, provider.addressing().endpoint)
            ):
                endpoint = own.endpoint
            access_key = access_key or own.access_key
            if not secret_key:
                secret_key, secret_name = own.secret_key, own.secret_name
    endpoint = endpoint or object_store_addressing().endpoint
    # The bundled layout applies without a provider that knows its published port.
    bundled = _same_address(endpoint, BUNDLED_ENDPOINT)
    return S3Access(
        endpoint=resolve_url(endpoint, port_env_var="MINIO_API_PORT" if bundled else None),
        access_key=access_key or "",
        secret_key=secret_key or "",
        secret_name=secret_name,
    )


# Storage addresses a REST catalog server may hand back with each table.
_CLIENT_ADDRESS_KEYS = ("s3.endpoint",)


def keep_client_storage_address(catalog: Any) -> Any:
    """Make a PyIceberg REST catalogue read table files at this process's address.

    A REST catalogue server (Nessie, Polaris) returns, with every table, the
    object store address the stack's services use, and PyIceberg prefers it to
    the client's own. On the host that address does not resolve, so table reads
    from a host-side command fail. The client's address is the one that is
    right for this process, inside the stack or not, so it is kept.
    """
    properties = getattr(catalog, "properties", None)
    if not isinstance(properties, Mapping):
        return catalog
    pinned = {key: properties[key] for key in _CLIENT_ADDRESS_KEYS if properties.get(key)}
    load_file_io = getattr(catalog, "_load_file_io", None)
    if not pinned or not callable(load_file_io):
        return catalog

    def _load_file_io(properties: Mapping[str, Any] | None = None, location: str | None = None):
        return load_file_io({**(properties or {}), **pinned}, location)

    catalog._load_file_io = _load_file_io
    return catalog


def _same_server(url: str, other: str) -> bool:
    """Whether two URLs reach one server the same way: scheme, host and port."""
    return urlsplit(url).scheme == urlsplit(other).scheme and _same_address(url, other)


def _same_address(url: str, other: str) -> bool:
    """Whether two URLs name one host and port, a port left out being the scheme's."""
    first, second = (
        (parts.hostname, parts.port or (443 if parts.scheme == "https" else 80))
        for parts in (urlsplit(url), urlsplit(other))
    )
    return first == second


__all__ = [
    "enabled_object_store",
    "keep_client_storage_address",
    "object_store_addressing",
    "object_store_clients",
    "s3_client_access",
    "selected_object_store",
]
