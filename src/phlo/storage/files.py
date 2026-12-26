"""Copying a tree of files between a folder and an S3 bucket, or between two buckets.

For files that are written once and never changed, as table formats write theirs: one with
the same name and size at both ends is the same file. So a copy that stopped half-way goes
on where it was, and a second copy takes only what came since the first.
"""

from __future__ import annotations

import io
import shutil
import uuid
from collections.abc import Callable, Generator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from time import monotonic, sleep
from typing import Any, BinaryIO, Protocol
from urllib.parse import urlsplit

from phlo.capabilities.interfaces import CopiedFiles, FilesMoveError
from phlo.logging_context import get_logger

logger = get_logger(__name__)

_AT_ONCE = 8
_ATTEMPTS = 3
_SAY_EVERY = 5  # seconds
# S3 takes at most 10,000 parts, so this reaches 640 GB in one file.
_PART_BYTES = 64 * 1024 * 1024
_PROBE = "phlo-was-here"
_REFUSED_KEY = frozenset(
    {"InvalidAccessKeyId", "SignatureDoesNotMatch", "Unauthorized", "InvalidArgument"}
)

Progress = Callable[[str], None]


class FileTree(Protocol):
    """Files in one place, each under its path from the top."""

    def files(self) -> dict[str, int]:
        """Every file and its size."""
        ...

    def open(self, name: str) -> Any:
        """A context manager with the file to read from. FileNotFoundError when it is gone."""
        ...

    def write(self, name: str, content: BinaryIO, size: int) -> None:
        """Write a file whole, or not at all."""
        ...


class Folder:
    """A folder on this computer."""

    def __init__(self, path: Path) -> None:
        """Take the folder at ``path``, which need not exist yet."""
        self.path = path

    def files(self) -> dict[str, int]:
        """Every file and its size."""
        found = {}
        for path in self.path.rglob("*"):
            try:
                if path.is_file():
                    found[path.relative_to(self.path).as_posix()] = path.stat().st_size
            except FileNotFoundError:
                continue
        return found

    def open(self, name: str) -> BinaryIO:
        """The file to read from."""
        return (self.path / name).open("rb")

    def write(self, name: str, content: BinaryIO, size: int) -> None:
        """Write a file under another name first, so that it is there whole or not at all."""
        del size
        target = self.path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(f".{target.name}.{uuid.uuid4().hex}")
        try:
            with partial.open("wb") as handle:
                shutil.copyfileobj(content, handle, 1024 * 1024)
            partial.replace(target)
        finally:
            partial.unlink(missing_ok=True)


class Bucket:
    """A folder in a bucket of an S3-compatible service."""

    def __init__(
        self,
        url: str,
        *,
        endpoint: str,
        region: str | None,
        keys: tuple[str, str] | None,
    ) -> None:
        """Take the folder at ``url``; without ``keys``, this computer's own AWS sign-in."""
        from minio import Minio
        from minio.credentials import (
            AWSConfigProvider,
            ChainedProvider,
            EnvAWSProvider,
            IamAwsProvider,
        )

        address, service = urlsplit(url), urlsplit(endpoint)
        self.bucket, self.prefix = address.netloc, address.path.strip("/")
        self.service = service.netloc
        chain = ChainedProvider([EnvAWSProvider(), AWSConfigProvider(), IamAwsProvider()])
        self._client = Minio(
            service.netloc,
            access_key=keys[0] if keys else None,
            secret_key=keys[1] if keys else None,
            credentials=None if keys else chain,
            secure=service.scheme == "https",
            region=region or None,
            http_client=_http_client(),
        )

    def _key(self, name: str) -> str:
        return f"{self.prefix}/{name}" if self.prefix else name

    def files(self) -> dict[str, int]:
        """Every file and its size."""
        with self._explained("list the files in"):
            top = self._key("")
            found = self._client.list_objects(self.bucket, prefix=top, recursive=True)
            return {item.object_name[len(top) :]: item.size for item in found if not item.is_dir}

    @contextmanager
    def open(self, name: str) -> Generator[Any]:
        """The file to read from."""
        from minio.error import S3Error

        with self._explained("read from"):
            try:
                response = self._client.get_object(self.bucket, self._key(name))
            except S3Error as exc:
                if exc.code == "NoSuchKey":
                    raise FileNotFoundError(name) from exc
                raise
        try:
            yield response
        finally:
            response.close()
            response.release_conn()

    def write(self, name: str, content: BinaryIO, size: int) -> None:
        """Write a file; it appears when all of it has arrived."""
        with self._explained("write to"):
            self._client.put_object(
                self.bucket, self._key(name), content, size, part_size=_PART_BYTES
            )

    def remove(self, name: str) -> None:
        """Delete a file; one that is not there is no error."""
        with self._explained("delete from"):
            self._client.remove_object(self.bucket, self._key(name))

    def try_out(self) -> None:
        """Write a small file, list it, read it and delete it. Raises FilesMoveError."""
        name = f"{_PROBE}-{uuid.uuid4().hex[:8]}"
        self.write(name, io.BytesIO(b"phlo\n"), 5)
        try:
            if name not in self.files():
                raise FilesMoveError(f"A file written to {self.bucket} was not there afterwards")
            with self.open(name) as handle:
                handle.read()
        finally:
            self.remove(name)

    @contextmanager
    def _explained(self, doing: str) -> Generator[None]:
        """Turn what the service says into words that say what to do."""
        from minio.error import MinioException, S3Error
        from urllib3.exceptions import HTTPError

        try:
            yield
        except S3Error as exc:
            raise FilesMoveError(
                self._why(exc.code or "", (exc.message or str(exc)).rstrip("."), doing)
            ) from exc
        except (HTTPError, MinioException) as exc:
            reason = getattr(exc, "reason", None) or exc
            why = str(reason).rpartition(": ")[2] if isinstance(reason, HTTPError) else reason
            raise FilesMoveError(f"{self.service} could not be reached: {why}") from exc

    def _why(self, code: str, message: str, doing: str) -> str:
        if code == "NoSuchBucket":
            return f"{self.service} has no bucket called {self.bucket}. Make it there first"
        if code in _REFUSED_KEY:
            return f"{self.service} did not accept the access key and secret key ({message})"
        if code == "AccessDenied":
            return (
                f"The key may not {doing} {self.bucket}. It needs to read, write, list and "
                "delete there"
            )
        return f"{self.service} would not {doing} {self.bucket}: {message}"


def _http_client() -> Any:
    """What trusts the stack's own certificates too, when the project has them."""
    import urllib3

    from phlo.config import tls

    if (ca := tls.ca_file()) is None:
        return None
    bundle = Path(ca).with_name(tls.CA_BUNDLE_FILE)
    return urllib3.PoolManager(
        ca_certs=str(bundle if bundle.is_file() else ca),
        cert_reqs="CERT_REQUIRED",
        maxsize=_AT_ONCE,
        timeout=urllib3.Timeout(connect=30, read=300),
        retries=urllib3.Retry(total=5, backoff_factor=0.2, status_forcelist=[500, 502, 503, 504]),
    )


def copy_files(source: FileTree, target: FileTree, *, progress: Progress) -> CopiedFiles:
    """Copy what the target does not have, and check that it has everything then.

    A file that disappears from the source meanwhile is no longer needed there either.
    """
    from urllib3.exceptions import HTTPError

    wanted, there = source.files(), target.files()
    missing = {name: size for name, size in wanted.items() if there.get(name) != size}
    total = sum(missing.values()) or 1
    done, said = 0, monotonic()

    def one(name: str) -> int:
        for attempt in range(1, _ATTEMPTS + 1):
            try:
                with source.open(name) as handle:
                    target.write(name, handle, missing[name])
                return missing[name]
            except FileNotFoundError:
                return 0
            except (FilesMoveError, HTTPError, OSError) as exc:
                # A connection that broke half-way through a file, most often.
                if attempt == _ATTEMPTS:
                    raise FilesMoveError(f"{name} could not be copied: {exc}") from exc
                logger.info("file_copy_again", file=name, error=str(exc))
                sleep(attempt)
        raise AssertionError("unreachable")

    with ThreadPoolExecutor(max_workers=_AT_ONCE) as pool:
        try:
            for number, size in enumerate(pool.map(one, missing), start=1):
                done += size
                if monotonic() - said >= _SAY_EVERY:
                    said = monotonic()
                    progress(f"{number} of {len(missing)} files, {done * 100 // total}%")
        except BaseException:
            pool.shutdown(wait=False, cancel_futures=True)
            raise
    if missing:
        still, there = source.files(), target.files()
        if lost := [name for name in missing if name in still and there.get(name) != still[name]]:
            raise FilesMoveError(
                f"{len(lost)} files did not arrive whole, such as {lost[0]}. Try again: what "
                "did arrive is not copied twice"
            )
    return CopiedFiles(len(missing), sum(missing.values()), len(wanted) - len(missing))
