"""SeaweedFS settings.

Connection settings for the SeaweedFS S3 gateway, loaded from the project's
environment through the shared phlo.config base, cache and network helpers.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from phlo.config.base import BaseConfig
from phlo.config.cache import project_root_cached
from phlo.config.network import resolve_host
from pydantic import Field

if TYPE_CHECKING:
    from pathlib import Path


class SeaweedfsSettings(BaseConfig):
    """Where the SeaweedFS S3 gateway listens and the identity that signs requests."""

    seaweedfs_host: str = Field(default="seaweedfs", description="SeaweedFS service hostname")
    seaweedfs_access_key: str = Field(default="phloadmin", description="SeaweedFS S3 access key")
    seaweedfs_secret_key: str = Field(default="", description="SeaweedFS S3 secret key")
    seaweedfs_s3_port: int = Field(default=8333, description="SeaweedFS S3 API port")
    s3_region: str = Field(default="us-east-1", description="S3 region")

    def model_post_init(self, __context: Any) -> None:
        """Resolve the host and port for where phlo runs (in the stack or on the host)."""
        host, port = resolve_host(
            self.seaweedfs_host,
            self.seaweedfs_s3_port,
            port_env_var="SEAWEEDFS_S3_PORT",
            service=("seaweedfs", 8333),
        )
        object.__setattr__(self, "seaweedfs_host", host)
        object.__setattr__(self, "seaweedfs_s3_port", port)

    def seaweedfs_endpoint(self) -> str:
        """Return the resolved "host:port" of the S3 gateway."""
        return f"{self.seaweedfs_host}:{self.seaweedfs_s3_port}"


@project_root_cached
def get_settings(project_root: Path) -> SeaweedfsSettings:
    """Return cached SeaweedFS settings for the selected project root."""
    return SeaweedfsSettings()
