"""Do once, right after unpacking, what the first `phlo` would otherwise wait for.

Python keeps a compiled copy of each file it runs. A Mac also checks each library and program the
first time that it is loaded, which adds up to half a minute one by one, and to a few seconds
side by side. Writes one dot for each percent done.
"""

import os
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from pathlib import Path
from py_compile import PycInvalidationMode, compile

LOAD = """
import ctypes, sys
for path in sys.argv[1:]:
    try:
        ctypes.CDLL(path)
    except OSError:
        pass
"""
# Loading a library takes about as long as compiling this many files.
LIBRARY = 10


def compile_all(files: list[str]) -> int:
    for file in files:
        # A file for another Python version does not compile, and nothing loads it. By time, so
        # that a copy whose file uv has since replaced is not used.
        compile(file, quiet=2, invalidation_mode=PycInvalidationMode.TIMESTAMP)
    return len(files)


def touch(command: list[str], work: int) -> int:
    """Run a command only for what macOS remembers of it. PostgreSQL's modules do not load alone."""
    subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True)
    return work


def parts(items: list[str], size: int) -> list[list[str]]:
    return [items[start : start + size] for start in range(0, len(items), size)]


def main(store: Path) -> None:
    files = [str(p) for folder in ("python/lib", "site") for p in (store / folder).rglob("*.py")]
    libraries: list[str] = []
    programs: list[str] = []
    if sys.platform == "darwin":
        libraries = [
            str(p) for p in store.rglob("*") if p.suffix in (".so", ".dylib") and p.is_file()
        ]
        folders = ("bin", "programs", "project/bin", "site/nodejs_wheel/bin")
        postgres = "site/pixeltable_pgserver/pginstall18/bin"
        programs = [str(p) for name in (*folders, postgres) for p in (store / name).glob("*")]
    total = len(files) + LIBRARY * (len(libraries) + len(programs))
    done = shown = 0
    with ProcessPoolExecutor(os.cpu_count()) as compiling, ThreadPoolExecutor(8) as loading:
        work = [
            loading.submit(touch, [sys.executable, "-I", "-c", LOAD, *some], LIBRARY * len(some))
            for some in parts(libraries, 8)
        ]
        work += [loading.submit(touch, [program, "--version"], LIBRARY) for program in programs]
        work += [compiling.submit(compile_all, some) for some in parts(files, 50)]
        for finished in as_completed(work):
            done += finished.result()
            now = done * 100 // total
            os.write(1, b"." * (now - shown))
            shown = now


if __name__ == "__main__":
    main(Path(sys.argv[1]))
