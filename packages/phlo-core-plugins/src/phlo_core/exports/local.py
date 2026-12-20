"""``file://`` destination: a folder on this machine, such as a mounted client share.

``file:///srv/outbox`` writes each set under ``/srv/outbox/<export>/``. Every
file is written to a temporary name and renamed into place, so a reader never
sees half a file, and the manifest and ``current.json`` come last.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path
from urllib.parse import unquote, urlsplit

from phlo.capabilities.export_destinations import (
    DeliveryReceipt,
    ExportDelivery,
    ExportDeliveryError,
    ExportTarget,
    deliver_file_set,
)

from phlo_core.exports._options import reject_unknown


def _root(url: str) -> Path:
    parts = urlsplit(url)
    if parts.netloc not in ("", "localhost"):
        raise ValueError("file:// URLs must name a local path (file:///path)")
    path = unquote(parts.path)
    if not path.startswith("/"):
        raise ValueError("file:// URLs need an absolute path (file:///path)")
    return Path(path)


class _FolderWriter:
    def __init__(self, root: Path) -> None:
        self.root = root

    def _target(self, path: str) -> Path:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        return target

    def _replace(self, target: Path, write) -> None:
        fd, temporary = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
        try:
            with os.fdopen(fd, "wb") as handle:
                write(handle)
                handle.flush()
                os.fsync(handle.fileno())
            Path(temporary).replace(target)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise

    def put_file(self, path: str, source: Path) -> None:
        def copy(handle) -> None:
            with source.open("rb") as reader:
                shutil.copyfileobj(reader, handle)

        self._replace(self._target(path), copy)

    def put_bytes(self, path: str, data: bytes) -> None:
        self._replace(self._target(path), lambda handle: handle.write(data))

    def get_bytes(self, path: str) -> bytes | None:
        target = self.root / path
        return target.read_bytes() if target.is_file() else None


class FolderDestination:
    """Delivers to a local folder named by a ``file:///`` URL."""

    def match(self, url: str) -> int:
        return 10 if url.lower().startswith("file:") else 0

    def check(self, target: ExportTarget) -> None:
        _root(target.url)
        reject_unknown(target.options, ())

    def probe(self, target: ExportTarget) -> str:
        root = _root(target.url)
        if not root.is_dir():
            raise ExportDeliveryError("the folder does not exist")
        if not os.access(root, os.W_OK):
            raise ExportDeliveryError("the folder is not writable by this user")
        return "folder exists and is writable"

    def deliver(self, target: ExportTarget, delivery: ExportDelivery) -> DeliveryReceipt:
        root = _root(target.url)
        try:
            written, already = deliver_file_set(_FolderWriter(root), delivery, target.layout)
        except OSError as exc:
            raise ExportDeliveryError(f"cannot write the folder ({exc.strerror or exc})") from exc
        return DeliveryReceipt(
            location=f"file://{root}/{delivery.export}", items=written, already_delivered=already
        )
