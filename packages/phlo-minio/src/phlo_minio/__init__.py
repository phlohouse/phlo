"""phlo MinIO package for S3-compatible object storage.

This package provides a complete MinIO integration for phlo, offering
S3-compatible object storage capabilities for data lake operations.

Examples:
    Basic usage with settings:
        >>> from phlo_minio import get_settings
        >>> settings = get_settings()
        >>> print(settings.minio_endpoint())
        'minio:10001'

    Using the service plugin:
        >>> from phlo_minio import MinioServicePlugin
        >>> plugin = MinioServicePlugin()
        >>> print(plugin.metadata.name)
        'minio'

MinIO runs on ports 10001 (API) and 10002 (Console) by default. The root
user defaults to ``minio``; ``phlo services init`` generates the password
(``MINIO_ROOT_PASSWORD`` in the project's secrets).
"""

from __future__ import annotations

from importlib import import_module
from importlib.metadata import version
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_minio.plugin import MinioServicePlugin
    from phlo_minio.settings import MinioSettings, get_settings

_EXPORTS: dict[str, tuple[str, str]] = {
    "MinioServicePlugin": ("phlo_minio.plugin", "MinioServicePlugin"),
    "MinioSettings": ("phlo_minio.settings", "MinioSettings"),
    "get_settings": ("phlo_minio.settings", "get_settings"),
}

__version__ = version("phlo-minio")

__all__ = [
    "MinioServicePlugin",
    "MinioSettings",
    "get_settings",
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
