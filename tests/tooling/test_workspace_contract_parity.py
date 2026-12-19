"""Verify workspace package lists, Ruff inheritance, and public export typing stay in sync."""

from __future__ import annotations

import ast
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _workspace_packages() -> list[tuple[str, str, Path]]:
    """Return (dist_name, import_name, pyproject_path) for every active package."""
    packages: list[tuple[str, str, Path]] = []
    for pyproject in sorted((ROOT / "packages").glob("*/pyproject.toml")):
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        dist_name = data["project"]["name"]
        src_dir = pyproject.parent / "src"
        import_dirs = sorted(
            p.name for p in src_dir.iterdir() if p.is_dir() and (p / "__init__.py").is_file()
        )
        assert len(import_dirs) == 1, (
            f"{pyproject} expected 1 package under src/, got {import_dirs}"
        )
        packages.append((dist_name, import_dirs[0], pyproject))
    return packages


def test_packages_inherit_root_ruff_config() -> None:
    """Nested [tool.ruff] tables must extend root pyproject.toml so lint rules stay active."""
    shadowed: list[str] = []
    for _dist, _mod, pyproject in _workspace_packages():
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        ruff = data.get("tool", {}).get("ruff")
        if ruff is not None and ruff.get("extend") != "../../pyproject.toml":
            shadowed.append(str(pyproject.relative_to(ROOT)))
    assert shadowed == [], f"Packages shadow root Ruff config: {shadowed}"


def test_pyproject_workspace_lists_match_active_packages() -> None:
    """Every workspace package must be wired into import-linter, ty, and uv.sources."""
    root_data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    packages = _workspace_packages()
    dist_names = {dist for dist, _mod, _path in packages}
    import_names = {mod for _dist, mod, _path in packages}

    root_packages = set(root_data["tool"]["importlinter"]["root_packages"])
    assert import_names <= root_packages, (
        f"Missing from importlinter.root_packages: {import_names - root_packages}"
    )

    contracts = {c["name"]: c for c in root_data["tool"]["importlinter"]["contracts"]}
    core_forbidden = set(contracts["Core never imports a plugin package"]["forbidden_modules"])
    assert import_names <= core_forbidden, (
        f"Missing from core forbidden_modules: {import_names - core_forbidden}"
    )

    plugin_independence = set(contracts["Plugins never import each other"]["modules"])
    expected_plugins = import_names - {"phlo_testing"}
    assert expected_plugins <= plugin_independence, (
        f"Missing from plugin independence contract: {expected_plugins - plugin_independence}"
    )

    extra_paths = set(root_data["tool"]["ty"]["environment"]["extra-paths"])
    expected_extra_paths = {f"packages/{path.parent.name}/src" for _d, _m, path in packages}
    assert expected_extra_paths <= extra_paths, (
        f"Missing from ty.environment.extra-paths: {expected_extra_paths - extra_paths}"
    )

    uv_sources = set(root_data["tool"]["uv"]["sources"])
    assert dist_names <= uv_sources, f"Missing from tool.uv.sources: {dist_names - uv_sources}"


def test_phlo_init_type_checking_exports_match_all() -> None:
    """Every lazy symbol in phlo.__all__ must have a static TYPE_CHECKING re-export."""
    init_path = ROOT / "src" / "phlo" / "__init__.py"
    tree = ast.parse(init_path.read_text(encoding="utf-8"))
    type_checking_names: set[str] = set()
    for node in tree.body:
        if (
            isinstance(node, ast.If)
            and isinstance(node.test, ast.Name)
            and node.test.id == "TYPE_CHECKING"
        ):
            for stmt in node.body:
                if isinstance(stmt, ast.ImportFrom):
                    for alias in stmt.names:
                        type_checking_names.add(alias.asname or alias.name)
                elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                    type_checking_names.add(stmt.target.id)

    import phlo

    expected = set(phlo.__all__) - {"__version__"}
    missing = sorted(expected - type_checking_names)
    assert missing == [], f"Missing TYPE_CHECKING exports in src/phlo/__init__.py: {missing}"
