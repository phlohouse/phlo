"""Canonical enforcing entrypoint for import contracts and the complete AST graph."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

from check_import_cycles import ROOT, SOURCES, _walk_py_files, main

_CACHE_PATH = ROOT / ".import_linter_cache/imports_gate_v1.json"


def _fingerprint() -> str:
    hasher = hashlib.blake2b(digest_size=16)
    tracked = [
        ROOT / "pyproject.toml",
        ROOT / "scripts/check_import_cycles.py",
        ROOT / "scripts/check_imports.py",
    ]
    for source in SOURCES:
        tracked.extend(_walk_py_files(source))
    for path in tracked:
        try:
            st = path.stat()
        except OSError:
            continue
        hasher.update(f"{path}:{st.st_mtime_ns}:{st.st_size}\n".encode())
    return hasher.hexdigest()


if __name__ == "__main__":
    use_cache = not os.environ.get("CI") and "--no-cache" not in sys.argv
    fp = _fingerprint() if use_cache else ""
    if use_cache:
        try:
            cached = json.loads(_CACHE_PATH.read_text(encoding="utf-8"))
            if cached.get("fingerprint") == fp:
                sys.exit(0)
        except (OSError, json.JSONDecodeError):
            pass

    venv_bin = Path(sys.executable).with_name("lint-imports")
    cmd = [str(venv_bin) if venv_bin.is_file() else "lint-imports"]
    if os.environ.get("CI"):
        cmd.append("--no-cache")
    proc = subprocess.Popen(cmd, cwd=ROOT)
    graph_result = main()
    lint_result = proc.wait()
    exit_code = lint_result or graph_result
    if exit_code == 0 and use_cache:
        try:
            _CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
            _CACHE_PATH.write_text(json.dumps({"fingerprint": fp}), encoding="utf-8")
        except OSError:
            pass
    sys.exit(exit_code)
