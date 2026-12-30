"""The Python examples in package READMEs import names that exist."""

from __future__ import annotations

import ast
import importlib
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
_BLOCK = re.compile(r"^```python\n(.*?)^```", re.MULTILINE | re.DOTALL)


def _imports() -> list[tuple[str, str, str]]:
    found = []
    for readme in sorted((ROOT / "packages").glob("*/README.md")):
        for block in _BLOCK.findall(readme.read_text()):
            for node in ast.walk(ast.parse(block)):
                if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("phlo"):
                    found += [
                        (readme.parent.name, str(node.module), alias.name) for alias in node.names
                    ]
    return sorted(set(found))


@pytest.mark.parametrize(("package", "module", "name"), _imports())
def test_a_name_that_a_readme_imports_exists(package: str, module: str, name: str) -> None:
    imported = importlib.import_module(module)
    if not hasattr(imported, name):
        importlib.import_module(f"{module}.{name}")
