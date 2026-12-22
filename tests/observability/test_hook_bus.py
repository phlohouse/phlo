"""Tests for hook bus behavior.

Locks the dispatch contract: filters gate delivery, lower priority numbers
run first, and the failure policy decides whether handler exceptions
propagate to the emitter.
"""

from typing import cast

import pytest
from phlo_testing.hooks import MockHookBus

from phlo.hooks import HookEvent, QualityResultEvent, TelemetryEvent
from phlo.plugins.hooks import AsyncHookHandler, FailurePolicy, HookFilter, HookRegistration

pytestmark = pytest.mark.core_regression


def test_hook_bus_filters_and_ordering() -> None:
    """Verify hook execution order honors filters and priority."""
    bus = MockHookBus()
    calls: list[str] = []

    def handler_a(_event) -> None:
        """Record invocation of the lower-priority handler."""
        calls.append("a")

    def handler_b(_event) -> None:
        """Record invocation of the higher-priority handler."""
        calls.append("b")

    bus.register(
        HookRegistration(
            hook_name="handler_a",
            handler=handler_a,
            priority=10,
            filters=HookFilter(event_types={"quality.result"}, asset_keys={"asset"}),
        ),
        plugin_name="plugin_a",
    )
    bus.register(
        HookRegistration(
            hook_name="handler_b",
            handler=handler_b,
            priority=5,
            filters=HookFilter(event_types={"quality.result"}),
        ),
        plugin_name="plugin_b",
    )

    event = QualityResultEvent(
        event_type="quality.result",
        asset_key="asset",
        check_name="null_check",
        passed=True,
    )
    bus.emit(event)
    assert calls == ["b", "a"]

    # handler_a filters on the asset key; handler_b subscribes to the event type.
    bus.emit(
        QualityResultEvent(
            event_type="quality.result",
            asset_key="other-asset",
            check_name="null_check",
            passed=True,
        )
    )
    assert calls == ["b", "a", "b"]

    # Neither handler subscribes to telemetry events.
    bus.emit(TelemetryEvent(event_type="telemetry.metric", name="test.metric", value=1))
    assert calls == ["b", "a", "b"]


def test_hook_bus_failure_policy_raise() -> None:
    """Verify exceptions propagate when failure policy is set to raise."""
    bus = MockHookBus()

    def handler(_event) -> None:
        """Raise a fixed error to validate failure propagation behavior."""
        raise RuntimeError("boom")

    bus.register(
        HookRegistration(
            hook_name="raise_hook",
            handler=handler,
            failure_policy=FailurePolicy.RAISE,
        ),
        plugin_name="plugin_raise",
    )

    event = QualityResultEvent(
        event_type="quality.result",
        asset_key="asset",
        check_name="null_check",
        passed=False,
    )

    with pytest.raises(RuntimeError, match="boom"):
        bus.emit(event)


@pytest.mark.anyio
async def test_hook_bus_emit_async_supports_mixed_handlers() -> None:
    """Verify async emit supports sync, async function, and async object handlers."""
    bus = MockHookBus()
    calls: list[str] = []

    def sync_handler(_event) -> None:
        calls.append("sync")

    async def async_handler(_event) -> None:
        calls.append("async")

    class AsyncObjectHandler:
        async def handle_event_async(self, _event: HookEvent) -> None:
            calls.append("async-object")

    bus.register(
        HookRegistration(
            hook_name="sync_handler",
            handler=sync_handler,
            priority=20,
            filters=HookFilter(event_types={"quality.result"}),
        ),
        plugin_name="plugin_sync",
    )
    bus.register(
        HookRegistration(
            hook_name="async_handler",
            handler=async_handler,
            priority=10,
            filters=HookFilter(event_types={"quality.result"}),
        ),
        plugin_name="plugin_async",
    )
    bus.register(
        HookRegistration(
            hook_name="async_object_handler",
            handler=cast(AsyncHookHandler, AsyncObjectHandler()),
            priority=5,
            filters=HookFilter(event_types={"quality.result"}),
        ),
        plugin_name="plugin_async_object",
    )

    event = QualityResultEvent(
        event_type="quality.result",
        asset_key="asset",
        check_name="null_check",
        passed=True,
    )

    await bus.emit_async(event)
    assert calls == ["async-object", "async", "sync"]


def test_hook_bus_sync_emit_rejects_async_handlers() -> None:
    """Verify sync emit rejects async handlers and points callers to emit_async."""
    bus = MockHookBus()

    async def async_handler(_event) -> None:
        return None

    bus.register(
        HookRegistration(
            hook_name="async_handler",
            handler=async_handler,
            failure_policy=FailurePolicy.RAISE,
        ),
        plugin_name="plugin_async",
    )

    event = QualityResultEvent(
        event_type="quality.result",
        asset_key="asset",
        check_name="null_check",
        passed=True,
    )

    with pytest.raises(TypeError, match="emit_async"):
        bus.emit(event)


def test_hook_bus_sync_emit_rejects_async_handlers_with_log_policy() -> None:
    """Verify async/sync mismatch TypeError is never swallowed by LOG policy."""
    bus = MockHookBus()

    async def async_handler(_event) -> None:
        return None

    bus.register(
        HookRegistration(
            hook_name="async_handler",
            handler=async_handler,
            failure_policy=FailurePolicy.LOG,
        ),
        plugin_name="plugin_async",
    )

    event = QualityResultEvent(
        event_type="quality.result",
        asset_key="asset",
        check_name="null_check",
        passed=True,
    )

    with pytest.raises(TypeError, match="emit_async"):
        bus.emit(event)


def test_hook_bus_filter_with_no_tags_passes_all_events() -> None:
    """Verify events are not rejected when filters.tags is None (issue #344)."""
    bus = MockHookBus()
    calls: list[str] = []

    def handler(_event) -> None:
        calls.append("called")

    bus.register(
        HookRegistration(
            hook_name="handler",
            handler=handler,
            priority=10,
            filters=HookFilter(event_types={"quality.result"}),
        ),
        plugin_name="plugin",
    )

    event = QualityResultEvent(
        event_type="quality.result",
        asset_key="asset",
        check_name="null_check",
        passed=True,
        tags=None,
    )
    bus.emit(event)
    assert calls == ["called"]


def test_concurrent_first_use_registers_each_hook_once(monkeypatch: pytest.MonkeyPatch) -> None:
    # Discovery runs without a lock (it logs, and logging routes through the bus),
    # so two threads can both discover; only one may register.
    import threading

    import phlo.hooks.bus as bus_module
    import phlo.plugins.discovery.registry as registry_module
    from phlo.hooks.bus import HookBus
    from phlo.plugins.hooks import HookProvider

    class Provider(HookProvider):
        def get_hooks(self):
            return [HookRegistration(hook_name="counted", handler=lambda event: None)]

    provider = Provider()

    class Registry:
        version = 1

        def list_all_plugins(self):
            return {"hook": ["counted"]}

        def get(self, family, name):
            return provider

    both_discovering = threading.Barrier(2, timeout=5)
    monkeypatch.setattr(bus_module, "discover_plugins", lambda *_, **__: both_discovering.wait())
    monkeypatch.setattr(registry_module, "get_global_registry", lambda: Registry())

    bus = HookBus()
    threads = [threading.Thread(target=bus._ensure_discovered) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert [hook.hook_name for hook in bus._hooks].count("counted") == 1


class _FakeRegistry:
    """Registry stand-in whose plugins and version tests change directly."""

    def __init__(self) -> None:
        self.version = 0
        self.plugins: dict[tuple[str, str], object] = {}

    def add(self, family: str, name: str, plugin: object) -> None:
        self.plugins[(family, name)] = plugin
        self.version += 1

    def list_all_plugins(self) -> dict[str, list[str]]:
        families: dict[str, list[str]] = {}
        for family, name in self.plugins:
            families.setdefault(family, []).append(name)
        return families

    def get(self, family: str, name: str) -> object | None:
        return self.plugins.get((family, name))


def _recording_provider(calls: list[str], label: str):
    from phlo.plugins.hooks import HookProvider

    class Provider(HookProvider):
        def get_hooks(self):
            return [HookRegistration(hook_name=label, handler=lambda event: calls.append(label))]

    return Provider()


def _quality_event() -> QualityResultEvent:
    return QualityResultEvent(
        event_type="quality.result",
        asset_key="a",
        check_name="c",
        passed=True,
        tags=None,
    )


def test_first_use_loads_only_the_hook_plugin_family(monkeypatch: pytest.MonkeyPatch) -> None:
    # Loading every family imports every installed plugin and costs seconds on
    # the first warning a process logs; hooks live in the hook family.
    import phlo.hooks.bus as bus_module
    import phlo.plugins.discovery.registry as registry_module

    requested: list[tuple[tuple, dict]] = []
    monkeypatch.setattr(
        bus_module, "discover_plugins", lambda *args, **kwargs: requested.append((args, kwargs))
    )
    monkeypatch.setattr(registry_module, "get_global_registry", _FakeRegistry)

    bus_module.HookBus().emit(_quality_event())

    assert requested == [(("hook",), {"auto_register": True})]


def test_hook_provider_from_a_family_loaded_later_receives_events(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import phlo.hooks.bus as bus_module
    import phlo.plugins.discovery.registry as registry_module

    registry = _FakeRegistry()
    calls: list[str] = []
    registry.add("hook", "early", _recording_provider(calls, "early"))
    monkeypatch.setattr(bus_module, "discover_plugins", lambda *args, **kwargs: None)
    monkeypatch.setattr(registry_module, "get_global_registry", lambda: registry)

    bus = bus_module.HookBus()
    bus.emit(_quality_event())
    assert calls == ["early"]

    registry.add("service", "late", _recording_provider(calls, "late"))
    calls.clear()
    bus.emit(_quality_event())
    assert sorted(calls) == ["early", "late"]


def test_replaced_plugin_keeps_its_first_hooks_once(monkeypatch: pytest.MonkeyPatch) -> None:
    import phlo.hooks.bus as bus_module
    import phlo.plugins.discovery.registry as registry_module

    registry = _FakeRegistry()
    calls: list[str] = []
    registry.add("hook", "same", _recording_provider(calls, "first"))
    monkeypatch.setattr(bus_module, "discover_plugins", lambda *args, **kwargs: None)
    monkeypatch.setattr(registry_module, "get_global_registry", lambda: registry)

    bus = bus_module.HookBus()
    bus.emit(_quality_event())
    registry.add("hook", "same", _recording_provider(calls, "second"))
    calls.clear()
    bus.emit(_quality_event())

    assert calls == ["first"]


def test_registry_version_changes_on_every_membership_change() -> None:
    from phlo.plugins.base.plugin import PluginMetadata
    from phlo.plugins.discovery.registry import PluginRegistry
    from phlo.plugins.hooks import HookPlugin

    class Plugin(HookPlugin):
        @property
        def metadata(self) -> PluginMetadata:
            return PluginMetadata(name="versioned", version="1.0.0")

    registry = PluginRegistry()
    seen = [registry.version]
    registry.register("hook", Plugin())
    seen.append(registry.version)
    registry.register("hook", Plugin(), replace=True)
    seen.append(registry.version)
    registry.remove("hook", "versioned")
    seen.append(registry.version)
    registry.clear()
    seen.append(registry.version)

    assert len(set(seen)) == len(seen)


def test_provider_whose_hooks_fail_is_tried_again_without_duplicates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import phlo.hooks.bus as bus_module
    import phlo.plugins.discovery.registry as registry_module
    from phlo.plugins.hooks import HookProvider

    registry = _FakeRegistry()
    calls: list[str] = []
    attempts: list[int] = []

    class Flaky(HookProvider):
        def get_hooks(self):
            attempts.append(1)
            yield HookRegistration(hook_name="flaky", handler=lambda event: calls.append("flaky"))
            if len(attempts) == 1:
                raise RuntimeError("not ready")

    monkeypatch.setattr(bus_module, "discover_plugins", lambda *args, **kwargs: None)
    monkeypatch.setattr(registry_module, "get_global_registry", lambda: registry)
    bus = bus_module.HookBus()
    bus.emit(_quality_event())

    registry.add("service", "flaky", Flaky())
    with pytest.raises(RuntimeError):
        bus.emit(_quality_event())
    calls.clear()
    bus.emit(_quality_event())

    assert calls == ["flaky"]
    assert [hook.hook_name for hook in bus._hooks].count("flaky") == 1


def test_a_private_run_reaches_only_hooks_that_declare_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """On a private copy, a hook that acts on the live project is not called."""
    bus = MockHookBus()
    calls: list[str] = []
    for name, private in (("records", True), ("alerts", False)):
        bus.register(
            HookRegistration(
                hook_name=name,
                handler=lambda _event, name=name: calls.append(name),
                private_runs=private,
            ),
            plugin_name=name,
        )
    event = TelemetryEvent(event_type="telemetry.log", name="x")

    monkeypatch.setenv("PHLO_PRIVATE_RUN", "true")
    bus.emit(event)
    assert calls == ["records"]

    monkeypatch.delenv("PHLO_PRIVATE_RUN")
    bus.emit(event)
    assert sorted(calls) == ["alerts", "records", "records"]
