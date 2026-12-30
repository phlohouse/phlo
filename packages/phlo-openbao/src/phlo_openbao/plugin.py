"""Register OpenBao in phlo's ``secret_backend`` capability family.

Loaded through the ``phlo.plugins.resources`` entry point, so `phlo plugin` and
capability listings show it. phlo's secrets store also finds it directly
through the ``phlo.secret_backends`` entry point. Select it in phlo.yaml::

    secrets:
      provider: openbao
      address: https://bao.example.com:8200
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from phlo.plugins.base import PluginMetadata, ResourceProviderPlugin

from phlo_openbao.backend import secret_backend_spec

if TYPE_CHECKING:
    from phlo.capabilities.specs import SecretBackendSpec


class OpenBaoResourceProvider(ResourceProviderPlugin):
    """Expose the OpenBao secret backend."""

    @property
    def metadata(self) -> PluginMetadata:
        return PluginMetadata(
            name="openbao",
            version="0.1.0",
            plugin_api=">=1.0,<2",
            description="Keep a project's secrets in OpenBao or HashiCorp Vault (KV v2)",
        )

    def get_resources(self) -> list:
        return []

    def get_secret_backends(self) -> list[SecretBackendSpec]:
        return [secret_backend_spec()]
