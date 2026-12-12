"""Amazon S3, or any S3-compatible service, as a Phlo project's object store.

Selected by phlo.yaml (``object_store: {provider: s3, location: s3://...}``),
it replaces the bundled MinIO for every service and for phlo's own code; see
:mod:`phlo_s3.settings` for the settings and :mod:`phlo_s3.plugin` for the
plugins it registers.
"""

from phlo_s3.settings import S3Bucket, bucket_from_config

__all__ = ["S3Bucket", "bucket_from_config"]
