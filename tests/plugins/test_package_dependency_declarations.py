"""Check imports between workspace distributions against metadata and approved edges."""

from __future__ import annotations

import ast
import re
import sys
import tomllib
from importlib.metadata import packages_distributions
from pathlib import Path
from typing import TYPE_CHECKING

from packaging.requirements import Requirement

if TYPE_CHECKING:
    from collections.abc import Iterator

    import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
PACKAGES_DIR = REPO_ROOT / "packages"

# Existing integration edges. New provider-to-provider imports need explicit review.
ALLOWED_PROVIDER_EDGES = {
    ("phlo-api", "phlo-dagster"),
    ("phlo-api", "phlo-iceberg"),
    ("phlo-api", "phlo-pandera"),
    ("phlo-api", "phlo-postgres"),
    ("phlo-core-plugins", "phlo-pandera"),
    ("phlo-dbt", "phlo-pandera"),
    ("phlo-observe-plugin", "phlo-dagster"),
    ("phlo-openmetadata", "phlo-pandera"),
    ("phlo-pandera", "phlo-trino"),
    ("phlo-polaris", "phlo-postgres"),
    # It is a file parser, and phlo-files defines what those are.
    ("phlo-stencil", "phlo-files"),
    ("phlo-testing", "phlo-dbt"),
    ("phlo-testing", "phlo-iceberg"),
    ("phlo-testing", "phlo-nessie"),
    ("phlo-testing", "phlo-trino"),
}


def _module_to_distribution_map(packages_dir: Path) -> dict[str, str]:
    mapping = {"phlo": "phlo"}
    for pyproject in packages_dir.glob("*/pyproject.toml"):
        with pyproject.open("rb") as handle:
            distribution = tomllib.load(handle)["project"]["name"]
        for module_dir in (pyproject.parent / "src").glob("phlo_*"):
            if module_dir.is_dir() and (module_dir / "__init__.py").exists():
                mapping[module_dir.name] = distribution
    return mapping


def _declared_internal_dependencies(pyproject: Path) -> set[str]:
    with pyproject.open("rb") as handle:
        project = tomllib.load(handle)["project"]
    groups = [project.get("dependencies", []), *project.get("optional-dependencies", {}).values()]
    return {Requirement(spec).name for group in groups for spec in group}


def _imported_internal_dependencies(
    src_dir: Path, module_to_distribution: dict[str, str]
) -> set[str]:
    imported: set[str] = set()
    for pyfile in src_dir.rglob("*.py"):
        tree = ast.parse(pyfile.read_text(encoding="utf-8"), filename=str(pyfile))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules = (alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                modules = (node.module,)
            else:
                continue
            for module in modules:
                distribution = module_to_distribution.get(module.split(".", 1)[0])
                if distribution:
                    imported.add(distribution)
    return imported


def _graph_errors(packages_dir: Path, mapping: dict[str, str]) -> list[str]:
    edges: dict[str, set[str]] = {}
    errors: list[str] = []
    for pyproject in sorted(packages_dir.glob("*/pyproject.toml")):
        with pyproject.open("rb") as handle:
            package = tomllib.load(handle)["project"]["name"]
        declared = _declared_internal_dependencies(pyproject)
        imported = _imported_internal_dependencies(pyproject.parent / "src", mapping) - {package}
        edges[package] = imported - {"phlo"}
        for dependency in sorted(imported):
            if dependency not in declared:
                errors.append(
                    f"{package} imports {dependency} without a declared requirement or extra"
                )
            if dependency != "phlo" and (package, dependency) not in ALLOWED_PROVIDER_EDGES:
                errors.append(f"{package} imports {dependency} outside approved provider edges")

    visited: set[str] = set()
    active: set[str] = set()

    def visit(package: str, path: list[str]) -> None:
        if package in active:
            errors.append("package import cycle: " + " -> ".join([*path, package]))
            return
        if package in visited:
            return
        active.add(package)
        for dependency in sorted(edges.get(package, ())):
            visit(dependency, [*path, package])
        active.remove(package)
        visited.add(package)

    for package in sorted(edges):
        visit(package, [])
    return errors


def test_runtime_internal_imports_are_declared_and_approved_without_cycles() -> None:
    assert _graph_errors(PACKAGES_DIR, _module_to_distribution_map(PACKAGES_DIR)) == []


def test_graph_rejects_nested_undeclared_imports_and_cycles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    packages = tmp_path / "packages"
    for name in ("alpha", "beta"):
        module = packages / f"phlo-{name}" / "src" / f"phlo_{name}"
        module.mkdir(parents=True)
        (module / "__init__.py").touch()
        (module.parent.parent / "pyproject.toml").write_text(
            f"[project]\nname = 'phlo-{name}'\nversion = '0.1.0'\n",
            encoding="utf-8",
        )
    alpha = packages / "phlo-alpha/src/phlo_alpha/__init__.py"
    alpha.write_text("def use_beta():\n    from phlo_beta import plugin\n", encoding="utf-8")
    mapping = _module_to_distribution_map(packages)

    assert "phlo-alpha imports phlo-beta without a declared requirement or extra" in _graph_errors(
        packages, mapping
    )
    assert "phlo-alpha imports phlo-beta outside approved provider edges" in _graph_errors(
        packages, mapping
    )

    for name, dependency in (("alpha", "beta"), ("beta", "alpha")):
        project = packages / f"phlo-{name}" / "pyproject.toml"
        project.write_text(
            project.read_text(encoding="utf-8") + f"dependencies = ['phlo-{dependency}>=0.1']\n",
            encoding="utf-8",
        )
    (packages / "phlo-beta/src/phlo_beta/__init__.py").write_text(
        "import phlo_alpha\n", encoding="utf-8"
    )
    monkeypatch.setattr(
        f"{__name__}.ALLOWED_PROVIDER_EDGES",
        {("phlo-alpha", "phlo-beta"), ("phlo-beta", "phlo-alpha")},
    )
    assert any(
        error.startswith("package import cycle:") for error in _graph_errors(packages, mapping)
    )


def _normalized(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _required_third_party_modules(node: ast.AST) -> Iterator[tuple[str, int]]:
    """Yield imports that must work, skipping type hints and handled missing packages."""
    if isinstance(node, ast.Try) and any(
        handler.type is None
        or re.search(r"\b(ImportError|ModuleNotFoundError|Exception)\b", ast.unparse(handler.type))
        for handler in node.handlers
    ):
        children: list[ast.AST] = [*node.handlers, *node.orelse, *node.finalbody]
    elif isinstance(node, ast.If) and "TYPE_CHECKING" in ast.unparse(node.test):
        children = list(node.orelse)
    else:
        children = list(ast.iter_child_nodes(node))
    names: list[str] = []
    if isinstance(node, ast.Import):
        names = [alias.name for alias in node.names]
    elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
        names = [node.module]
    for name in names:
        module = name.split(".", 1)[0]
        if module not in sys.stdlib_module_names:
            yield module, node.lineno
    for child in children:
        yield from _required_third_party_modules(child)


def _installed_with(package: str, locked: dict[str, list[dict]]) -> set[str]:
    """Every distribution that installing the package with all its extras brings."""
    own_extras = {
        extra
        for entry in locked.get(package, [])
        for extra in entry.get("optional-dependencies", {})
    }
    seen: set[tuple[str, str]] = set()
    pending = [(package, extra) for extra in ("", *own_extras)]
    while pending:
        name, extra = pending.pop()
        if (name, extra) in seen:
            continue
        seen.add((name, extra))
        for entry in locked.get(name, []):
            requirements = (
                entry.get("optional-dependencies", {}).get(extra, [])
                if extra
                else entry.get("dependencies", [])
            )
            for requirement in requirements:
                dependency = _normalized(requirement["name"])
                pending.extend((dependency, item) for item in ("", *requirement.get("extra", ())))
    return {name for name, _extra in seen}


def _undeclared_third_party_imports(
    package: str,
    src_dir: Path,
    locked: dict[str, list[dict]],
    distributions: dict[str, list[str]],
    internal: dict[str, str],
) -> list[str]:
    installed = _installed_with(_normalized(package), locked)
    errors: dict[str, str] = {}
    # Code with its own metadata is a package for a tool's image, and runs on what is there.
    elsewhere = {metadata.parent for metadata in src_dir.rglob("*.dist-info")}
    for pyfile in sorted(src_dir.rglob("*.py")):
        if elsewhere & set(pyfile.parents):
            continue
        tree = ast.parse(pyfile.read_text(encoding="utf-8"), filename=str(pyfile))
        for module, line in _required_third_party_modules(tree):
            if module in internal or module in errors:
                continue
            providers = {_normalized(name) for name in distributions.get(module, [])}
            if not providers & installed:
                errors[module] = f"{package} imports {module} ({pyfile.name}:{line})"
    return list(errors.values())


def test_every_import_comes_with_the_package_that_uses_it() -> None:
    """The workspace installs every package, so no other test sees a missing requirement."""
    locked: dict[str, list[dict]] = {}
    for entry in tomllib.loads((REPO_ROOT / "uv.lock").read_text(encoding="utf-8"))["package"]:
        locked.setdefault(_normalized(entry["name"]), []).append(entry)
    distributions = {name: list(found) for name, found in packages_distributions().items()}
    internal = _module_to_distribution_map(PACKAGES_DIR)
    errors = [
        error
        for pyproject in [
            REPO_ROOT / "pyproject.toml",
            *sorted(PACKAGES_DIR.glob("*/pyproject.toml")),
        ]
        for error in _undeclared_third_party_imports(
            tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["name"],
            pyproject.parent / "src",
            locked,
            distributions,
            internal,
        )
    ]
    assert errors == []


def test_an_import_needs_a_requirement_unless_its_absence_is_handled(tmp_path: Path) -> None:
    (tmp_path / "module.py").write_text(
        """
from typing import TYPE_CHECKING
import json
import declared
import transitive.part
if TYPE_CHECKING:
    import hinted
try:
    import handled
except ImportError:
    handled = None
def later():
    import from_extra
    import missing
""",
        encoding="utf-8",
    )
    locked: dict[str, list[dict]] = {
        "phlo-alpha": [
            {
                "dependencies": [{"name": "declared"}],
                "optional-dependencies": {"more": [{"name": "from-extra"}]},
            }
        ],
        "declared": [{"dependencies": [{"name": "transitive"}]}],
    }
    names = ("declared", "transitive", "hinted", "handled", "from_extra", "missing")
    found = _undeclared_third_party_imports(
        "phlo-alpha", tmp_path, locked, {name: [name] for name in names}, {}
    )
    assert found == ["phlo-alpha imports missing (module.py:14)"]
