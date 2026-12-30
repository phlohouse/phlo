"""phlo monitor: a live terminal view of a phlo lakehouse.

The ``monitor`` command (``phlo_monitor.cli``) starts the screen, a compiled
program found by ``phlo_monitor.screen``, which reads the lakehouse through
``phlo monitor --feed`` (``phlo.monitor.feed``).
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_monitor.screen import ScreenMissing, binary_path, target

_EXPORTS: dict[str, tuple[str, str]] = {
    "ScreenMissing": ("phlo_monitor.screen", "ScreenMissing"),
    "binary_path": ("phlo_monitor.screen", "binary_path"),
    "target": ("phlo_monitor.screen", "target"),
}

__all__ = [
    "ScreenMissing",
    "binary_path",
    "target",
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
