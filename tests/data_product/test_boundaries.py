"""Boundary checks: the neutral data product core never imports a provider.

Also pins the capability families so evidence sources and durable state stores
are registered provider-free through the capability registry.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

from phlo.capabilities.registry import CAPABILITY_FAMILIES
from phlo.capabilities.specs import (
    DataProductEvidenceSourceSpec,
    DataProductStateStoreSpec,
)

DATA_PRODUCT_CORE = Path(__file__).resolve().parents[2] / "src/phlo/data_product"


def _imports(module: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(module):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module)
    return names


def _offending_imports(module: ast.Module) -> set[str]:
    """Return imports that reach outside the stdlib and the data product core."""
    offenders: set[str] = set()
    for name in _imports(module):
        if name == "phlo.data_product" or name.startswith("phlo.data_product."):
            continue
        if name.split(".")[0] in sys.stdlib_module_names:
            continue
        offenders.add(name)
    return offenders


def test_data_product_core_imports_only_stdlib_and_itself() -> None:
    paths = sorted(DATA_PRODUCT_CORE.rglob("*.py"))
    assert paths, f"no data product core modules found under {DATA_PRODUCT_CORE}"
    for path in paths:
        offenders = _offending_imports(ast.parse(path.read_text(encoding="utf-8")))
        assert not offenders, f"{path} imports non-neutral modules: {sorted(offenders)}"


@pytest.mark.parametrize(
    "family,spec_type,provider_method",
    [
        (
            "data_product_evidence",
            DataProductEvidenceSourceSpec,
            "get_data_product_evidence_sources",
        ),
        ("data_product_state_store", DataProductStateStoreSpec, "get_data_product_state_stores"),
    ],
)
def test_data_product_capability_families_are_registered_provider_free(
    family: str, spec_type: type, provider_method: str
) -> None:
    definition = CAPABILITY_FAMILIES[family]
    assert definition.spec_type is spec_type
    assert definition.provider_method == provider_method


def test_data_product_state_store_namespace_is_project_scoped() -> None:
    from phlo.data_product import state_store_namespace

    namespace = state_store_namespace("/projects/demo")
    assert namespace.startswith("observatory.data_product_review.")
    assert namespace == state_store_namespace("/projects/demo")
    assert namespace != state_store_namespace("/projects/other")
