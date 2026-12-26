"""What a dbt model and its columns are, written where dbt docs read it."""

from pathlib import Path

import pytest
import yaml
from phlo.description_files import WordsFor

from phlo_dbt.descriptions import plan_descriptions

SCHEMA = """\
version: 2
models:
  - name: orders
    description: Old.
    columns:
      - name: id
        tests: [unique]  # one row per order
  - name: customers
"""


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    models = tmp_path / "dbt/models"
    models.mkdir(parents=True)
    (models / "orders.sql").write_text("select 1 as id")
    return models


def _words(**more: object) -> WordsFor:
    return WordsFor("marts.orders", "orders", "dbt/models/orders.sql", **more)  # ty: ignore[invalid-argument-type]  # reason: a shorthand for the tests


def test_words_go_in_the_file_that_has_the_model(folder: Path) -> None:
    (folder / "schema.yml").write_text(SCHEMA)
    said = _words(description="One row per order.", columns={"ID": "Its number.", "city": "Where."})
    planned = plan_descriptions(folder.parents[1], [folder], said)
    assert planned is not None
    (file,) = planned
    assert file.path == "dbt/models/schema.yml"
    assert (
        file.content
        == """\
version: 2
models:
  - name: orders
    description: One row per order.
    columns:
      - name: id
        description: Its number.
        tests: [unique]  # one row per order
      - name: city
        description: Where.
  - name: customers
"""
    )


def test_a_model_without_a_file_gets_one(folder: Path) -> None:
    planned = plan_descriptions(folder.parents[1], [folder], _words(columns={"id": "Its number."}))
    assert planned is not None
    assert planned[0].path == "dbt/models/orders.yml"
    assert "description: Its number." in planned[0].content


def test_a_model_of_another_tool_is_not_dbts(folder: Path) -> None:
    other = WordsFor("gold.a", "a", "transforms/a.sql", description="A.")
    assert plan_descriptions(folder.parents[1], [folder], other) is None


def test_words_about_a_version_go_to_that_version(folder: Path) -> None:
    (folder / "orders.sql").rename(folder / "orders_v2.sql")
    (folder / "schema.yml").write_text(
        "version: 2\nmodels:\n  - name: orders\n    description: Orders.\n"
        "    columns: [{name: id, description: Its number.}]\n"
        "    versions:\n      - v: 1\n      - v: 2\n        description: Old words.\n"
    )
    said = WordsFor(
        "marts.orders_v2",
        "orders_v2",
        "dbt/models/orders_v2.sql",
        description="New words.",
        columns={"id": "Its new number."},
    )

    planned = plan_descriptions(folder.parents[1], [folder], said)

    assert planned is not None
    assert planned[0].path == "dbt/models/schema.yml"
    (orders,) = yaml.safe_load(planned[0].content)["models"]
    assert orders["description"] == "Orders."
    assert orders["columns"] == [{"name": "id", "description": "Its number."}]
    assert orders["versions"] == [
        {"v": 1},
        {
            "v": 2,
            "description": "New words.",
            "columns": [{"name": "id", "description": "Its new number."}],
        },
    ]
