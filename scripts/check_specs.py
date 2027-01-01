#!/usr/bin/env python3
"""Check every TLA+ spec in docs/architecture/formal with the TLC model checker.

Each ``Name.tla`` needs a ``Name.cfg`` beside it, which names what to check:
``INVARIANTS`` for what must always hold, ``PROPERTIES`` for what must happen in
the end, and ``CHECK_DEADLOCK FALSE`` where a finished run is allowed to stop.
Needs Java 11 or later. TLC is downloaded once and its checksum verified.
"""

from __future__ import annotations

import hashlib
import http.client
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPECS = ROOT / "docs/architecture/formal"
TLC_VERSION = "1.7.4"
TLC_URL = f"https://github.com/tlaplus/tlaplus/releases/download/v{TLC_VERSION}/tla2tools.jar"
TLC_SHA256 = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"
RETRY_SECONDS = 5
CACHE = Path.home() / ".cache/phlo-dev"


def checksum(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tlc_jar(cache: Path = CACHE) -> Path:
    """Return the pinned TLC, downloading it when it is missing or damaged."""
    jar = cache / f"tla2tools-{TLC_VERSION}.jar"
    if jar.is_file() and checksum(jar) == TLC_SHA256:
        return jar
    problem = ""
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache) as directory:
        download = Path(directory) / jar.name
        for attempt in range(3):
            if attempt:
                time.sleep(RETRY_SECONDS)
            try:
                with urllib.request.urlopen(TLC_URL, timeout=60) as response:
                    download.write_bytes(response.read())
            except (OSError, http.client.HTTPException) as error:
                problem = str(error)
                continue
            if checksum(download) == TLC_SHA256:
                download.replace(jar)
                return jar
            problem = "it does not have the expected checksum"
    raise SystemExit(f"Could not download {TLC_URL}: {problem}.")


def specs(directory: Path = SPECS) -> list[Path]:
    """Return every spec, refusing one that nothing would check."""
    found = sorted(directory.glob("*.tla"))
    if not found:
        raise SystemExit(f"No TLA+ specs found in {directory}.")
    for spec in found:
        if not spec.with_suffix(".cfg").is_file():
            raise SystemExit(f"{spec.name} has no {spec.stem}.cfg, so TLC cannot check it.")
    return found


def check(spec: Path, jar: Path) -> bool:
    """Run TLC on one spec, printing its output only when it finds a problem."""
    with tempfile.TemporaryDirectory() as states:
        result = subprocess.run(
            [
                *("java", "-XX:+UseParallelGC", "-cp", str(jar), "tlc2.TLC"),
                *("-workers", "auto", "-metadir", states),
                *("-config", spec.with_suffix(".cfg").name, spec.name),
            ],
            cwd=spec.parent,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            check=False,
        )
    if result.returncode:
        print(result.stdout)
        print(f"{spec.name}: failed")
        return False
    counts = [line for line in result.stdout.splitlines() if "distinct states found" in line]
    print(f"{spec.name}: ok, {counts[-1] if counts else 'no states counted'}")
    return True


def main() -> int:
    if shutil.which("java") is None:
        raise SystemExit("Checking the TLA+ specs needs Java 11 or later on PATH.")
    found = specs()
    jar = tlc_jar()
    passed = [check(spec, jar) for spec in found]  # every spec, also after a failure
    return 0 if all(passed) else 1


if __name__ == "__main__":
    sys.exit(main())
