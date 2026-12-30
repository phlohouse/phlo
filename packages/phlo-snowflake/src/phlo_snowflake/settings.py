"""Snowflake connection settings resolved from the project environment.

Credentials are read like every other setting, so they can live in the
project's (optionally encrypted) secrets: ``SNOWFLAKE_TOKEN`` for a
programmatic access token, or ``SNOWFLAKE_PRIVATE_KEY_FILE`` /
``SNOWFLAKE_PRIVATE_KEY`` for key-pair authentication. Exactly one kind must
be set; phlo never falls back to a default credential.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from phlo.config.base import BaseConfig
from phlo.config.cache import project_root_cached
from pydantic import Field

if TYPE_CHECKING:
    from pathlib import Path


class SnowflakeSettings(BaseConfig):
    """Where the Snowflake account is and how phlo signs in to it."""

    snowflake_account: str = Field(
        default="", description="Snowflake account identifier, e.g. myorg-myaccount"
    )
    snowflake_user: str = Field(default="", description="Snowflake user phlo signs in as")
    snowflake_warehouse: str = Field(default="", description="Warehouse that runs queries")
    snowflake_database: str = Field(default="", description="Default database (catalogue)")
    snowflake_schema: str = Field(default="", description="Default schema")
    snowflake_role: str = Field(default="", description="Role to use; empty uses the default")
    snowflake_endpoint: str = Field(
        default="",
        description=(
            "SQL API base URL; empty means https://ACCOUNT.snowflakecomputing.com "
            "(set it for a private link or an emulator)"
        ),
    )
    snowflake_token: str = Field(default="", description="Programmatic access token")
    snowflake_private_key_file: str = Field(
        default="", description="Path to an unencrypted PKCS#8 RSA private key (PEM)"
    )
    snowflake_private_key: str = Field(
        default="", description="Unencrypted PKCS#8 RSA private key (PEM) itself"
    )
    snowflake_request_timeout_seconds: int = Field(
        default=3600, ge=1, description="Seconds before one statement is abandoned"
    )

    def endpoint(self) -> str:
        """Return the SQL API base URL."""
        if self.snowflake_endpoint:
            return self.snowflake_endpoint.rstrip("/")
        return f"https://{self.snowflake_account.lower()}.snowflakecomputing.com"


@project_root_cached
def get_settings(project_root: Path) -> SnowflakeSettings:
    """Return cached Snowflake settings for the selected project root."""
    del project_root
    return SnowflakeSettings()
