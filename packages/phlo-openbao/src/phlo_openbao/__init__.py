"""OpenBao secret backend for phlo.

Keeps a project's generated credentials in an OpenBao (or HashiCorp Vault) KV
version 2 secrets engine, selected in phlo.yaml::

    secrets:
      provider: openbao
      address: https://bao.example.com:8200

See :mod:`phlo_openbao.backend` for every setting.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_openbao.backend import OpenBaoSecretBackend, secret_backend_spec

_EXPORTS: dict[str, tuple[str, str]] = {
    "OpenBaoSecretBackend": ("phlo_openbao.backend", "OpenBaoSecretBackend"),
    "secret_backend_spec": ("phlo_openbao.backend", "secret_backend_spec"),
}

__all__ = [
    "OpenBaoSecretBackend",
    "secret_backend_spec",
]


def __getattr__(name: str) -> Any:
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = target
    value = getattr(import_module(module_name), attr_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted([*globals(), *_EXPORTS])
