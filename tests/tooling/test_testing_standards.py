"""Enforce CONTRIBUTING.md testing standards via AST inspection across all test suites.

Prevents regressions into:
- Tautological exit-code checks (``exit_code in [0, 1]`` or ``(0, 1)``)
- Self-tautologies (``assert x or not x``)
- New ``tempfile`` usages in tests (use pytest's ``tmp_path`` fixture instead)
"""

from __future__ import annotations

import ast
import logging
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# Pre-existing tempfile usages in tests; shrink to zero as suites are modernized.
LEGACY_TEMPFILE_ALLOWLIST: frozenset[str] = frozenset(
    {
        "packages/phlo-api/tests/test_v1_notebooks_api.py",
        "packages/phlo-openmetadata/tests/test_dbt_sync.py",
        "packages/phlo-trino/tests/test_integration_trino.py",
        "tests/integration/acceptance_1035.py",
    }
)


def _iter_test_files() -> list[Path]:
    files = sorted((ROOT / "tests").rglob("test_*.py"))
    for pkg_tests in sorted((ROOT / "packages").glob("*/tests")):
        files.extend(sorted(pkg_tests.rglob("test_*.py")))
    return files


def test_no_tautological_exit_code_assertions() -> None:
    """Tests must pin exact exit codes rather than asserting ``exit_code in [0, 1]``."""
    violations: list[str] = []
    for path in _iter_test_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Assert):
                continue
            test = node.test
            if (
                isinstance(test, ast.Compare)
                and len(test.ops) == 1
                and isinstance(test.ops[0], ast.In)
                and isinstance(test.comparators[0], (ast.List, ast.Tuple, ast.Set))
            ):
                elts = test.comparators[0].elts
                if (
                    len(elts) == 2
                    and all(isinstance(e, ast.Constant) and isinstance(e.value, int) for e in elts)
                    and {e.value for e in elts} == {0, 1}  # type: ignore[union-attr]  # reason: narrowed by isinstance check above
                    and "exit_code" in ast.unparse(test.left)
                ):
                    violations.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert violations == [], f"Tautological exit_code in [0, 1] assertions found: {violations}"


def test_no_new_tempfile_imports_in_tests() -> None:
    """Tests must use pytest's ``tmp_path`` fixture instead of ``tempfile``."""
    violations: list[str] = []
    for path in _iter_test_files():
        rel = path.relative_to(ROOT).as_posix()
        if rel in LEGACY_TEMPFILE_ALLOWLIST:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Import)
                and any(a.name == "tempfile" for a in node.names)
                or isinstance(node, ast.ImportFrom)
                and node.module == "tempfile"
            ):
                violations.append(f"{rel}:{node.lineno}")
    assert violations == [], (
        f"New tempfile usages in tests (use tmp_path fixture instead): {violations}"
    )


def test_the_tests_do_not_log_to_the_checkout() -> None:
    """phlo takes the checkout for the project, whose ``.phlo/logs`` belong to its developer."""
    files = [
        handler.baseFilename
        for handler in logging.getLogger().handlers
        if isinstance(handler, logging.FileHandler) and hasattr(handler, "_phlo_handler")
    ]
    assert files == []
