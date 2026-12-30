"""A query made a model of the project's phlo-transform workspace."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from phlo.capabilities.model_promotion import (
    ModelPromotion,
    ModelPromotionConflict,
    ModelPromotionInvalid,
)

from phlo_transform.query_models import QueryModels

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def project(tmp_path: Path) -> Path:
    (tmp_path / "transforms/silver").mkdir(parents=True)
    (tmp_path / "phlo.toml").write_text("")
    (tmp_path / "transforms/silver/orders.sql").write_text("select 1 as id")
    return tmp_path


def _plan(project: Path, model: str = "late_orders", sql: str = "select 1 as n"):
    return QueryModels().plan(
        project, origin="a query", sql=sql, model=model, catalog="lake", dialect="trino"
    )


def test_a_query_becomes_a_model_that_reads_others_and_its_description(project: Path) -> None:
    assert isinstance(QueryModels(), ModelPromotion)

    file, words = _plan(project, sql="select id from lake.silver.orders o")

    assert file.path == "domains/shared/transform/queries/late_orders.sql"
    assert file.exists is False
    assert "Made from a query." in file.content
    assert "silver.orders AS o" in file.content
    assert "lake." not in file.content
    assert words.path == "descriptions/queries.late_orders.yml"
    assert "description: Made from a query." in words.content


@pytest.mark.parametrize(
    ("model", "sql", "refused"),
    [
        ("orders", "select 1", ModelPromotionConflict),
        ("Late", "select 1", ModelPromotionInvalid),
        ("late", "drop table silver.orders", ModelPromotionInvalid),
        ("late", "select * from other.silver.orders", ModelPromotionInvalid),
        ("late", "select from from", ModelPromotionInvalid),
    ],
)
def test_what_cannot_become_a_model_is_refused(project: Path, model, sql, refused) -> None:
    with pytest.raises(refused):
        _plan(project, model, sql)


def test_a_project_without_a_workspace_is_told_so(tmp_path: Path) -> None:
    with pytest.raises(ModelPromotionInvalid, match="no phlo-transform workspace"):
        _plan(tmp_path)
