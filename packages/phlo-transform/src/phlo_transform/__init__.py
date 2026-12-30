"""phlo-transform integration for phlo.

Provides the ``transform`` asset and transformation providers, the
``phlo transform`` CLI, and typed access to a phlo-transform workspace. The
Rust engine is the source of truth for compilation, planning, execution, and
tests; this package adapts its JSON reports to phlo capability specs.
"""

from __future__ import annotations

from importlib import import_module
from importlib.metadata import version
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_transform.assets import build_transform_asset_specs
    from phlo_transform.workspace import TransformWorkspace, load_workspace

_EXPORTS: dict[str, tuple[str, str]] = {
    "build_transform_asset_specs": ("phlo_transform.assets", "build_transform_asset_specs"),
    "TransformWorkspace": ("phlo_transform.workspace", "TransformWorkspace"),
    "load_workspace": ("phlo_transform.workspace", "load_workspace"),
}

__version__ = version("phlo-transform")

__all__ = [
    "TransformWorkspace",
    "__version__",
    "build_transform_asset_specs",
    "load_workspace",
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
