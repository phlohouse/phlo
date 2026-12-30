"""SeaweedFS service plugin package.

Runs SeaweedFS (Apache 2.0, S3-compatible object storage) as the stack's
object store, in a container or, with ``phlo services start --native``, as a
``weed mini`` process on this machine with no container at all.

Exports:
    SeaweedfsServicePlugin: Service plugin for the SeaweedFS ``weed mini`` server.
    SeaweedfsSettings: Configuration settings for SeaweedFS connectivity.
    get_settings: Cached factory function returning SeaweedfsSettings instance.
"""

from __future__ import annotations

from importlib import import_module
from importlib.metadata import version
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_seaweedfs.plugin import SeaweedfsServicePlugin
    from phlo_seaweedfs.settings import SeaweedfsSettings, get_settings

_EXPORTS: dict[str, tuple[str, str]] = {
    "SeaweedfsServicePlugin": ("phlo_seaweedfs.plugin", "SeaweedfsServicePlugin"),
    "SeaweedfsSettings": ("phlo_seaweedfs.settings", "SeaweedfsSettings"),
    "get_settings": ("phlo_seaweedfs.settings", "get_settings"),
}

__version__ = version("phlo-seaweedfs")

__all__ = [
    "SeaweedfsServicePlugin",
    "SeaweedfsSettings",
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
