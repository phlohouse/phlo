"""Airbyte settings resolved from the project environment.

Only behaviour lives here: where Airbyte's API is and how patiently phlo
polls it. The client id and secret are not settings; each connection names
them as ``${NAME}`` references to project secrets (see
:mod:`phlo_airbyte.secrets`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from phlo.config.base import BaseConfig
from phlo.config.cache import project_root_cached
from phlo.config.network import resolve_url
from pydantic import Field

if TYPE_CHECKING:
    from pathlib import Path

DEFAULT_API_URL = "https://api.airbyte.com/v1"
CONTAINER_HOST_ALIAS = "host.docker.internal"


class AirbyteSettings(BaseConfig):
    """Settings for Airbyte's public API."""

    airbyte_api_url: str = Field(
        default=DEFAULT_API_URL,
        description=(
            "Address of Airbyte's API. For Airbyte Cloud, leave it. For your own Airbyte, its address followed by /api/public/v1."
        ),
    )
    airbyte_workspace_id: str | None = Field(
        default=None, description="Airbyte workspace id that `phlo airbyte connections` lists"
    )
    airbyte_poll_interval_seconds: int = Field(
        default=10, ge=1, description="Seconds between sync job status polls"
    )
    airbyte_request_timeout_seconds: int = Field(
        default=60, ge=1, description="Seconds before one Airbyte API request times out"
    )

    def api_base(self) -> str:
        """Return the API base URL without a trailing slash.

        The URL is the one services in the stack use. When it names
        ``host.docker.internal`` (an Airbyte on this machine) and that name
        does not resolve, as on the host itself, the same port is reached on
        localhost. Any other address is used as given, so a wrong host fails
        rather than quietly reaching something else.
        """
        url = self.airbyte_api_url
        if urlsplit(url).hostname == CONTAINER_HOST_ALIAS:
            url = resolve_url(url)
        return url.rstrip("/")


@project_root_cached
def get_settings(project_root: Path) -> AirbyteSettings:
    """Return cached Airbyte settings for the selected project root."""
    return AirbyteSettings()
