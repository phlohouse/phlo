"""Amazon S3, or any S3-compatible service, as a phlo project's object store.

Selected by phlo.yaml (``object_store: {provider: s3, location: s3://...}``),
it replaces the bundled MinIO for every service and for phlo's own code; see
:mod:`phlo_s3.settings` for the settings and :mod:`phlo_s3.plugin` for the
plugins it registers.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from phlo_s3.settings import S3Bucket, bucket_from_config

_EXPORTS: dict[str, tuple[str, str]] = {
    "S3Bucket": ("phlo_s3.settings", "S3Bucket"),
    "bucket_from_config": ("phlo_s3.settings", "bucket_from_config"),
}

__all__ = [
    "S3Bucket",
    "bucket_from_config",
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
