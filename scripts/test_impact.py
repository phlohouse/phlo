#!/usr/bin/env python3
"""Select and run only pytest files affected by changed Python modules via AST reverse dependencies.

Uses scripts/check_import_cycles.py's cached AST import graph to compute the
transitive reverse-dependency closure of changed modules under src/ and
packages/*/src/, then maps affected modules to test files that import them.
"""

from __future__ import annotations

import argparse
import re
import subprocess
from collections import deque
from pathlib import Path

import check_import_cycles
import select_ci

ROOT = Path(__file__).resolve().parents[1]


def _module_for_path(rel_path: str) -> str | None:
    parts = Path(rel_path).with_suffix("").parts
    if not rel_path.endswith(".py") or "src" not in parts:
        return None
    mod_parts = [p for p in parts[parts.index("src") + 1 :] if p != "__init__"]
    return ".".join(mod_parts) if mod_parts else None


def _reverse_graph(graph: dict[str, set[str]]) -> dict[str, set[str]]:
    rev: dict[str, set[str]] = {mod: set() for mod in graph}
    for src, targets in graph.items():
        for target in targets:
            rev.setdefault(target, set()).add(src)
    return rev


def affected_modules(
    changed_paths: set[str], *, max_depth: int = 1, use_cache: bool = True
) -> set[str]:
    """Return workspace modules importing any changed source module up to max_depth hops."""
    seeds = {mod for path in changed_paths if (mod := _module_for_path(path)) is not None}
    if not seeds:
        return set()
    graph = check_import_cycles.import_graph(check_import_cycles.SOURCES, use_cache=use_cache)
    rev = _reverse_graph(graph)
    visited = set(seeds)
    queue: deque[tuple[str, int]] = deque((mod, 0) for mod in seeds)
    while queue:
        current, depth = queue.popleft()
        if max_depth >= 0 and depth >= max_depth:
            continue
        for importer in rev.get(current, ()):
            if importer not in visited:
                visited.add(importer)
                queue.append((importer, depth + 1))
    return visited


def impacted_tests(
    changed_paths: set[str],
    *,
    root: Path = ROOT,
    max_depth: int = 1,
    use_cache: bool = True,
) -> list[str]:
    """Return sorted test file paths directly changed or importing an affected module."""
    modules = affected_modules(changed_paths, max_depth=max_depth, use_cache=use_cache)
    patterns: list[str] = []
    for mod in sorted(modules):
        parent, _, leaf = mod.rpartition(".")
        patterns.append(rf"\b{re.escape(mod)}\b")
        if parent:
            patterns.append(
                rf"from {re.escape(parent)} import (?:\([^)]*|[^\n]*)\b{re.escape(leaf)}\b"
            )
    for path in sorted(changed_paths):
        if path.startswith("scripts/") and path.endswith(".py"):
            patterns.append(rf"\b{re.escape(Path(path).stem)}\b")
    matcher = re.compile("|".join(patterns)) if patterns else None

    selected: list[str] = []
    for test_file in sorted(
        [*root.glob("tests/**/test_*.py"), *root.glob("packages/*/tests/**/test_*.py")]
    ):
        rel = test_file.relative_to(root).as_posix()
        if rel in changed_paths:
            selected.append(rel)
            continue
        if matcher is not None and matcher.search(test_file.read_text(encoding="utf-8")):
            selected.append(rel)
    return selected


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="origin/main")
    parser.add_argument(
        "--depth",
        type=int,
        default=1,
        help="Max reverse-import hops from changed modules (-1 for full transitive closure; default: 1).",
    )
    parser.add_argument("--list", action="store_true", help="Print impacted test paths and exit.")
    parser.add_argument("--no-cache", action="store_true", help="Bypass the AST import cache.")
    args, pytest_extra = parser.parse_known_args(argv)

    changed = select_ci.git_paths(args.base, working_tree=True)
    tests = impacted_tests(changed, max_depth=args.depth, use_cache=not args.no_cache)
    if args.list:
        for path in tests:
            print(path)
        return 0
    if not tests:
        print("No impacted tests found for current diff.")
        return 0
    print(f"Running {len(tests)} AST-impacted test file(s)...", flush=True)
    venv_pytest = ROOT / ".venv/bin/pytest"
    cmd = [
        str(venv_pytest) if venv_pytest.is_file() else "pytest",
        "-m",
        "not integration",
        "-n",
        "auto",
        "--dist",
        "worksteal",
        "-q",
        *pytest_extra,
        *tests,
    ]
    return subprocess.run(cmd, cwd=ROOT, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
