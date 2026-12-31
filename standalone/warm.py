"""Do once, right after unpacking, what the first `phlo` would otherwise wait for.

Python keeps a compiled copy of each file it runs. A Mac also checks each library and program the
first time that it is loaded, which adds up to half a minute one by one, and to a few seconds
side by side. What is the same file as in the version before is done already. Writes one dot for
each percent done.
"""

import os
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from importlib.util import cache_from_source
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
# How many percent of the work it is to look for what the version before has done.
SHARING = 60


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


def dots(shown: int, now: int) -> int:
    os.write(1, b"." * (now - shown))
    return now


def parts(items: list[str], size: int) -> list[list[str]]:
    return [items[start : start + size] for start in range(0, len(items), size)]


def is_shared(path: Path, store: Path, old: Path | None) -> bool:
    """Whether this is a hard link to the same file of the version before."""
    if old is None:
        return False
    here = path.stat()
    if here.st_nlink < 2:
        return False
    try:
        before = (old / path.relative_to(store)).stat()
    except OSError:
        return False
    return (here.st_dev, here.st_ino) == (before.st_dev, before.st_ino)


def share_compiled(path: Path, store: Path, old: Path) -> bool:
    here = Path(cache_from_source(path))
    here.parent.mkdir(exist_ok=True)
    try:
        os.link(cache_from_source(old / path.relative_to(store)), here)
    except FileExistsError:
        return True
    except OSError:
        return False
    return True


def main(store: Path, old: Path | None) -> None:
    sources = [p for name in ("python/lib", "site") for p in (store / name).rglob("*.py")]
    shown = 0
    files = [str(p) for p in sources]
    if old:
        files = []
        for at, path in enumerate(sources):
            if not (is_shared(path, store, old) and share_compiled(path, store, old)):
                files.append(str(path))
            shown = dots(shown, at * SHARING // len(sources))
    libraries: list[str] = []
    programs: list[str] = []
    if sys.platform == "darwin":
        libraries = [
            str(p)
            for p in store.rglob("*")
            if p.suffix in (".so", ".dylib") and p.is_file() and not is_shared(p, store, old)
        ]
        folders = ("bin", "programs", "project/bin", "site/nodejs_wheel/bin")
        postgres = "site/pixeltable_pgserver/pginstall18/bin"
        found = [p for name in (*folders, postgres) for p in (store / name).glob("*")]
        programs = [str(p) for p in found if not is_shared(p, store, old)]
    total = len(files) + LIBRARY * (len(libraries) + len(programs))
    done, first = 0, shown
    with ProcessPoolExecutor(os.cpu_count()) as compiling, ThreadPoolExecutor(8) as loading:
        work = [
            loading.submit(touch, [sys.executable, "-I", "-c", LOAD, *some], LIBRARY * len(some))
            for some in parts(libraries, 8)
        ]
        work += [loading.submit(touch, [program, "--version"], LIBRARY) for program in programs]
        work += [compiling.submit(compile_all, some) for some in parts(files, 50)]
        for finished in as_completed(work):
            done += finished.result()
            shown = dots(shown, first + done * (100 - first) // total)
    dots(shown, 100)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]) if sys.argv[2] else None)
