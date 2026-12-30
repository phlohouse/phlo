"""RustFS service plugin package.

This package provides a phlo plugin for integrating RustFS (Rust-based S3-compatible
object storage) into the data platform. It exposes service definitions for running
RustFS containers and bucket initialization, along with resource providers for
S3-compatible storage capabilities.

Exports:
    RustfsServicePlugin: Main service plugin for running RustFS container.
    RustfsSettings: Configuration settings for RustFS connectivity.
    get_settings: Cached factory function returning RustfsSettings instance.

Example:
    >>> from phlo_rustfs import RustfsSettings, get_settings
    >>> settings = get_settings()
    >>> print(settings.rustfs_endpoint())
    "localhost:9000"

"""

from __future__ import annotations

from importlib import import_module
from importlib.metadata import version
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_rustfs.plugin import RustfsServicePlugin
    from phlo_rustfs.settings import RustfsSettings, get_settings

_EXPORTS: dict[str, tuple[str, str]] = {
    "RustfsServicePlugin": ("phlo_rustfs.plugin", "RustfsServicePlugin"),
    "RustfsSettings": ("phlo_rustfs.settings", "RustfsSettings"),
    "get_settings": ("phlo_rustfs.settings", "get_settings"),
}

__version__ = version("phlo-rustfs")

__all__ = [
    "RustfsServicePlugin",
    "RustfsSettings",
    "get_settings",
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
