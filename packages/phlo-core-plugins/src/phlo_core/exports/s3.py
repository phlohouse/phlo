"""``s3://`` destination: any S3-compatible bucket (AWS S3, MinIO, RustFS, R2, GCS interop).

URL: ``s3://bucket/optional/prefix``. Settings (values may be ``${NAME}``
project secrets):

* ``endpoint``: ``https://host[:port]`` (``http://`` for a plain-HTTP
  server); default ``https://s3.amazonaws.com``.
* ``region``: the bucket's region, when the server needs one.
* ``access_key`` and ``secret_key`` (and optional ``session_token``), or
  ``credentials: environment`` to use the standard AWS environment variables,
  config files or instance role instead. One of the two is required.
* ``encryption``: ``sse-s3``, or ``sse-kms`` with ``kms_key_id``, requested on
  every object.

Each object is written whole (S3 writes are atomic per object); the manifest
and ``current.json`` are written last.
"""

from __future__ import annotations

import io
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from phlo.capabilities.export_destinations import (
    DeliveryReceipt,
    ExportDelivery,
    ExportDeliveryError,
    ExportTarget,
    deliver_file_set,
)

from phlo_core.exports._options import reject_unknown, text_option

if TYPE_CHECKING:
    from pathlib import Path

_SETTINGS = (
    "endpoint",
    "region",
    "access_key",
    "secret_key",
    "session_token",
    "credentials",
    "encryption",
    "kms_key_id",
)
_DEFAULT_ENDPOINT = "https://s3.amazonaws.com"


def _bucket_and_prefix(url: str) -> tuple[str, str]:
    parts = urlsplit(url)
    bucket = parts.netloc
    if not bucket or "@" in bucket or ":" in bucket:
        raise ValueError(
            "the URL must be s3://bucket/prefix; put credentials in access_key/secret_key"
        )
    if not 3 <= len(bucket) <= 63 or bucket != bucket.lower():
        raise ValueError("the bucket name must be 3-63 lower-case characters")
    return bucket, parts.path.strip("/")


def _endpoint(raw: str | None) -> tuple[str, bool]:
    text = raw or _DEFAULT_ENDPOINT
    parts = urlsplit(text if "://" in text else f"https://{text}")
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("endpoint must be https://host[:port] or http://host[:port]")
    if parts.path not in ("", "/"):
        raise ValueError("endpoint must not include a path")
    return parts.netloc, parts.scheme == "https"


def _check(target: ExportTarget) -> None:
    options = target.options
    reject_unknown(options, _SETTINGS)
    _bucket_and_prefix(target.url)
    _, secure = _endpoint(text_option(options, "endpoint"))
    credentials = text_option(options, "credentials")
    keys = text_option(options, "access_key"), text_option(options, "secret_key")
    if credentials is not None:
        if credentials != "environment":
            raise ValueError("credentials must be 'environment' (or set access_key/secret_key)")
        if any(keys):
            raise ValueError("use either access_key/secret_key or credentials: environment")
    elif not all(keys):
        raise ValueError(
            "set access_key and secret_key (as ${NAME} project secrets), or "
            "credentials: environment to use the standard AWS credential sources"
        )
    encryption = text_option(options, "encryption")
    if encryption not in (None, "sse-s3", "sse-kms"):
        raise ValueError("encryption must be sse-s3 or sse-kms")
    if (encryption == "sse-kms") != (text_option(options, "kms_key_id") is not None):
        raise ValueError("kms_key_id goes with encryption: sse-kms, and only with it")
    if encryption == "sse-kms" and not secure:
        raise ValueError("sse-kms needs an https:// endpoint")


def _client(target: ExportTarget) -> Any:
    from minio import Minio
    from minio.credentials import (
        AWSConfigProvider,
        ChainedProvider,
        EnvAWSProvider,
        IamAwsProvider,
    )

    options = target.options
    host, secure = _endpoint(text_option(options, "endpoint"))
    common: dict[str, Any] = {"secure": secure, "region": text_option(options, "region")}
    if text_option(options, "credentials") == "environment":
        provider = ChainedProvider([EnvAWSProvider(), AWSConfigProvider(), IamAwsProvider()])
        return Minio(host, credentials=provider, **common)
    return Minio(
        host,
        access_key=text_option(options, "access_key"),
        secret_key=text_option(options, "secret_key"),
        session_token=text_option(options, "session_token"),
        **common,
    )


def _sse(target: ExportTarget) -> Any:
    from minio.sse import SseKMS, SseS3

    encryption = text_option(target.options, "encryption")
    if encryption == "sse-kms":
        return SseKMS(str(text_option(target.options, "kms_key_id")), {})
    return SseS3() if encryption == "sse-s3" else None


def _reason(exc: Exception) -> str:
    code = getattr(exc, "code", None)
    if code:
        return str(code)
    reason = getattr(exc, "reason", None)
    return str(reason or type(exc).__name__)


class _BucketWriter:
    def __init__(self, client: Any, bucket: str, prefix: str, sse: Any) -> None:
        self.client = client
        self.bucket = bucket
        self.prefix = prefix
        self.sse = sse

    def _key(self, path: str) -> str:
        return f"{self.prefix}/{path}" if self.prefix else path

    def put_file(self, path: str, source: Path) -> None:
        self.client.fput_object(self.bucket, self._key(path), str(source), sse=self.sse)

    def put_bytes(self, path: str, data: bytes) -> None:
        self.client.put_object(
            self.bucket,
            self._key(path),
            io.BytesIO(data),
            len(data),
            content_type="application/json",
            sse=self.sse,
        )

    def get_bytes(self, path: str) -> bytes | None:
        from minio.error import S3Error

        try:
            response = self.client.get_object(self.bucket, self._key(path))
        except S3Error as exc:
            if exc.code in ("NoSuchKey", "NoSuchObject"):
                return None
            raise
        try:
            return response.read()
        finally:
            response.close()
            response.release_conn()


class BucketDestination:
    """Delivers to an S3-compatible bucket named by an ``s3://`` URL."""

    def match(self, url: str) -> int:
        return 10 if url.lower().startswith("s3://") else 0

    def check(self, target: ExportTarget) -> None:
        _check(target)

    def probe(self, target: ExportTarget) -> str:
        from minio.error import MinioException
        from urllib3.exceptions import HTTPError

        bucket, _ = _bucket_and_prefix(target.url)
        try:
            exists = _client(target).bucket_exists(bucket)
        except (MinioException, HTTPError, ValueError) as exc:
            if getattr(exc, "code", None) == "AccessDenied":
                return "credentials accepted; listing the bucket is not permitted"
            raise ExportDeliveryError(f"cannot reach the bucket ({_reason(exc)})") from None
        if not exists:
            raise ExportDeliveryError("the bucket does not exist")
        return "bucket exists and the credentials are accepted"

    def deliver(self, target: ExportTarget, delivery: ExportDelivery) -> DeliveryReceipt:
        from minio.error import MinioException
        from urllib3.exceptions import HTTPError

        bucket, prefix = _bucket_and_prefix(target.url)
        writer = _BucketWriter(_client(target), bucket, prefix, _sse(target))
        try:
            written, already = deliver_file_set(writer, delivery, target.layout)
        except (MinioException, HTTPError, ValueError, OSError) as exc:
            raise ExportDeliveryError(f"upload failed ({_reason(exc)})") from None
        base = "/".join(part for part in (bucket, prefix, delivery.export) if part)
        return DeliveryReceipt(location=f"s3://{base}", items=written, already_delivered=already)
