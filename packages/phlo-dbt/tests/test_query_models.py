"""A query made a model of the project's dbt project."""

from __future__ import annotations

from pathlib import Path

import pytest
from phlo.capabilities.model_promotion import (
    ModelPromotion,
    ModelPromotionConflict,
    ModelPromotionInvalid,
)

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
    assert "gold.registry AS r" in sql.content
    assert "lake." not in sql.content
    assert description.path.endswith("trial_modalities.yml")
    assert "market/trials.ipynb" in description.content
    assert (
        "description: What each trial tests\n"
        in _plan(project, about="What each trial tests")[1].content
    )

    (project / NEW_MODELS).mkdir()
    (project / sql.path).write_text(sql.content)
    assert all(item.exists == item.path.endswith(".sql") for item in _plan(project))


def test_refusals(project: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    with pytest.raises(ModelPromotionConflict):
        _plan(project, model="stg_trials")
    with pytest.raises(ModelPromotionInvalid, match="lowercase"):
        _plan(project, model="Bad")
    with pytest.raises(ModelPromotionInvalid, match="catalog outside"):
        _plan(project, sql="SELECT * FROM other.silver.t")
    with pytest.raises(ModelPromotionInvalid, match="read-only query"):
        _plan(project, sql="DELETE FROM lake.silver.t")
    with pytest.raises(ModelPromotionInvalid, match="no dbt project"):
        _plan(tmp_path_factory.mktemp("empty"))
