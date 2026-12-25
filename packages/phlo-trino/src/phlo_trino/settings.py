"""Trino settings and configuration management.

This module provides configuration management for Trino connections,
including host resolution, port configuration, and DSN generation.

Functions:
    build_trino_dsn: Build a Trino DSN string from components.
    get_settings: Return cached Trino settings instance.

Classes:
    TrinoSettings: Configuration model for Trino query engine.

Example:
    >>> from phlo_trino.settings import TrinoSettings, get_settings
    >>> settings = get_settings()
    >>> dsn = settings.trino_connection_string()
    >>> print(dsn)
    trino://trino:10005/iceberg

Part of the phlo-trino package's configuration layer, built on the shared phlo.config base,
cache, and network host-resolution helpers.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from phlo.config.base import BaseConfig
from phlo.config.cache import project_root_cached
from phlo.config.network import resolve_host
from phlo.config.tls import ca_file, http_scheme
from pydantic import Field, SecretStr


def build_trino_dsn(host: str, port: int, catalog: str) -> str:
    """Build a Trino DSN string in the form ``trino://<host>:<port>/<catalog>``."""
    return f"trino://{host}:{port}/{catalog}"


class TrinoSettings(BaseConfig):
    """Trino query engine configuration."""

    trino_version: str = Field(default="477", description="Trino version")
    trino_port: int = Field(default=10005, description="Trino HTTP port")
    trino_host: str = Field(default="trino", description="Trino service hostname")
    trino_catalog: str = Field(default="iceberg", description="Trino catalog name for Iceberg")
    trino_default_ref: str = Field(
        default="main",
        description="The branch that Trino reads.",
    )
    # Query sign-in (query_auth in phlo.yaml). A service of the stack gets its own
    # identity as TRINO_USER and TRINO_PASSWORD; the phlo CLI on the host signs in
    # as admin with the generated TRINO_ADMIN_PASSWORD.
    phlo_query_auth: bool = Field(
        default=False, description="Trino accepts only signed-in identities"
    )
    trino_user: str | None = Field(
        default=None,
        description="The user that Phlo signs in to Trino as. In the stack, Dagster and phlo-api have their own: DAGSTER_TRINO_USER and PHLO_API_TRINO_USER.",
    )
    trino_password: SecretStr | None = Field(default=None, description="Password of TRINO_USER.")
    trino_admin_password: SecretStr | None = Field(
        default=None, description="Password of the admin identity, for the phlo CLI"
    )

    def model_post_init(self, __context: Any) -> None:
        """Post-initialization hook to resolve host and port and the TLS choice."""
        host, port = resolve_host(self.trino_host, self.trino_port, port_env_var="TRINO_PORT")
        object.__setattr__(self, "trino_host", host)
        object.__setattr__(self, "trino_port", port)
        object.__setattr__(self, "_scheme", http_scheme())
        object.__setattr__(self, "_ca_file", ca_file())

    def trino_scheme(self) -> str:
        """Return ``https`` when the project runs with internal TLS, else ``http``."""
        return getattr(self, "_scheme", "http")

    def trino_endpoint(self) -> str:
        """Return the Trino base URL, e.g. ``https://trino:8080``."""
        return f"{self.trino_scheme()}://{self.trino_host}:{self.trino_port}"

    def trino_credentials(self) -> tuple[str, str] | None:
        """The identity and password to sign in with, or None when Trino needs none.

        Raises when query sign-in is on but this process has no password, so a
        misconfigured client fails with the fix rather than Trino's bare 401.
        """
        if self.trino_password is not None and self.trino_password.get_secret_value():
            return self.trino_user or "admin", self.trino_password.get_secret_value()
        if not self.phlo_query_auth:
            return None
        if self.trino_admin_password is not None and self.trino_admin_password.get_secret_value():
            return "admin", self.trino_admin_password.get_secret_value()
        raise RuntimeError(
            "Trino accepts only signed-in identities (query_auth in phlo.yaml), but this "
            "process has no Trino password: set TRINO_USER and TRINO_PASSWORD, or run "
            "phlo services init to generate TRINO_ADMIN_PASSWORD"
        )

    def trino_signed_in_user(self, default: str) -> str:
        """The user to name in requests: the signed-in identity, else ``default``."""
        credentials = self.trino_credentials()
        return credentials[0] if credentials else default

    def trino_connect_args(self) -> dict[str, Any]:
        """Extra ``trino.dbapi.connect`` arguments: HTTPS verified against the stack CA,
        and the identity's password when query sign-in is on."""
        credentials = self.trino_credentials()
        if self.trino_scheme() != "https":
            if credentials is not None:
                # Trino accepts passwords only over HTTPS; never send one in clear text.
                raise RuntimeError(
                    "Trino sign-in needs HTTPS: turn on tls in phlo.yaml (phlo services "
                    "init --query-auth records both)"
                )
            return {}
        import requests

        # ``requests`` lets REQUESTS_CA_BUNDLE override a session's own ``verify``, so a
        # host with that variable set (a corporate proxy bundle) would reject the stack's CA.
        # A session of our own ignores the environment: Trino is in the stack, not behind a proxy.
        session = requests.Session()
        session.trust_env = False
        session.verify = getattr(self, "_ca_file", None) or True
        args: dict[str, Any] = {"http_scheme": "https", "http_session": session}
        if credentials is not None:
            from trino.auth import BasicAuthentication

            args["auth"] = BasicAuthentication(*credentials)
        return args

    def trino_connection_string(self) -> str:
        """Return the Trino DSN for current settings."""
        return build_trino_dsn(self.trino_host, self.trino_port, self.trino_catalog)


@project_root_cached
def get_settings(project_root: Path) -> TrinoSettings:
    """Return cached Trino settings."""
    return TrinoSettings()
