"""Typed settings for phlo-catalog-plugin."""

from __future__ import annotations

from pydantic import Field

from phlo.config.base import BaseConfig


class CatalogSettings(BaseConfig):
    """Connection and ingest-auth settings for the phlo-catalog service."""

    phlo_catalog_url: str | None = Field(
        default=None,
        description="Base URL of the phlo-catalog service (e.g. http://catalog:8085)",
    )
    phlo_catalog_ingest_token: str | None = Field(
        default=None,
        description="Optional bearer token with catalog.ingest permission for hardened mode",
    )
    phlo_project_name: str | None = Field(
        default=None,
        description="Explicit Phlo project name used when minting phlo:<project>:... URNs",
    )
    phlo_project: str | None = Field(
        default=None,
        description="Fallback Phlo project identifier used when phlo_project_name is unset",
    )


def get_catalog_settings() -> CatalogSettings:
    """Return current phlo-catalog-plugin settings."""
    return CatalogSettings()
