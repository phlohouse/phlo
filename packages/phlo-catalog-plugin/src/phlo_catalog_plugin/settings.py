"""Typed settings for phlo-catalog-plugin."""

from __future__ import annotations

from phlo.config.base import BaseConfig
from pydantic import Field


class CatalogSettings(BaseConfig):
    """Ingest-auth settings for the phlo-catalog service."""

    phlo_catalog_ingest_token: str | None = Field(
        default=None,
        description="Optional bearer token with catalog.ingest permission for hardened mode",
    )


def get_catalog_settings() -> CatalogSettings:
    """Return current phlo-catalog-plugin settings."""
    return CatalogSettings()
