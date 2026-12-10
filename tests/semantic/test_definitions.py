"""Definitions load from semantic/*.yml and are cross-checked before use."""

from __future__ import annotations

from pathlib import Path

import pytest

from phlo.semantic import (
    SemanticDefinitionError,
    load_semantic_layer,
    project_semantic_layer,
)


def _project(tmp_path: Path, text: str) -> Path:
    (tmp_path / "semantic").mkdir(exist_ok=True)
    (tmp_path / "semantic" / "layer.yml").write_text(text)
    return tmp_path


def test_a_project_without_semantic_folder_has_no_layer(tmp_path: Path) -> None:
    assert load_semantic_layer(tmp_path) is None
    assert project_semantic_layer(tmp_path) is None


def test_dbt_shaped_definitions_load(shop) -> None:
    assert [model.name for model in shop.models] == ["orders", "customers", "refunds"]
    revenue = shop.metric("revenue")
    assert revenue is not None and revenue.measure is not None
    assert revenue.measure.name == "order_total"
    ordered_at = shop.model("orders").dimension("ordered_at")
    assert ordered_at is not None and ordered_at.time_granularity == "day"
    assert shop.sources == ("semantic/shop.yml",)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (
            "semantic_models:\n  - {name: a, model: \"ref('a')\"}\n",
            "table: schema.table",
        ),
        (
            "metrics:\n  - {name: m, type: simple, measure: nothing}\n",
            "unknown measure 'nothing'",
        ),
        (
            "metrics:\n  - {name: m, type: cumulative, measure: x}\n",
            "cumulative metrics are not supported",
        ),
        (
            "semantic_models:\n  - name: a\n    table: s.a\n    measures: [{name: x, agg: sum}]\n"
            "metrics:\n  - {name: p, type: derived, expr: q + 1}\n"
            "  - {name: q, type: derived, expr: p + 1}\n",
            "cycle",
        ),
        (
            "semantic_models:\n  - name: a\n    table: s.a\n    dimensions: [{name: x}]\n"
            "    measures: [{name: y, agg: sum}]\n"
            "metrics:\n  - {name: x, type: simple, measure: y}\n",
            "same name as a dimension",
        ),
        (
            "semantic_models:\n  - name: a\n    table: s.a\n    measures: [{name: y, agg: median}]\n",
            "measures.0.agg",
        ),
        ("semantic_models: [\n", "not valid YAML"),
    ],
)
def test_invalid_definitions_name_the_problem(tmp_path: Path, text: str, message: str) -> None:
    with pytest.raises(SemanticDefinitionError, match=message.replace("(", r"\(")):
        load_semantic_layer(_project(tmp_path, text))


def test_project_layer_reloads_when_a_file_changes(shop_project: Path) -> None:
    first = project_semantic_layer(shop_project)
    assert project_semantic_layer(shop_project) is first
    path = shop_project / "semantic" / "shop.yml"
    path.write_text(path.read_text() + "\n# changed\n")
    assert project_semantic_layer(shop_project) is not first
