"""Core contracts and discovery helpers for Observatory extensions.

Defines the pydantic manifest contract (routes, slots, nav items, settings
panels) and the plugin base class for Observatory UI extensions. Discovery
walks the phlo.plugins.observatory entry-point group and honors the
allow/deny list in settings.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from importlib.resources.abc import Traversable
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field

from phlo.config.settings import get_settings
from phlo.logging import get_logger
from phlo.plugins.base.plugin import Plugin
from phlo.plugins.base.plugin_api import plugin_api_mismatch
from phlo.plugins.discovery._entry_points import entry_points_for_group

logger = get_logger(__name__)

_ENTRY_POINT_GROUP = "phlo.plugins.observatory"


class ObservatoryExtensionCompatibility(BaseModel):
    """Compatibility requirements for an Observatory extension."""

    observatory_min: str = Field(..., description="Minimum supported Observatory version")


class ObservatoryExtensionSettings(BaseModel):
    """Settings schema and defaults for an extension."""

    settings_schema: dict[str, Any] = Field(
        ..., description="Schema for extension settings and validation"
    )
    defaults: dict[str, Any] = Field(default_factory=dict)
    scope: Literal["global", "extension"] = "extension"


class ObservatoryExtensionRoute(BaseModel):
    """A page that an extension brings.

    ``path`` is its address in Observatory, and the page also gets every address below it.
    ``export`` is a React component. With ``whole_page`` it draws its own heading and fills
    the panel; without, Observatory puts the title above it. A page that is not in the menu
    says what it is called in ``title``, and in ``under`` which page of the menu it belongs to.
    """

    path: str = Field(..., pattern=r"^/[a-z0-9]")
    module: str
    export: str = "registerRoutes"
    whole_page: bool = False
    title: str | None = None
    under: str | None = None


class ObservatoryExtensionNavItem(BaseModel):
    """Navigation entry for an extension: the menu shows it when one of its routes has ``to``."""

    title: str
    to: str
    area: Literal["data", "build", "runs", "lakehouse"] = "data"


class ObservatoryExtensionTabButton(BaseModel):
    """The button at the top of a page while a tab of an extension is open."""

    title: str
    to: str


class ObservatoryExtensionTab(BaseModel):
    """How a page lists a slot that is one of its tabs. ``name`` is the tab in the address."""

    name: str = Field(..., pattern=r"^[a-z][a-z0-9-]*$")
    title: str
    button: ObservatoryExtensionTabButton | None = None


class ObservatoryExtensionSlot(BaseModel):
    """Slot registration entry for an extension. A slot for tabs also needs ``tab``."""

    slot_id: str
    module: str
    export: str = "registerSlot"
    tab: ObservatoryExtensionTab | None = None


class ObservatoryExtensionSettingsPanel(BaseModel):
    """Settings panel registration entry for an extension."""

    module: str
    export: str = "registerSettings"


class ObservatoryExtensionUI(BaseModel):
    """UI contributions for an extension.

    ``api`` lists the addresses below ``/api/v1/`` that its code asks for. Observatory passes
    on no other ones, and the API still checks what each person may do.
    """

    routes: list[ObservatoryExtensionRoute] = Field(default_factory=list)
    nav: list[ObservatoryExtensionNavItem] = Field(default_factory=list)
    slots: list[ObservatoryExtensionSlot] = Field(default_factory=list)
    settings: list[ObservatoryExtensionSettingsPanel] = Field(default_factory=list)
    api: list[Annotated[str, Field(pattern=r"^/api/v1/[a-z0-9-]+(/[a-z0-9-]+)*$")]] = Field(
        default_factory=list
    )


class ObservatoryExtensionManifest(BaseModel):
    """Manifest contract for Observatory extensions."""

    name: str
    version: str
    compat: ObservatoryExtensionCompatibility
    settings: ObservatoryExtensionSettings | None = None
    ui: ObservatoryExtensionUI = Field(default_factory=ObservatoryExtensionUI)


class ObservatoryExtensionPlugin(Plugin, ABC):
    """Base class for Observatory UI extension plugins."""

    @property
    @abstractmethod
    def manifest(self) -> ObservatoryExtensionManifest | dict[str, Any]:
        """Return the extension manifest or a raw manifest dict."""
        ...

    @property
    @abstractmethod
    def asset_root(self) -> Traversable:
        """Return the root directory that contains the extension assets."""
        ...

    def get_manifest(self) -> ObservatoryExtensionManifest:
        """Return a validated manifest instance."""
        if isinstance(self.manifest, ObservatoryExtensionManifest):
            return self.manifest
        return ObservatoryExtensionManifest.model_validate(self.manifest)


def _is_plugin_allowed(plugin_name: str) -> bool:
    settings = get_settings()
    if plugin_name in settings.plugins_blacklist:
        logger.debug("plugin_blacklisted", plugin_name=plugin_name)
        return False
    if settings.plugins_whitelist and plugin_name not in settings.plugins_whitelist:
        logger.debug("plugin_not_in_whitelist", plugin_name=plugin_name)
        return False
    return True


def discover_observatory_extensions() -> list[ObservatoryExtensionPlugin]:
    """Discover installed Observatory extension plugins."""
    settings = get_settings()
    if not settings.plugins_enabled:
        logger.info("observatory_extension_discovery_skipped_plugins_disabled")
        return []

    entry_points = entry_points_for_group(_ENTRY_POINT_GROUP)

    plugins: list[ObservatoryExtensionPlugin] = []
    for entry_point in entry_points:
        if not _is_plugin_allowed(entry_point.name):
            continue
        try:
            plugin_class = entry_point.load()
            plugin = plugin_class() if isinstance(plugin_class, type) else plugin_class
        except Exception as exc:
            logger.warning(
                "observatory_extension_load_failed",
                entry_point_name=entry_point.name,
                error=str(exc),
                exc_info=True,
            )
            continue
        if not isinstance(plugin, ObservatoryExtensionPlugin):
            logger.warning(
                "observatory_extension_invalid_type",
                entry_point_name=entry_point.name,
                plugin_type=type(plugin).__name__,
                expected_type="ObservatoryExtensionPlugin",
            )
            continue
        mismatch = plugin_api_mismatch(entry_point.name, plugin.metadata.plugin_api)
        if mismatch is not None:
            logger.error(
                "observatory_extension_plugin_api_mismatch",
                entry_point_name=entry_point.name,
                reason=mismatch.reason,
                error=mismatch.message,
            )
            continue
        plugins.append(plugin)

    return plugins


def get_observatory_extension(name: str) -> ObservatoryExtensionPlugin | None:
    """Return a single Observatory extension by name."""
    for plugin in discover_observatory_extensions():
        if plugin.metadata.name == name:
            return plugin
    return None
