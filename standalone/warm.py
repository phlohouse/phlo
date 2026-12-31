"""Do once, right after unpacking, what the first `phlo` would otherwise wait for.

Python keeps a compiled copy of each file it runs, and a Mac checks each library the first
time that it is loaded. Writes one dot for each percent done.
"""

import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from py_compile import PycInvalidationMode, compile


def compile_all(files: list[str]) -> int:
    for file in files:
        # A file for another Python version does not compile, and nothing loads it. By time, so
        # that a copy whose file uv has since replaced is not used.
        compile(file, quiet=2, invalidation_mode=PycInvalidationMode.TIMESTAMP)
    return len(files)


def main(store: Path) -> None:
    files = [
        str(path) for folder in ("python/lib", "site") for path in (store / folder).rglob("*.py")
    ]
    parts = [files[start : start + 50] for start in range(0, len(files), 50)]
    done = shown = 0
    with ProcessPoolExecutor(os.cpu_count()) as pool:
        for count in pool.map(compile_all, parts):
            done += count
            now = done * 100 // len(files)
            os.write(1, b"." * (now - shown))
            shown = now


if __name__ == "__main__":
    main(Path(sys.argv[1]))
