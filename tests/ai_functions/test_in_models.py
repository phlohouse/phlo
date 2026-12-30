"""Answers in the SQL of a model, for the packages that build models."""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING

import duckdb
import pytest
import yaml

from phlo.ai_functions import in_models
from phlo.ai_functions.in_models import ModelTexts, engine_reader
from phlo.capabilities import clear_capabilities, register_capability
from phlo.capabilities.interfaces import QueryRows
from phlo.capabilities.model_providers import ModelAnswer, ModelTurn, ModelUnavailable
from phlo.capabilities.specs import ModelProviderSpec, QueryEngineSpec
from phlo.exceptions import PhloConfigError

if TYPE_CHECKING:
    from pathlib import Path

WRITTEN = "SELECT id, ai_classify(body, ['late', 'broken']) AS topic FROM silver.reviews"
COMPILED = WRITTEN.replace("silver.reviews", "main.reviews_v2")


class _Model:
    title = "Stand-in"
    address = None
    needs_key = False

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.gone = False

    async def models(self, _endpoint):
        return []

    async def ask(self, _endpoint, question, _on_text):
        self.asked.append(question.turns[0].text)
        if self.gone:
            raise ModelUnavailable("Nothing answers.")
        topic = "late" if "late" in question.turns[0].text else "broken"
        return ModelAnswer(ModelTurn("model", json.dumps({"answer": topic})), read=9, wrote=1)


@pytest.fixture
def model(tmp_path: Path):
    clear_capabilities("model_provider")
    found = _Model()
    register_capability("model_provider", ModelProviderSpec("standin", found))
    settings = {"enabled": True, "provider": "standin", "model": "m", "address": "http://localhost"}
    (tmp_path / "phlo.yaml").write_text(yaml.safe_dump({"name": "t", "assistant": settings}))
    yield found
    clear_capabilities("model_provider")


@pytest.fixture
def lake():
    lake = duckdb.connect()
    lake.execute(
        "CREATE TABLE reviews_v2 AS SELECT * FROM "
        "(VALUES (1, 'came late'), (2, 'in pieces'), (3, 'came late')) t(id, body)"
    )
    return lake


def _reads(lake):
    def read(sql: str, _dialect: str):
        found = lake.execute(sql)
        return [column[0] for column in found.description], found.fetchall()

    return read


def test_the_models_own_sql_gets_the_answers_that_its_real_tables_gave(tmp_path, model, lake):
    said: list[str] = []
    texts = ModelTexts(tmp_path, _reads(lake), say=said.append)

    sql = texts.answered("gold.topics", COMPILED, WRITTEN, dialect="duckdb")

    assert "silver.reviews" in sql
    assert "reviews_v2" not in sql
    rows = lake.execute(sql.replace("silver.reviews", "reviews_v2")).fetchall()
    assert sorted(rows) == [(1, "late"), (2, "broken"), (3, "late")]
    assert sorted(model.asked) == ["came late", "in pieces"]
    assert said[0] == "gold.topics: The model has read 0 of 2 texts"
    # The same answers make the same SQL, so an engine that compares it has nothing to do.
    assert texts.answered("gold.topics", COMPILED, WRITTEN, dialect="duckdb") == sql
    assert len(model.asked) == 2


def test_a_plan_counts_and_does_not_ask(tmp_path, model, lake):
    said: list[str] = []
    texts = ModelTexts(tmp_path, _reads(lake), ask=False, say=said.append)
    texts.answered("gold.topics", COMPILED, WRITTEN, dialect="duckdb")
    assert said == ["gold.topics: To run this, phlo asks the model about 2 new texts."]
    assert model.asked == []


def test_a_model_without_its_answers_is_not_built(tmp_path, model, lake):
    model.gone = True
    with pytest.raises(PhloConfigError, match="gold.topics was not built"):
        ModelTexts(tmp_path, _reads(lake)).answered("gold.topics", COMPILED, dialect="duckdb")


def test_what_the_engine_says_is_passed_on(tmp_path, model, lake):
    lake.execute("DROP TABLE reviews_v2")
    with pytest.raises(PhloConfigError, match="could not read its texts.*reviews_v2"):
        ModelTexts(tmp_path, _reads(lake)).answered("gold.topics", COMPILED, dialect="duckdb")


def test_it_also_works_where_an_event_loop_runs(tmp_path, model, lake):
    texts = ModelTexts(tmp_path, _reads(lake.cursor()))

    async def build() -> str:
        return texts.answered("gold.topics", COMPILED, dialect="duckdb")

    assert "phlo_answers_1" in asyncio.run(build())


class _Engine:
    def __init__(self, ref: str = "main") -> None:
        self.ref = ref
        self.ran: list[str] = []

    def query(self, sql: str) -> QueryRows:
        self.ran.append(sql)
        return QueryRows(columns=["x"], column_types=["varchar"], rows=[(self.ref,)])

    def is_nan(self, expression: str) -> str:
        return f"isnan({expression})"

    def for_ref(self, ref: str) -> _Engine:
        return _Engine(ref)


class _WithCopies(_Engine):
    def provision_ref_query_catalog(self, ref: str) -> str:
        return f"copy_{ref}"

    def drop_ref_query_catalog(self, ref: str) -> None:
        """Part of the catalogue protocol."""


@pytest.fixture
def _no_engine_left():
    yield
    clear_capabilities("query_engine")


def _use(engine: object) -> None:
    clear_capabilities("query_engine")
    register_capability("query_engine", QueryEngineSpec("e", engine))


@pytest.mark.usefixtures("_no_engine_left")
def test_a_run_on_a_private_copy_reads_the_copy(monkeypatch):
    monkeypatch.setattr(in_models, "is_owned_ref", lambda ref: ref.startswith("try-"))
    engine = _WithCopies()
    _use(engine)
    engine_reader(ref="try-1")("SELECT x FROM gold.a JOIN other.gold.b USING (x)", "trino")
    assert engine.ran == [
        'SELECT x FROM "copy_try-1".gold.a JOIN other.gold.b USING (x)',
    ]

    _use(_Engine())
    with pytest.raises(PhloConfigError, match="cannot read the private copy"):
        engine_reader(ref="try-1")


@pytest.mark.usefixtures("_no_engine_left")
def test_an_environment_is_read_at_its_own_ref():
    _use(_Engine())
    assert engine_reader(ref="staging")("SELECT 1 AS x", "trino") == (["x"], [("staging",)])
    clear_capabilities("query_engine")
    with pytest.raises(PhloConfigError, match="need a query engine"):
        engine_reader()
