"""Nessie configuration settings module.

This module provides Pydantic-based configuration management for the Nessie
catalog service, including host resolution, port configuration, and URI builders
for various Nessie API endpoints.

Example:
    >>> from phlo_nessie.settings import get_settings
    >>> settings = get_settings()
    >>> print(settings.nessie_uri())
    'http://nessie:19120/api'

Part of the phlo-nessie package's configuration layer, built on the shared phlo.config base,
cache, and network host-resolution helpers.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import quote

from phlo.config.base import BaseConfig
from phlo.config.cache import project_root_cached
from phlo.config.network import resolve_host
from phlo.config.tls import ca_file, http_scheme
from pydantic import Field


class NessieSettings(BaseConfig):
    """Nessie catalog configuration."""

    nessie_version: str = Field(default="0.108.3", description="Nessie version")
    nessie_port: int = Field(default=19120, description="Nessie REST API port")
    nessie_host: str = Field(default="nessie", description="Nessie service hostname")
    nessie_api_version: str = Field(default="v1", description="Nessie API version")
    nessie_default_ref: str = Field(
        default="main",
        description="Default Nessie branch/tag",
    )
    nessie_query_engine: str | None = Field(
        default=None,
        description="The query engine to use when Nessie must look inside tables, if you installed more than one.",
    )

    def model_post_init(self, __context: Any) -> None:
        """Post-initialization hook to resolve host and port."""
        host, port = resolve_host(self.nessie_host, self.nessie_port, port_env_var="NESSIE_PORT")
        # object.__setattr__ skips pydantic's validated assignment, which is
        # fine here: the resolved values keep the declared types.
        object.__setattr__(self, "nessie_host", host)
        object.__setattr__(self, "nessie_port", port)
        object.__setattr__(self, "_scheme", http_scheme())
        object.__setattr__(self, "_ca_file", ca_file())

    def nessie_scheme(self) -> str:
        """Return ``https`` when the project runs with internal TLS, else ``http``."""
        return getattr(self, "_scheme", "http")

    def nessie_verify(self) -> str | bool:
        """Return the ``verify=`` value for requests: the stack CA when TLS is on."""
        return (
            (getattr(self, "_ca_file", None) or True) if self.nessie_scheme() == "https" else True
        )

    def nessie_uri(self) -> str:
        """Return the base Nessie API URI."""
        return f"{self.nessie_scheme()}://{self.nessie_host}:{self.nessie_port}/api"

    def nessie_api_uri(self) -> str:
        """Return the versioned Nessie API URI."""
        return f"{self.nessie_scheme()}://{self.nessie_host}:{self.nessie_port}/api/{self.nessie_api_version}"

    def nessie_iceberg_rest_uri(self) -> str:
        """Return the Nessie Iceberg REST catalog URI."""
        return f"{self.nessie_scheme()}://{self.nessie_host}:{self.nessie_port}/iceberg"


def ref_segment(ref: str) -> str:
    """Return a branch or tag name as one URL path segment (``feature/x`` keeps its slash)."""
    return quote(ref, safe="")


@project_root_cached
def get_settings(project_root: Path) -> NessieSettings:
    """Return cached Nessie settings for the selected project root."""
    return NessieSettings()
