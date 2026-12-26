"""The stored settings of the packages that add pages to Observatory."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException
from phlo.plugins.observatory import get_observatory_extension
from phlo.plugins.observatory_settings import SettingsScope, get_settings_service
from pydantic import BaseModel


class ExtensionSettingsResponse(BaseModel):
    """The settings of one extension, and when they were last changed."""

    settings: dict[str, Any] | None
    updated_at: str | None


def _get_extension(name: str) -> Any | None:
    """Return the registered Observatory extension plugin with that name, or None."""
    return get_observatory_extension(name)


def _scope_and_defaults(name: str) -> tuple[SettingsScope, dict[str, Any] | None]:
    """Where an extension's settings are stored, and what they are until then.

    Raises HTTPException when the extension is not found.

    """
    extension = _get_extension(name)
    if not extension:
        raise HTTPException(status_code=404, detail=f"Observatory extension not found: {name}")
    manifest = extension.get_manifest()
    if not manifest.settings:
        return SettingsScope.EXTENSION, None
    return SettingsScope(manifest.settings.scope), manifest.settings.defaults


def _extension_namespace(name: str) -> str:
    """Build the namespaced settings storage key for an extension."""
    return f"observatory.extension.{name}"


def fetch_extension_settings(name: str) -> ExtensionSettingsResponse:
    """Fetch stored settings for one extension, falling back to manifest defaults."""
    scope, defaults = _scope_and_defaults(name)
    service = get_settings_service()
    record = service.get(scope, _extension_namespace(name))
    if not record:
        return ExtensionSettingsResponse(settings=defaults, updated_at=None)
    return ExtensionSettingsResponse(settings=record.settings, updated_at=record.updated_at)
