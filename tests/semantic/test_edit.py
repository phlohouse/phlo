"""Change semantic files the way a person would."""

from pathlib import Path

import pytest

from phlo.semantic.definitions import Dimension, Measure, Metric, load_semantic_layer
from phlo.semantic.edit import NewMetrics, Words, plan_metrics, plan_words
from phlo.semantic.errors import SemanticDefinitionError

SHOP = """\
# How the shop counts.
semantic_models:
  - name: sales
    table: gold.sales
    dimensions:
      - {name: city, label: City}  # where it was sold
    measures:
      - name: amount
        agg: sum

metrics:
  # What finance uses.
  - name: revenue
    type: simple
    measure: amount
"""


@pytest.fixture
def shop(tmp_path: Path) -> Path:
    (tmp_path / "domains/shop/metrics").mkdir(parents=True, exist_ok=True)
    (tmp_path / "domains/shop/metrics/shop.yml").write_text(SHOP)
    return tmp_path


def _written(root: Path, text: str) -> str:
    (root / "domains/shop/metrics/shop.yml").write_text(text)
    layer = load_semantic_layer(root)
    assert layer is not None
    return text


def test_words_go_beside_what_they_describe(shop: Path) -> None:
    (file,) = plan_words(
        shop,
        [
            Words("model", "sales", "One row per sale."),
            Words("dimension", "city", "Where: the shop's own city", model="sales"),
            Words("measure", "amount", "What was paid.", model="sales"),
            Words("metric", "revenue", "Without returns."),
        ],
    )
    text = _written(shop, file.content)
    # Everything that was there is still there, in its place.
    assert [line for line in text.splitlines() if line in SHOP.splitlines()] == [
        line for line in SHOP.splitlines() if "City}" not in line
    ]
    assert "City, description: 'Where: the shop''s own city'}  # where it was sold" in text
    layer = load_semantic_layer(shop)
    assert layer is not None
    assert layer.metrics[0].description == "Without returns."
    assert layer.models[0].description == "One row per sale."


def test_words_for_something_that_is_not_there(shop: Path) -> None:
    with pytest.raises(SemanticDefinitionError, match="no measure called 'gone'"):
        plan_words(shop, [Words("measure", "gone", "?", model="sales")])


def test_metrics_go_in_the_model_that_reads_the_table(shop: Path) -> None:
    file = plan_metrics(
        shop,
        NewMetrics(
            table="gold.Sales",
            model="ignored",
            dimensions=[Dimension(name="sold_on", type="time")],
            measures=[Measure(name="orders", agg="count_distinct", expr="order_id")],
            metrics=[
                Metric.model_validate(
                    {"name": "orders", "type": "simple", "measure": "orders", "label": "Orders"}
                ),
                Metric.model_validate(
                    {
                        "name": "basket",
                        "type": "ratio",
                        "numerator": "revenue",
                        "denominator": "orders",
                    }
                ),
            ],
        ),
    )
    assert file.path == "domains/shop/metrics/shop.yml"
    text = _written(shop, file.content)
    assert "# What finance uses." in text
    layer = load_semantic_layer(shop)
    assert layer is not None
    assert [metric.name for metric in layer.metrics] == ["revenue", "orders", "basket"]
    assert [measure.name for measure in layer.models[0].measures] == ["amount", "orders"]


def test_a_table_without_a_model_gets_one(tmp_path: Path) -> None:
    file = plan_metrics(
        tmp_path,
        NewMetrics(
            table="gold.stock",
            model="stock",
            description="What is on the shelves.",
            domain="Shop",
            measures=[Measure(name="items", agg="sum", expr="quantity")],
            metrics=[
                Metric.model_validate({"name": "items", "type": "simple", "measure": "items"})
            ],
        ),
    )
    assert file.path == "domains/shop/metrics/stock.yml"
    (tmp_path / "domains/shop/metrics").mkdir(parents=True, exist_ok=True)
    (tmp_path / file.path).write_text(file.content)
    layer = load_semantic_layer(tmp_path)
    assert layer is not None
    assert (layer.models[0].table, layer.metrics[0].name) == ("gold.stock", "items")
