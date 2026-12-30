"""Definitions load from domains/*/metrics/*.yml and are cross-checked before use."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from phlo.semantic import (
    SemanticDefinitionError,
    load_semantic_layer,
    project_semantic_layer,
)

if TYPE_CHECKING:
    from pathlib import Path


def _project(tmp_path: Path, text: str) -> Path:
    (tmp_path / "domains/shop/metrics").mkdir(parents=True, exist_ok=True)
    (tmp_path / "domains/shop/metrics" / "layer.yml").write_text(text)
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
    assert shop.sources == ("domains/shop/metrics/shop.yml",)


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
        ("semantic_model:\n  - {name: a, table: s.a}\n", "unknown key semantic_model"),
        *(
            (
                "semantic_models:\n  - name: a\n    table: s.a\n"
                f"    dimensions: [{{name: x, expr: {expression!r}}}]\n",
                message,
            )
            for expression, message in (
                ("case when", "a.x is not valid SQL"),
                ("b; drop table c", "a.x is not valid SQL"),
                ("b as c", "a.x is not an expression"),
                ("b) + (c", "a.x is not an expression"),
                ("sum(b)", "an aggregate, a window function"),
                ("row_number() over ()", "an aggregate, a window function"),
                ("b in (select 1)", "or a subquery"),
            )
        ),
        *(
            (
                "semantic_models:\n  - name: a\n    table: s.a\n    measures: [{name: y, agg: sum}]\n"
                f"metrics:\n  - {{name: m, type: simple, measure: y}}\n  - {{name: n, {metric}}}\n",
                message,
            )
            for metric, message in (
                ("type: derived, expr: m, metrics: [nothing]", "unknown metric 'nothing'"),
                (
                    "type: derived, expr: b, metrics: [{name: m, alias: b}, "
                    '{name: m, alias: b, filter: "x = 1"}]',
                    "input 'b' is defined more than once",
                ),
                ("type: derived, expr: sum(m)", "an aggregate, a window function"),
                ("type: simple, measure: y, expr: y * 2", "cannot have expr"),
            )
        ),
    ],
)
def test_invalid_definitions_name_the_problem(tmp_path: Path, text: str, message: str) -> None:
    with pytest.raises(SemanticDefinitionError, match=message.replace("(", r"\(")):
        load_semantic_layer(_project(tmp_path, text))


def test_project_layer_reloads_when_a_file_changes(shop_project: Path) -> None:
    first = project_semantic_layer(shop_project)
    assert project_semantic_layer(shop_project) is first
    path = shop_project / "domains/shop/metrics" / "shop.yml"
    path.write_text(path.read_text() + "\n# changed\n")
    assert project_semantic_layer(shop_project) is not first


def test_expressions_over_one_row_and_dbts_other_keys_are_fine(tmp_path: Path) -> None:
    layer = load_semantic_layer(
        _project(
            tmp_path,
            "version: 2\nmodels: []\nsemantic_models:\n  - name: a\n    table: s.a\n"
            "    dimensions:\n"
            "      - {name: x, type: time, expr: \"ts at time zone 'Europe/London'\"}\n"
            "      - {name: y, expr: \"case when b > 1 then 'big' else 'small' end -- size\"}\n",
        )
    )
    assert layer is not None and len(layer.models[0].dimensions) == 2
