"""OpenBao secret backend for Phlo.

Keeps a project's generated credentials in an OpenBao (or HashiCorp Vault) KV
version 2 secrets engine, selected in phlo.yaml::

    secrets:
      provider: openbao
      address: https://bao.example.com:8200

See :mod:`phlo_openbao.backend` for every setting.
"""

from phlo_openbao.backend import OpenBaoSecretBackend, secret_backend_spec

__all__ = ["OpenBaoSecretBackend", "secret_backend_spec"]
