"""Check explicit Python import edges, including deferred and type-only imports."""

from __future__ import annotations

import ast
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE_PATH = ROOT / ".import_linter_cache/ast_imports_v1.json"

# Pre-existing cycles and inward aggregator imports in packages newly brought
# under AST graph checking. No new entries may be added; shrink to zero as
# packages are untangled.
KNOWN_LEGACY_CYCLES: frozenset[tuple[str, ...]] = frozenset(
    {
        (
            "phlo_alerting.destinations.email",
            "phlo_alerting.destinations.pagerduty",
            "phlo_alerting.destinations.slack",
            "phlo_alerting.manager",
        ),
        (
            "phlo_api.api.v1",
            "phlo_api.api.v1_assets",
            "phlo_api.api.v1_branches",
            "phlo_api.api.v1_jobs",
            "phlo_api.api.v1_query",
            "phlo_api.api.v1_wap",
            "phlo_api.incidents",
            "phlo_api.usage",
        ),
        ("phlo_api.api.v1_upload_ingestion", "phlo_api.api.v1_uploads"),
        (
            "phlo_airflow.dags",
            "phlo_airflow.loader",
            "phlo_airflow.runs",
            "phlo_airflow.wap_schedules",
        ),
        ("phlo_ducklake.resource", "phlo_ducklake.revisions"),
        ("phlo_superset.hooks", "phlo_superset.semantic"),
    }
)
KNOWN_LEGACY_INWARD: frozenset[tuple[str, str]] = frozenset(
    {
        ("phlo_airflow.templates.phlo_dags", "phlo_airflow"),
        ("phlo_alerting.cli_alerts", "phlo_alerting"),
        ("phlo_dlt.plugin", "phlo_dlt"),
        ("phlo_lineage.cli_lineage", "phlo_lineage"),
        ("phlo_pandera.examples", "phlo_pandera"),
        ("phlo_pandera.examples", "phlo_pandera.schemas"),
        ("phlo_pandera.plugin", "phlo_pandera"),
        ("phlo_sling.plugin", "phlo_sling"),
        ("phlo_testing.warehouse_emulators.round_trip", "phlo_testing.warehouse_emulators"),
        ("phlo_transform.plugin", "phlo_transform"),
    }
)


def discover_sources() -> tuple[Path, ...]:
    """Return src/phlo plus every active workspace package source root."""
    roots = [ROOT / "src/phlo"]
    for pyproject in sorted((ROOT / "packages").glob("*/pyproject.toml")):
        src_dir = pyproject.parent / "src"
        if not src_dir.is_dir():
            continue
        for pkg in sorted(src_dir.iterdir()):
            if pkg.is_dir() and (pkg / "__init__.py").is_file():
                roots.append(pkg)
    return tuple(roots)


SOURCES = discover_sources()


def _extract_file_imports(path_str: str) -> list[tuple[int, int, str, int, list[str]]]:
    """Parse one Python file and return raw import tuples: (kind, lineno, module, level, names)."""
    tree = ast.parse(Path(path_str).read_text(encoding="utf-8"))
    records: list[tuple[int, int, str, int, list[str]]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            records.append((0, node.lineno, "", 0, [alias.name for alias in node.names]))
        elif isinstance(node, ast.ImportFrom):
            records.append(
                (
                    1,
                    node.lineno,
                    node.module or "",
                    node.level,
                    [alias.name for alias in node.names],
                )
            )
    return records


def _load_cache() -> dict[str, list]:
    try:
        data = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_cache(cache: dict[str, list]) -> None:
    try:
        CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = CACHE_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache, separators=(",", ":")), encoding="utf-8")
        tmp.replace(CACHE_PATH)
    except OSError:
        pass


def _parse_modules(modules: dict[str, Path], *, use_cache: bool) -> dict[str, list]:
    cache = _load_cache() if use_cache else {}
    parsed: dict[str, list] = {}
    stale: list[tuple[str, str, int, int]] = []
    for name, path in modules.items():
        key = str(path)
        if use_cache:
            st = path.stat()
            cached = cache.get(key)
            if cached is not None and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
                parsed[name] = cached[2]
                continue
            stale.append((name, key, st.st_mtime_ns, st.st_size))
        else:
            stale.append((name, key, 0, 0))

    if stale:
        can_parallel = (
            len(stale) >= 64
            and getattr(sys.modules.get(__name__), "_extract_file_imports", None)
            is _extract_file_imports
        )
        if can_parallel:
            workers = min(os.cpu_count() or 4, 8)
            with ProcessPoolExecutor(max_workers=workers) as pool:
                extracted = list(
                    pool.map(_extract_file_imports, [item[1] for item in stale], chunksize=32)
                )
        else:
            extracted = [_extract_file_imports(item[1]) for item in stale]
        for (name, key, mtime_ns, size), records in zip(stale, extracted, strict=True):
            parsed[name] = records
            if use_cache:
                cache[key] = [mtime_ns, size, records]
        if use_cache:
            _save_cache(cache)
    return parsed


_SKIP_DIRS = frozenset({"node_modules", ".output", "dist", "__pycache__", ".git", ".venv"})


def _walk_py_files(source: Path, *, only_name: str | None = None) -> list[Path]:
    found: list[Path] = []
    for current, dirs, files in os.walk(source):
        dirs[:] = sorted(d for d in dirs if d not in _SKIP_DIRS)
        current_path = Path(current)
        for filename in sorted(files):
            if only_name is not None:
                if filename == only_name:
                    found.append(current_path / filename)
            elif filename.endswith(".py"):
                found.append(current_path / filename)
    return found


def import_graph(sources: tuple[Path, ...], *, use_cache: bool = False) -> dict[str, set[str]]:
    """Resolve import statements to modules, without executing package roots.

    Attribute imports point at their defining import target; submodule imports
    point at the submodule. Implicit parent initialisation is not an explicit
    dependency edge. All AST depths count, including TYPE_CHECKING blocks.
    """
    modules = {}
    for source in sources:
        for path in _walk_py_files(source):
            parts = path.relative_to(source.parent).with_suffix("").parts
            name = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
            modules[name] = path

    parsed = _parse_modules(modules, use_cache=use_cache)
    graph: dict[str, set[str]] = {name: set() for name in modules}
    roots = {source.name for source in sources}
    for name, path in modules.items():
        package = name if path.name == "__init__.py" else name.rpartition(".")[0]
        pkg_parts = package.split(".")
        for kind, lineno, mod, level, alias_names in parsed[name]:
            if kind == 0:
                targets = alias_names
            else:
                base = mod
                if level:
                    prefix = pkg_parts[: len(pkg_parts) - level + 1]
                    base = ".".join([*prefix, *([base] if base else [])])
                targets = [
                    f"{base}.{alias}" if f"{base}.{alias}" in modules else base
                    for alias in alias_names
                ]
            for target in targets:
                if target.split(".")[0] in roots and target not in modules:
                    raise ValueError(f"{path}:{lineno}: missing local module {target}")
                if target in modules:
                    graph[name].add(target)
    return graph


def strongly_connected_components(graph: dict[str, set[str]]) -> list[list[str]]:
    """Return every nontrivial SCC using Tarjan's algorithm."""
    indices: dict[str, int] = {}
    low: dict[str, int] = {}
    stack: list[str] = []
    active: set[str] = set()
    cycles: list[list[str]] = []

    def visit(node: str) -> None:
        indices[node] = low[node] = len(indices)
        stack.append(node)
        active.add(node)
        for target in sorted(graph[node]):
            if target not in indices:
                visit(target)
                low[node] = min(low[node], low[target])
            elif target in active:
                low[node] = min(low[node], indices[target])
        if low[node] == indices[node]:
            component = []
            while True:
                target = stack.pop()
                active.remove(target)
                component.append(target)
                if target == node:
                    break
            if len(component) > 1 or node in graph[node]:
                cycles.append(sorted(component))

    for node in sorted(graph):
        if node not in indices:
            visit(node)
    return sorted(cycles)


def inward_aggregator_imports(
    graph: dict[str, set[str]], sources: tuple[Path, ...]
) -> list[tuple[str, str]]:
    """Public package roots are for outside consumers, never inward imports."""
    packages = {
        ".".join(path.relative_to(source.parent).parent.parts)
        for source in sources
        for path in _walk_py_files(source, only_name="__init__.py")
    }
    return sorted(
        (source, target)
        for source, targets in graph.items()
        for target in targets & packages
        if source.split(".")[0] == target.split(".")[0]
    )


def main() -> int:
    """Print complete SCCs and fail when any new explicit import cycle exists."""
    use_cache = not bool(os.environ.get("CI")) and "--no-cache" not in sys.argv
    graph = import_graph(SOURCES, use_cache=use_cache)
    cycles = strongly_connected_components(graph)
    inward = inward_aggregator_imports(graph, SOURCES)
    new_cycles = [c for c in cycles if tuple(c) not in KNOWN_LEGACY_CYCLES]
    new_inward = [edge for edge in inward if edge not in KNOWN_LEGACY_INWARD]
    print(
        f"AST imports: {len(graph)} modules, {sum(map(len, graph.values()))} edges, "
        f"{len(new_cycles)} new SCCs ({len(cycles) - len(new_cycles)} legacy), "
        f"{len(new_inward)} new inward imports ({len(inward) - len(new_inward)} legacy)"
    )
    for component in new_cycles:
        print(f"SCC ({len(component)} modules): {', '.join(component)}")
        members = set(component)
        for source in component:
            for target in sorted(graph[source] & members):
                print(f"  {source} -> {target}")
    for source, target in new_inward:
        print(f"Inward aggregator import: {source} -> {target}")
    if not cycles:
        try:
            tuple(TopologicalSorter(graph).static_order())
        except CycleError:
            return 1
    return int(bool(new_cycles or new_inward))


if __name__ == "__main__":
    sys.exit(main())
