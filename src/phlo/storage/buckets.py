"""The buckets ``phlo storage use`` can set up, and what each calls its address."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

_R2_HOST = re.compile(r"(?P<account>[0-9a-f]{32})(\.[a-z]+)?\.r2\.cloudflarestorage\.com")
_BUCKET = re.compile(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]")
_REGION = re.compile(r"[a-z0-9-]+")
_FOLDER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*(/[A-Za-z0-9][A-Za-z0-9._-]*)*")


@dataclass(frozen=True, slots=True)
class BucketPlace:
    """A bucket, the folder in it, and the service it is at."""

    bucket: str
    folder: str
    region: str
    endpoint: str

    @property
    def url(self) -> str:
        """The folder, with the slash at the end that table stores expect."""
        return f"s3://{self.bucket}/{self.folder}/" if self.folder else f"s3://{self.bucket}/"


def _checked(bucket: str, folder: str, region: str, endpoint: str) -> BucketPlace:
    folder = folder.strip("/")
    if not _BUCKET.fullmatch(bucket):
        raise ValueError(f"{bucket!r} is not the name of a bucket")
    if folder and not _FOLDER.fullmatch(folder):
        raise ValueError(f"{folder!r} is not a folder: use letters, digits, '.', '_' and '-'")
    return BucketPlace(bucket, folder, region, endpoint)


def r2_place(address: str, folder: str) -> BucketPlace:
    """The bucket at the address that Cloudflare shows as its S3 API.

    That is ``https://ACCOUNT_ID.r2.cloudflarestorage.com/BUCKET``, with ``.eu`` or another
    jurisdiction after the account for a bucket that has one. Raises ValueError.
    """
    text = address.strip()
    parsed = urlsplit(text if "://" in text else f"https://{text}")
    bucket, _, rest = parsed.path.strip("/").partition("/")
    if parsed.scheme != "https" or not _R2_HOST.fullmatch(parsed.netloc) or not bucket or rest:
        raise ValueError(
            f"{address!r} is not the address of an R2 bucket. It looks like "
            "https://ACCOUNT_ID.r2.cloudflarestorage.com/BUCKET, and Cloudflare shows it as "
            "'S3 API' in the bucket's settings"
        )
    return _checked(bucket, folder, "auto", f"https://{parsed.netloc}")


def s3_place(address: str, folder: str, *, region: str, endpoint: str | None) -> BucketPlace:
    """The bucket called ``s3://BUCKET``, on Amazon S3 or at ``endpoint``. Raises ValueError."""
    text = address.strip()
    parsed = urlsplit(text if "://" in text else f"s3://{text}")
    if parsed.scheme != "s3" or not parsed.netloc or parsed.path.strip("/"):
        raise ValueError(f"{address!r} is not a bucket. It looks like s3://BUCKET")
    if not _REGION.fullmatch(region):
        raise ValueError(f"{region!r} is not a region, such as eu-west-2")
    if endpoint is None:
        return _checked(parsed.netloc, folder, region, f"https://s3.{region}.amazonaws.com")
    service = urlsplit(endpoint.strip().rstrip("/"))
    if service.scheme not in {"http", "https"} or not service.netloc or service.path:
        raise ValueError(f"{endpoint!r} is not the address of a service, such as https://HOST:PORT")
    return _checked(parsed.netloc, folder, region, f"{service.scheme}://{service.netloc}")
