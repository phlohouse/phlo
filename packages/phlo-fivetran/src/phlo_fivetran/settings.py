"""Fivetran settings resolved from the project environment.

Only behaviour lives here: where the API is and how patiently phlo polls it.
The API key and secret are not settings; each source names them as
``${NAME}`` references to project secrets (see :mod:`phlo_fivetran.secrets`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from phlo.config.base import BaseConfig
from phlo.config.cache import project_root_cached
from pydantic import Field

if TYPE_CHECKING:
    from pathlib import Path

DEFAULT_API_URL = "https://api.fivetran.com"


class FivetranSettings(BaseConfig):
    """Settings for the Fivetran REST API integration."""

    fivetran_api_url: str = Field(
        default=DEFAULT_API_URL,
        description="Base URL of the Fivetran REST API (without /v1)",
    )
    fivetran_poll_interval_seconds: int = Field(
        default=15, ge=1, description="Seconds between connection status polls during a sync"
    )
    fivetran_request_timeout_seconds: int = Field(
        default=60, ge=1, description="Seconds before one Fivetran API request times out"
    )
    fivetran_request_max_retries: int = Field(
        default=3,
        ge=0,
        description="Retries of a Fivetran API request that hit a rate limit or server error",
    )

    def api_base(self) -> str:
        """Return the API base URL with the ``/v1`` prefix."""
        return f"{self.fivetran_api_url.rstrip('/')}/v1"


@project_root_cached
def get_settings(project_root: Path) -> FivetranSettings:
    """Return cached Fivetran settings for the selected project root."""
    return FivetranSettings()
