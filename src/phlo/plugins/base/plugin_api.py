"""The plugin API version and the check that installed plugins match it.

A plugin package is built against one version of the plugin contracts: the
base classes in ``phlo.plugins.base``, the capability specifications, the hook
envelope and ``service.yaml``. ``PLUGIN_API_VERSION`` names that contract as
``MAJOR.MINOR``. The major number changes only when a contract changes
incompatibly; the minor number when one grows. Each plugin declares the range
it works with in ``PluginMetadata.plugin_api``, for example ``">=1.0,<2"``.

Discovery refuses an installed plugin that declares no range, an unreadable
range, or a range that excludes the running version (fail closed). The
refusal names the plugin and the versions, so the fix is to upgrade or pin the
plugin package.
"""

from __future__ import annotations

from dataclasses import dataclass

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import Version

__all__ = [
    "PLUGIN_API_VERSION",
    "PluginApiMismatch",
    "plugin_api_mismatch",
]

PLUGIN_API_VERSION = "1.0"
"""The plugin contract version this phlo provides, as ``MAJOR.MINOR``."""


@dataclass(frozen=True, slots=True)
class PluginApiMismatch:
    """Why an installed plugin cannot be loaded by this phlo."""

    reason: str
    """``plugin_api_undeclared``, ``plugin_api_invalid`` or ``plugin_api_incompatible``."""

    message: str


def plugin_api_mismatch(
    plugin_name: str, declared: str, provided: str = PLUGIN_API_VERSION
) -> PluginApiMismatch | None:
    """Return why ``declared`` does not accept ``provided``, or None when it does."""
    if not declared.strip():
        return PluginApiMismatch(
            "plugin_api_undeclared",
            f"Plugin {plugin_name!r} does not declare the plugin API it supports. "
            f"This phlo provides plugin API {provided}; set "
            f"PluginMetadata(plugin_api='>={provided},<{Version(provided).major + 1}') "
            "in the plugin, or install a release of it that does.",
        )
    try:
        accepted = SpecifierSet(declared)
    except InvalidSpecifier:
        return PluginApiMismatch(
            "plugin_api_invalid",
            f"Plugin {plugin_name!r} declares plugin_api={declared!r}, which is not a "
            "version range such as '>=1.0,<2'.",
        )
    if Version(provided) not in accepted:
        return PluginApiMismatch(
            "plugin_api_incompatible",
            f"Plugin {plugin_name!r} supports plugin API {declared}, but this phlo "
            f"provides {provided}. Install a release of the plugin that supports "
            f"{provided}, or a phlo release whose plugin API it accepts.",
        )
    return None
