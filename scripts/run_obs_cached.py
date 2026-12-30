#!/usr/bin/env python3
"""Run Observatory checks (typecheck, lint, format, knip) with a local mtime+size fingerprint cache.

Skips re-running a check when no Observatory source or config file changed since
the last passing run of that task. Disabled automatically on CI or with --no-cache.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OBS_DIR = ROOT / "packages/phlo-observatory/src/phlo_observatory"
CACHE_DIR = OBS_DIR / "node_modules/.cache/phlo-obs-checks"
_SKIP_DIRS = frozenset({"node_modules", ".output", "dist", ".git", ".nitro", ".tanstack"})
_TRACKED_SUFFIXES = frozenset({".ts", ".tsx", ".js", ".mjs", ".cjs", ".json", ".css"})

_TASKS: dict[str, tuple[list[str], list[str]]] = {
    "typecheck": (["tsc", "--noEmit"], ["npm", "--prefix", str(OBS_DIR), "run", "typecheck"]),
    "lint": (
        [
            "eslint",
            "src",
            "--ext",
            ".ts,.tsx",
            "--cache",
            "--cache-location",
            "node_modules/.cache/eslint/.eslintcache",
            "--max-warnings",
            "0",
        ],
        ["npm", "--prefix", str(OBS_DIR), "run", "lint", "--", "--max-warnings", "0"],
    ),
    "format": (
        [
            "prettier",
            "--cache",
            "--cache-location",
            "node_modules/.cache/prettier/.prettiercache",
            "--check",
            ".",
        ],
        ["npm", "--prefix", str(OBS_DIR), "run", "format", "--", "--check", "."],
    ),
    "knip": (["knip", "--no-progress"], ["npm", "--prefix", str(OBS_DIR), "run", "knip"]),
}


def _fingerprint() -> str:
    hasher = hashlib.blake2b(digest_size=16)
    for current, dirs, files in os.walk(OBS_DIR):
        dirs[:] = sorted(d for d in dirs if d not in _SKIP_DIRS)
        for filename in sorted(files):
            path = Path(current) / filename
            if path.suffix not in _TRACKED_SUFFIXES:
                continue
            try:
                st = path.stat()
            except OSError:
                continue
            hasher.update(f"{path}:{st.st_mtime_ns}:{st.st_size}\n".encode())
    return hasher.hexdigest()


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    task = next((a for a in args if not a.startswith("-")), "")
    if task not in _TASKS:
        print(f"Usage: {sys.argv[0]} {{{'|'.join(_TASKS)}}} [--no-cache]", file=sys.stderr)
        return 2
    no_cache = "--no-cache" in args or bool(os.environ.get("CI"))
    cache_path = CACHE_DIR / f"{task}.json"
    fp = "" if no_cache else _fingerprint()
    if not no_cache:
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            if cached.get("fingerprint") == fp:
                return 0
        except (OSError, json.JSONDecodeError):
            pass

    direct_args, fallback_cmd = _TASKS[task]
    bin_path = OBS_DIR / "node_modules/.bin" / direct_args[0]
    if bin_path.is_file():
        cmd = [str(bin_path), *direct_args[1:]]
        cwd = OBS_DIR
    else:
        cmd = fallback_cmd
        cwd = ROOT
    result = subprocess.run(cmd, cwd=cwd, check=False)
    if result.returncode == 0 and not no_cache:
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(json.dumps({"fingerprint": fp}), encoding="utf-8")
        except OSError:
            pass
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
