"""OpenTelemetry instrumentation for phlo hook events.

This module provides the public API for the phlo-otel package, exposing
the core OpenTelemetry components (tracer, meter, log emitter) and lifecycle
management functions.

Example:
    from phlo_otel import get_tracer, get_meter

    tracer = get_tracer()
    meter = get_meter()

    with tracer.start_as_current_span("my_operation") as span:
        counter = meter.create_counter("operations")
        counter.add(1)

"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_otel.provider import get_log_emitter, get_meter, get_tracer, shutdown_otel

_EXPORTS: dict[str, tuple[str, str]] = {
    "get_log_emitter": ("phlo_otel.provider", "get_log_emitter"),
    "get_meter": ("phlo_otel.provider", "get_meter"),
    "get_tracer": ("phlo_otel.provider", "get_tracer"),
    "shutdown_otel": ("phlo_otel.provider", "shutdown_otel"),
}

__all__ = [
    "get_log_emitter",
    "get_tracer",
    "get_meter",
    "shutdown_otel",
]


def __getattr__(name: str) -> Any:
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = target
    value = getattr(import_module(module_name), attr_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted([*globals(), *_EXPORTS])
