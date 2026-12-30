"""Load Excel workbooks into typed tables, laid out as the project's stencils say.

A stencil (``stencils/<name>.stencil.yaml``) says which cells and ranges of a
workbook hold what. A files source that names the ``stencil`` parser loads every
workbook that fits one: see :mod:`phlo_stencil.parser`.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_stencil.parser import StencilParser

_EXPORTS: dict[str, tuple[str, str]] = {
    "StencilParser": ("phlo_stencil.parser", "StencilParser"),
}

__all__ = [
    "StencilParser",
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
