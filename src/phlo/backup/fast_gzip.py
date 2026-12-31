"""Write a gzip file with all processor cores.

The data is cut into blocks that are compressed side by side and written one after the
other, each as a gzip member of its own. Everything that reads gzip reads such a file:
``tarfile``, ``gunzip`` and every phlo.
"""

from __future__ import annotations

import io
import os
import zlib
from collections import deque
from collections.abc import Buffer
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from types import TracebackType

_BLOCK_BYTES = 1024 * 1024
# Level 9 takes five times as long, and saves less than 1% on a lakehouse's files.
_LEVEL = 6
_GZIP_FORMAT = 16 + zlib.MAX_WBITS
# More only helps a disk that writes faster than eight cores compress.
_MOST_THREADS = 8


def _member(block: bytes) -> bytes:
    compressor = zlib.compressobj(_LEVEL, zlib.DEFLATED, _GZIP_FORMAT)
    return compressor.compress(block) + compressor.flush()


class FastGzipFile(io.BufferedIOBase):
    """A file to write to, for ``tarfile.open(fileobj=..., mode="w|")``.

    Use it with ``with``: only its end writes the last blocks. When the block fails, the
    rest is thrown away.
    """

    def __init__(self, path: Path) -> None:
        threads = min(os.cpu_count() or 1, _MOST_THREADS)
        self._file = path.open("wb")
        # zlib lets other threads run while it compresses.
        self._pool = ThreadPoolExecutor(threads, thread_name_prefix="phlo-gzip")
        self._most_waiting = threads * 2
        self._waiting: deque[Future[bytes]] = deque()
        self._block = bytearray()

    def write(self, data: Buffer, /) -> int:
        """Take data to compress. It waits when the disk or the cores cannot keep up."""
        before = len(self._block)
        self._block += data
        taken = len(self._block) - before
        while len(self._block) >= _BLOCK_BYTES:
            self._compress(bytes(self._block[:_BLOCK_BYTES]))
            del self._block[:_BLOCK_BYTES]
        return taken

    def _compress(self, block: bytes) -> None:
        self._waiting.append(self._pool.submit(_member, block))
        while len(self._waiting) > self._most_waiting:
            self._file.write(self._waiting.popleft().result())

    def __enter__(self) -> FastGzipFile:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        with self._file:
            try:
                if exc_type is None:
                    # Also when nothing was written: an empty file is no gzip file.
                    self._compress(bytes(self._block))
                    while self._waiting:
                        self._file.write(self._waiting.popleft().result())
            finally:
                self._pool.shutdown(cancel_futures=True)
