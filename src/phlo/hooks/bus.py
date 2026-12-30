"""Hook bus dispatching events to registered plugin handlers.

Handlers run in ascending priority order with deterministic tie-breaking;
per-handler failure policy decides whether an error aborts dispatch or lets
remaining handlers run. Core hook providers register lazily on first emit.
"""

from __future__ import annotations

import inspect
import threading
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from phlo.logging_context import get_logger
from phlo.plugins.discovery._plugin_loading import discover_plugins
from phlo.plugins.hooks import (
    AsyncHookHandler,
    FailurePolicy,
    HookFilter,
    HookHandler,
    HookProvider,
    HookRegistration,
)

if TYPE_CHECKING:
    from phlo.hooks.events import HookEvent

logger = get_logger(__name__)

# The plugin family whose entry points (phlo.plugins.hooks) exist to provide hooks.
HOOK_FAMILY = "hook"


@dataclass(frozen=True)
class RegisteredHook:
    """Internal record for a registered hook handler."""

    plugin_name: str
    hook_name: str
    handler: (
        Callable[[HookEvent], None]
        | Callable[[HookEvent], Awaitable[None]]
        | HookHandler
        | AsyncHookHandler
    )
    priority: int
    filters: HookFilter | None
    failure_policy: FailurePolicy
    private_runs: bool = False


class HookBus:
    """Dispatch hook events to registered handlers.

    Handlers run in ascending priority order, with ties broken by plugin name
    then hook name so dispatch order is fully deterministic. A handler failure
    stops dispatch only when the failure policy says so; IGNORE and LOG let
    remaining handlers run.
    """

    def __init__(self) -> None:
        """Initialize hook bus storage and lazy-discovery state."""
        self._hooks: list[RegisteredHook] = []
        self._discovered = False
        # Registry plugins already considered, so later looks only add newcomers.
        self._seen_keys: set[tuple[str, str]] = set()
        self._seen_registry: object | None = None
        self._seen_version = -1
        # Guards only the final registration, never discovery itself: discovery
        # takes the plugin registry's lock and logs, and logging routes through
        # this bus, so holding a lock across it can deadlock another thread.
        self._registration_lock = threading.Lock()

    def emit(self, event: HookEvent) -> None:
        """Emit an event to all matching hooks."""
        self._ensure_discovered()
        for hook in self._ordered_hooks():
            if hook.filters and not self._matches_filters(hook.filters, event):
                continue
            # TypeErrors always propagate and never reach the failure policy:
            # they signal a dispatch misuse such as an async handler invoked
            # through the sync path, which no policy should absorb. Handler
            # bugs surface as any other exception type instead.
            try:
                self._invoke_handler(hook.handler, event)
            except TypeError:
                raise
            except Exception as exc:
                if self._handle_failure(hook=hook, error=exc):
                    continue
                raise

    async def emit_async(self, event: HookEvent) -> None:
        """Emit an event asynchronously to all matching hooks."""
        self._ensure_discovered()
        for hook in self._ordered_hooks():
            if hook.filters and not self._matches_filters(hook.filters, event):
                continue
            try:
                await self._invoke_handler_async(hook.handler, event)
            except TypeError:
                raise
            except Exception as exc:
                if self._handle_failure(hook=hook, error=exc):
                    continue
                raise

    def _ordered_hooks(self) -> list[RegisteredHook]:
        """The hooks to call now, in order.

        A run on a private copy of the lakehouse reaches only the hooks that declare
        they record and do nothing else.
        """
        from phlo.config.process import get_process_settings

        private = get_process_settings().phlo_private_run
        return sorted(
            (hook for hook in self._hooks if hook.private_runs or not private),
            key=lambda item: (item.priority, item.plugin_name, item.hook_name),
        )

    def register(self, registration: HookRegistration, *, plugin_name: str) -> None:
        """Register a hook handler."""
        self._hooks.append(
            RegisteredHook(
                plugin_name=plugin_name,
                hook_name=registration.hook_name,
                handler=registration.handler,
                priority=registration.priority,
                filters=registration.filters,
                failure_policy=registration.failure_policy,
                private_runs=registration.private_runs,
            )
        )

    def register_provider(self, provider: HookProvider, *, plugin_name: str | None = None) -> None:
        """Register hooks from a provider."""
        resolved_name = plugin_name or _resolve_plugin_name(provider) or "unknown"
        # Collect first, so a provider that fails halfway registers nothing.
        for hook in list(provider.get_hooks()):
            self.register(hook, plugin_name=resolved_name)

    def clear(self) -> None:
        """Remove all registered hooks."""
        self._hooks.clear()
        self._discovered = False
        self._seen_keys.clear()
        self._seen_registry = None
        self._seen_version = -1

    def _ensure_discovered(self) -> None:
        """Register core hooks and hook plugins on first use, then follow the registry.

        Only the hook plugin family is loaded here: loading every family costs
        seconds per process (it imports every installed service, CLI and
        resource plugin), and the first warning a process logs would pay it.
        A plugin from another family that also provides hooks joins as soon as
        its family is loaded, because the registry's version changes then.

        Two threads may both discover on first use; only the first registers, so
        no hook is registered twice.
        """
        if self._discovered:
            self._follow_registry()
            return
        from phlo.hooks.telemetry import CoreTelemetryHookProvider
        from phlo.run_evidence.hooks import CoreRunEvidenceHookProvider

        core: list[tuple[HookProvider, str | None]] = [
            (CoreTelemetryHookProvider(), "core"),
            (CoreRunEvidenceHookProvider(), "core"),
        ]
        discover_plugins(HOOK_FAMILY, auto_register=True)
        registry, version, joined = _registry_hook_providers()
        with self._registration_lock:
            if self._discovered:
                return
            for provider, plugin_name in core:
                self.register_provider(provider, plugin_name=plugin_name)
            self._register_joined(registry, version, joined)
            self._discovered = True

    def _follow_registry(self) -> None:
        """Register hook providers that joined the plugin registry since the last look."""
        from phlo.plugins.discovery.registry import get_global_registry

        registry = get_global_registry()
        if registry is self._seen_registry and registry.version == self._seen_version:
            return
        # Read the registry before taking the registration lock: the registry's
        # own lock is held while plugins initialize and log through this bus.
        registry, version, joined = _registry_hook_providers()
        with self._registration_lock:
            self._register_joined(registry, version, joined)

    def _register_joined(
        self,
        registry: object,
        version: int,
        joined: list[tuple[tuple[str, str], HookProvider]],
    ) -> None:
        """Register providers not seen before; the caller holds the registration lock."""
        for key, provider in joined:
            # A replaced or re-registered plugin keeps its first hooks, as before.
            if key in self._seen_keys:
                continue
            # Marked seen only once registered: a provider whose get_hooks()
            # raised is tried again at the next event instead of being lost.
            self.register_provider(provider, plugin_name=_resolve_plugin_name(provider) or key[1])
            self._seen_keys.add(key)
        self._seen_registry = registry
        self._seen_version = version

    @staticmethod
    def _invoke_handler(
        handler: (
            Callable[[HookEvent], None]
            | Callable[[HookEvent], Awaitable[None]]
            | HookHandler
            | AsyncHookHandler
        ),
        event: HookEvent,
    ) -> None:
        """Dispatch a hook handler regardless of implementation style."""
        if isinstance(handler, AsyncHookHandler):
            raise TypeError(
                "Async hook handler requires HookBus.emit_async(). "
                "Use a sync handler or call emit_async for this event."
            )
        if isinstance(handler, HookHandler):
            handler.handle_event(event)
            return
        result = handler(event)
        # Close the orphaned coroutine before raising so it does not linger
        # until garbage collection and emit a "never awaited" warning.
        if inspect.isawaitable(result):
            if inspect.iscoroutine(result):
                result.close()
            raise TypeError(
                "Async hook function requires HookBus.emit_async(). "
                "Use a sync handler or call emit_async for this event."
            )

    @staticmethod
    async def _invoke_handler_async(
        handler: (
            Callable[[HookEvent], None]
            | Callable[[HookEvent], Awaitable[None]]
            | HookHandler
            | AsyncHookHandler
        ),
        event: HookEvent,
    ) -> None:
        """Dispatch a hook handler from an async execution context."""
        if isinstance(handler, AsyncHookHandler):
            await handler.handle_event_async(event)
            return
        if isinstance(handler, HookHandler):
            handler.handle_event(event)
            return
        result = handler(event)
        if inspect.isawaitable(result):
            await result

    @staticmethod
    def _handle_failure(*, hook: RegisteredHook, error: Exception) -> bool:
        """Apply failure policy, returning True when dispatch should continue."""
        policy = hook.failure_policy
        if policy == FailurePolicy.IGNORE:
            return True
        if policy == FailurePolicy.LOG:
            logger.exception(
                "Hook failed: %s.%s (%s)",
                hook.plugin_name,
                hook.hook_name,
                error,
            )
            return True
        return False

    @staticmethod
    def _matches_filters(filters: HookFilter, event: HookEvent) -> bool:
        """Return whether an event satisfies the provided hook filters."""
        if filters.event_types and event.event_type not in filters.event_types:
            return False
        if filters.asset_keys:
            event_asset_keys = _event_asset_keys(event)
            if not event_asset_keys or not filters.asset_keys.intersection(event_asset_keys):
                return False
        return filters.tags is None or all(event.tags.get(k) == v for k, v in filters.tags.items())


def _event_asset_keys(event: HookEvent) -> set[str]:
    """Collect asset keys from hook event payloads."""
    keys: set[str] = set()
    asset_key = getattr(event, "asset_key", None)
    if isinstance(asset_key, str):
        keys.add(asset_key)
    asset_keys = getattr(event, "asset_keys", None)
    if isinstance(asset_keys, Iterable) and not isinstance(asset_keys, (str, bytes)):
        for item in asset_keys:
            if isinstance(item, str):
                keys.add(item)
    return keys


def _registry_hook_providers() -> tuple[object, int, list[tuple[tuple[str, str], HookProvider]]]:
    """Return the global registry, its version and its hook providers keyed by family and name."""
    from phlo.plugins.discovery.registry import get_global_registry

    registry = get_global_registry()
    version = registry.version
    providers: list[tuple[tuple[str, str], HookProvider]] = []
    for family, names in registry.list_all_plugins().items():
        for name in names:
            plugin = registry.get(family, name)
            if isinstance(plugin, HookProvider):
                providers.append(((family, name), plugin))
    return registry, version, providers


def _resolve_plugin_name(provider: Any) -> str | None:
    """Resolve a plugin name from a provider metadata attribute."""
    metadata = getattr(provider, "metadata", None)
    if metadata is None:
        return None
    return getattr(metadata, "name", None)


_GLOBAL_HOOK_BUS = HookBus()


def get_hook_bus() -> HookBus:
    """Return the global hook bus singleton."""
    return _GLOBAL_HOOK_BUS
