"""Check explicit Python import edges, including deferred and type-only imports."""

from __future__ import annotations

import ast
import sys
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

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
            "phlo_api.api.v1_branch_workflows",
            "phlo_api.api.v1_jobs",
            "phlo_api.api.v1_query",
            "phlo_api.api.v1_semantic",
            "phlo_api.api.v1_wap",
            "phlo_api.incidents",
            "phlo_api.usage",
        ),
        ("phlo_api.api.v1_upload_ingestion", "phlo_api.api.v1_uploads"),
        (
            "phlo_airflow.dags",
            "phlo_airflow.loader",
            "phlo_airflow.platform",
            "phlo_airflow.runs",
            "phlo_airflow.wap_schedules",
        ),
        ("phlo_ducklake.resource", "phlo_ducklake.revisions"),
        ("phlo_superset.hooks", "phlo_superset.semantic"),
        ("phlo_transform.editor", "phlo_transform.editor_execution"),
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


def import_graph(sources: tuple[Path, ...]) -> dict[str, set[str]]:
    """Resolve import statements to modules, without executing package roots.

    Attribute imports point at their defining import target; submodule imports
    point at the submodule. Implicit parent initialisation is not an explicit
    dependency edge. All AST depths count, including TYPE_CHECKING blocks.
    """
    modules = {}
    for source in sources:
        for path in sorted(source.rglob("*.py")):
            parts = path.relative_to(source.parent).with_suffix("").parts
            name = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
            modules[name] = path
    graph: dict[str, set[str]] = {name: set() for name in modules}
    roots = {source.name for source in sources}
    for name, path in modules.items():
        package = name if path.name == "__init__.py" else name.rpartition(".")[0]
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            targets = []
            if isinstance(node, ast.Import):
                targets = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:
                    prefix = package.split(".")[: len(package.split(".")) - node.level + 1]
                    base = ".".join([*prefix, *([base] if base else [])])
                targets = [
                    f"{base}.{alias.name}" if f"{base}.{alias.name}" in modules else base
                    for alias in node.names
                ]
            for target in targets:
                if target.split(".")[0] in roots and target not in modules:
                    raise ValueError(f"{path}:{node.lineno}: missing local module {target}")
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
        for path in source.rglob("__init__.py")
    }
    return sorted(
        (source, target)
        for source, targets in graph.items()
        for target in targets & packages
        if source.split(".")[0] == target.split(".")[0]
    )


def main() -> int:
    """Print complete SCCs and fail when any new explicit import cycle exists."""
    graph = import_graph(SOURCES)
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
