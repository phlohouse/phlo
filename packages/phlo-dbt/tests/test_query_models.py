"""A query made a model of the project's dbt project."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from phlo.capabilities.model_promotion import (
    ModelPromotion,
    ModelPromotionConflict,
    ModelPromotionInvalid,
)
from phlo.yaml_reader import load_yaml

from phlo_dbt.plugin import DbtTransformationProvider
from phlo_dbt.query_models import NEW_MODELS, DbtModelPromotion

SQL = (
    "SELECT t.modality, count(*) AS n FROM lake.silver.stg_trials AS t "
    "JOIN lake.bronze.orders o ON o.id = t.id JOIN gold.registry r ON r.id = t.id GROUP BY 1"
)


def _plan(project: Path, model: str = "trial_modalities", sql: str = SQL, about: str = ""):
    return DbtModelPromotion().plan(
        project,
        origin="notebook market/trials.ipynb, cell q1",
        sql=sql,
        model=model,
        catalog="lake",
        dialect="trino",
        about=about,
    )


@pytest.fixture
def project(tmp_path: Path) -> Path:
    dbt = tmp_path / "workflows/transforms/dbt"
    (dbt / "models/sources").mkdir(parents=True)
    (dbt / "dbt_project.yml").write_text("name: demo\n")
    (dbt / "models/stg_trials.sql").write_text("select 1")
    (dbt / "models/sources/raw.yml").write_text(
        "version: 2\nsources:\n  - name: raw\n    schema: bronze\n    tables:\n      - name: orders\n"
    )
    return tmp_path


def test_the_dbt_provider_offers_promotion() -> None:
    promotion = DbtTransformationProvider().get_model_promotion()
    assert isinstance(promotion, ModelPromotion)
    assert promotion.label == "dbt"


def test_tables_become_refs_and_sources_with_lineage(project: Path) -> None:
    sql, description = _plan(project)
    assert sql.path == f"{NEW_MODELS}/trial_modalities.sql"
    assert "{{ ref('stg_trials') }} AS t" in sql.content
    assert "{{ source('raw', 'orders') }} AS o" in sql.content
    assert "{{ source('trial_modalities_gold', 'registry') }} AS r" in sql.content
    assert "lake." not in sql.content
    assert description.path.endswith("trial_modalities.yml")
    assert "market/trials.ipynb" in description.content
    assert load_yaml(description.content)["sources"] == [
        {"name": "trial_modalities_gold", "schema": "gold", "tables": [{"name": "registry"}]}
    ]
    assert (
        "description: What each trial tests\n"
        in _plan(project, about="What each trial tests")[1].content
    )

    (project / NEW_MODELS).mkdir()
    (project / sql.path).write_text(sql.content)
    assert all(item.exists == item.path.endswith(".sql") for item in _plan(project))


def test_refusals(project: Path) -> None:
    with pytest.raises(ModelPromotionConflict):
        _plan(project, model="stg_trials")
    with pytest.raises(ModelPromotionInvalid, match="lowercase"):
        _plan(project, model="Bad")
    with pytest.raises(ModelPromotionInvalid, match="catalog outside"):
        _plan(project, sql="SELECT * FROM other.silver.t")
    with pytest.raises(ModelPromotionInvalid, match="read-only query"):
        _plan(project, sql="DELETE FROM lake.silver.t")


def test_the_first_model_starts_a_dbt_project(tmp_path: Path) -> None:
    (tmp_path / "phlo.yaml").write_text("name: my-lake\n")
    provider = DbtTransformationProvider()
    paths = [file.path for file in _plan(tmp_path)]
    assert provider.get_model_folders(tmp_path) == [tmp_path / "workflows/transforms/dbt/models"]
    assert not (tmp_path / "workflows").exists()

    provider.before_models(tmp_path, ["transforms/gold/other.sql"])
    assert not (tmp_path / "workflows").exists()
    provider.before_models(tmp_path, paths)
    made = tmp_path / "workflows/transforms/dbt/dbt_project.yml"
    assert "name: my_lake" in made.read_text()
    assert (made.parent / "models").is_dir()

    made.write_text("name: mine\n")
    provider.before_models(tmp_path, paths)
    assert made.read_text() == "name: mine\n"


def test_a_dbt_project_in_another_place_gets_no_second_one_beside_it(tmp_path: Path) -> None:
    other = tmp_path / "workflows/shop/transforms/dbt"
    other.mkdir(parents=True)
    (other / "dbt_project.yml").write_text("name: shop\n")
    with pytest.raises(ModelPromotionInvalid, match="workflows/shop/transforms/dbt"):
        _plan(tmp_path)


def test_only_tables_of_the_lakehouse_become_refs(project: Path) -> None:
    (project / "workflows/transforms/dbt/models/orders.sql").write_text("select 1")

    def body(sql: str) -> str:
        return " ".join(_plan(project, sql=sql)[0].content.split("\n\n", 1)[1].split())

    # A WITH has the name of a model, and reads a source of the same name.
    assert body("WITH orders AS (SELECT * FROM bronze.orders) SELECT * FROM orders") == (
        "WITH orders AS ( SELECT * FROM {{ source('raw', 'orders') }} ) SELECT * FROM orders"
    )
    assert "FROM {{ ref('orders') }} )" in body(
        "WITH orders AS (SELECT * FROM orders) SELECT * FROM orders"
    )
    assert body('SELECT * FROM lake.gold."My table"').endswith(
        "FROM {{ source('trial_modalities_gold', 'My table') }}"
    )
    assert body("SELECT * FROM information_schema.tables").endswith(
        "FROM information_schema.tables"
    )


def test_a_source_that_another_new_model_brought_is_not_leaned_on(project: Path) -> None:
    (project / NEW_MODELS).mkdir()
    for file in _plan(project, model="first", sql="SELECT * FROM gold.registry"):
        (project / file.path).write_text(file.content)
    second, _ = _plan(project, model="second", sql="SELECT * FROM gold.registry")
    assert "source('second_gold', 'registry')" in second.content


def test_braces_in_a_query_are_no_template_of_dbt(project: Path) -> None:
    from jinja2 import Template

    sql = "SELECT * FROM gold.t WHERE note LIKE '%{{ env_var(1) }}%' OR note LIKE '{%{#'"
    content = _plan(project, sql=sql)[0].content.split("\n\n", 1)[1]
    assert "'%{{ env_var(1) }}%'" in Template(content).render(source=lambda *_: "t")
    assert "'{%{#'" in Template(content).render(source=lambda *_: "t")


def test_only_what_dbt_builds_becomes_a_ref(project: Path) -> None:
    dbt = project / "workflows/transforms/dbt"
    for name in ("orders", "dim_v2", "sales"):
        (dbt / f"models/{name}.sql").write_text("select 1")

    def node(name: str, table: str, file: str, **more: object) -> dict:
        return {
            "resource_type": "model",
            "name": name,
            "schema": "gold",
            "alias": table,
            "relation_name": f"lake.gold.{table}",
            "original_file_path": f"models/{file}.sql",
            **more,
        }

    nodes = [
        node("orders", "orders", "orders"),
        node("dim", "dim_v2", "dim_v2", version=2),
        node("sales", "renamed", "sales"),
    ]
    (dbt / "target").mkdir()
    (dbt / "target/manifest.json").write_text(
        json.dumps({"nodes": {str(index): item for index, item in enumerate(nodes)}})
    )

    def model(sql: str) -> str:
        body = _plan(project, sql=sql)[0].content.split("\n\n", 1)[1]
        return " ".join(body.split())

    assert model("SELECT * FROM gold.orders") == "SELECT * FROM {{ ref('orders') }}"
    assert model("SELECT * FROM gold.dim_v2") == "SELECT * FROM {{ ref('dim', v=2) }}"
    assert model("SELECT * FROM gold.renamed") == "SELECT * FROM {{ ref('sales') }}"
    # Tables called like a model, that are not it.
    assert (
        model("SELECT * FROM raw.orders")
        == "SELECT * FROM {{ source('trial_modalities_raw', 'orders') }}"
    )
    assert model("SELECT * FROM bronze.orders") == "SELECT * FROM {{ source('raw', 'orders') }}"
    assert (
        model("WITH orders AS (SELECT 1 AS id) SELECT * FROM orders")
        == "WITH orders AS ( SELECT 1 AS id ) SELECT * FROM orders"
    )
