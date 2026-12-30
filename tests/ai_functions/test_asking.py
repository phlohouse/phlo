"""Asking the model about texts: once each, within what the project allows, and on the record."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import duckdb
import pytest
import yaml

from phlo.ai_functions.answers import AnswerStore
from phlo.ai_functions.statements import Asker, Stopped, with_answers, without_asking
from phlo.asks import AskStore, month_start
from phlo.capabilities import clear_capabilities, register_capability
from phlo.capabilities.model_providers import (
    ModelAnswer,
    ModelEndpoint,
    ModelQuestion,
    ModelTurn,
    ModelUnavailable,
    OnWords,
)
from phlo.capabilities.read_only_query import ReadOnlyQueryInvalid, ReadOnlyQueryRejected
from phlo.capabilities.specs import ModelProviderSpec

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

CLASSIFY = "SELECT id, ai_classify(body, ['Late', 'Broken']) AS topic FROM reviews ORDER BY id"


@dataclass
class Model:
    """Says "late" for a text with that word in it, and what a test puts in ``says`` otherwise."""

    title: str = "Stand-in"
    address: str | None = None
    needs_key: bool = False
    says: dict[str, str | Exception] = field(default_factory=dict)
    asked: list[ModelQuestion] = field(default_factory=list)

    async def models(self, endpoint: ModelEndpoint) -> list[str]:
        return []

    async def ask(
        self, endpoint: ModelEndpoint, question: ModelQuestion, on_text: OnWords
    ) -> ModelAnswer:
        self.asked.append(question)
        text = question.turns[0].text
        await asyncio.sleep(0)
        said = self.says.get(text)
        if isinstance(said, Exception):
            raise said
        if said is None:
            said = json.dumps({"answer": "late" if "late" in text else "Broken"})
        return ModelAnswer(ModelTurn("model", said), read=90, wrote=10)

    @property
    def texts(self) -> list[str]:
        return sorted(question.turns[0].text for question in self.asked)


@dataclass
class Shop:
    root: Path
    model: Model
    lake: duckdb.DuckDBPyConnection

    def settings(self, **more: Any) -> None:
        settings = {"enabled": True, "address": "http://model/v1", "model": "small"} | more
        (self.root / "phlo.yaml").write_text(yaml.safe_dump({"name": "s", "assistant": settings}))

    async def fetch(self, sql: str, limit: int) -> dict[str, Any]:
        cursor = self.lake.execute(sql)
        names = [column[0] for column in cursor.description]
        rows = [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]
        return {"rows": rows[:limit], "has_more": len(rows) > limit}

    def run(self, sql: str = CLASSIFY, **more: Any) -> tuple[list[tuple[Any, ...]], str | None]:
        done = asyncio.run(
            with_answers(
                sql,
                dialect="duckdb",
                fetch=self.fetch,
                root=self.root,
                asker=Asker("ann", "dev", "analyst"),
                **more,
            )
        )
        return self.lake.execute(done.sql).fetchall(), done.warning

    @property
    def record(self) -> AskStore:
        return AskStore(self.root)


@pytest.fixture
def shop(tmp_path: Path) -> Iterator[Shop]:
    lake = duckdb.connect()
    lake.execute(
        "CREATE TABLE reviews AS SELECT * FROM (VALUES (1, 'came late'), (2, 'cup in pieces'), "
        "(3, 'came late'), (4, NULL)) AS t(id, body)"
    )
    model = Model()
    clear_capabilities("model_provider")
    register_capability("model_provider", ModelProviderSpec(name="own", provider=model))
    hosted = Model("Hosted", "https://hosted/v1")
    register_capability("model_provider", ModelProviderSpec(name="hosted", provider=hosted))
    shop = Shop(tmp_path, model, lake)
    shop.settings()
    yield shop
    clear_capabilities("model_provider")


def test_a_rerun_only_asks_about_new_texts(shop):
    rows = [(1, "Late"), (2, "Broken"), (3, "Late"), (4, None)]
    assert shop.run() == (rows, None)
    assert shop.model.texts == ["came late", "cup in pieces"]

    shop.lake.execute("INSERT INTO reviews VALUES (5, 'late again')")
    shop.model.asked.clear()
    assert shop.run() == ([*rows, (5, "Late")], None)
    assert shop.model.texts == ["late again"]


def test_other_groups_or_another_model_are_another_question(shop):
    shop.run()
    shop.model.asked.clear()
    shop.settings(model="large")
    shop.run()
    assert len(shop.model.asked) == 2


def test_the_model_only_gets_the_text_the_question_and_the_shape(shop):
    shop.run("SELECT ai_filter(body, 'Is it about a cup?') AS cup FROM reviews WHERE id = 99")
    assert shop.model.asked == []
    shop.model.says = {"cup in pieces": '{"answer": "Yes"}'}
    rows, _ = shop.run("SELECT ai_filter(body, 'Is it about a cup?') FROM reviews WHERE id = 2")
    assert rows == [(True,)]
    (question,) = shop.model.asked
    assert question.turns == [ModelTurn("person", "cup in pieces")]
    assert "Is it about a cup?" in question.task
    assert question.shape is not None
    assert question.shape["properties"] == {"answer": {"type": "string", "enum": ["yes", "no"]}}


def test_extract_can_find_nothing_and_that_is_kept(shop):
    sql = "SELECT id, ai_extract(body, 'the thing') AS thing FROM reviews WHERE id < 3 ORDER BY id"
    shop.model.says = {"came late": '{"answer": "None"}', "cup in pieces": '{"answer": " cup "}'}
    assert shop.run(sql) == ([(1, None), (2, "cup")], None)
    shop.model.asked.clear()
    assert shop.run(sql) == ([(1, None), (2, "cup")], None)
    assert shop.model.asked == []


def test_complete_gives_the_words_as_they_are(shop):
    shop.model.says = {"Say hi": " Hi.\nThere 'you' are \n"}
    assert shop.run("SELECT ai_complete('Say hi') AS x") == ([("Hi.\nThere 'you' are",)], None)


def test_an_answer_that_cannot_be_read_is_null_with_a_warning_and_asked_again(shop):
    shop.model.says = {"cup in pieces": '{"answer": "Lost"}'}
    rows, warning = shop.run()
    assert rows == [(1, "Late"), (2, None), (3, "Late"), (4, None)]
    assert warning is not None and warning.startswith("1 text has no answer, and NULL instead.")
    shop.model.says.clear()
    shop.model.asked.clear()
    assert shop.run()[1] is None
    assert shop.model.texts == ["cup in pieces"]


def test_the_only_new_text_can_be_unreadable_without_stopping_the_query(shop):
    shop.run()
    shop.lake.execute("INSERT INTO reviews VALUES (9, 'gibberish')")
    shop.model.says = {"gibberish": "sorry"}
    rows, warning = shop.run()
    assert rows[-1] == (9, None) and rows[0] == (1, "Late")
    assert warning is not None and warning.startswith("1 text has no answer, and NULL instead.")


def test_a_model_that_is_gone_stops_the_query_and_keeps_what_there_is(shop):
    shop.lake.execute("INSERT INTO reviews SELECT i, 'cup ' || i FROM range(10, 40) AS r(i)")
    shop.model.says = {f"cup {i}": ModelUnavailable("Nothing answers.") for i in range(10, 40)}
    with pytest.raises(ReadOnlyQueryRejected, match="did not answer. Nothing answers."):
        shop.run()
    assert len(shop.model.asked) < 12
    (ask,) = shop.record.recent("dev", 5)
    assert (ask.state, ask.why) == ("failed", "Nothing answers.")


def test_a_model_that_never_answers_well_is_not_asked_about_everything(shop):
    shop.lake.execute("INSERT INTO reviews SELECT i, 'text ' || i FROM range(10, 110) t(i)")
    shop.model.says = {f"text {i}": "Hm, hard to say." for i in range(10, 110)}
    with pytest.raises(ReadOnlyQueryRejected, match="could not be read"):
        shop.run()
    assert len(shop.model.asked) < 20


def test_too_many_new_texts_are_refused_before_anything_is_asked(shop):
    shop.settings(most_texts=1)
    with pytest.raises(ReadOnlyQueryInvalid, match="about 2 new texts"):
        shop.run()
    assert shop.model.asked == []
    shop.run(f"{CLASSIFY} LIMIT 1")
    # The one that is known does not count.
    assert shop.run()[1] is None


def test_a_hosted_model_gets_no_texts_until_the_project_allows_it(shop):
    shop.settings(provider="hosted")
    with pytest.raises(ReadOnlyQueryInvalid, match="would send the texts of your rows to Hosted"):
        shop.run()
    shop.settings(provider="hosted", send_texts=True)
    assert shop.run()[1] is None


def test_the_functions_are_off_with_the_assistant(shop):
    shop.settings(enabled=False)
    with pytest.raises(ReadOnlyQueryInvalid, match="ai_classify needs a model. Ask phlo is off"):
        shop.run()


def test_the_monthly_limit_counts_them_and_stops_them(shop):
    shop.settings(monthly_limit=100)
    shop.lake.execute("INSERT INTO reviews SELECT i, 'cup ' || i FROM range(10, 40) AS r(i)")
    with pytest.raises(ReadOnlyQueryInvalid, match="limit for the model is used up"):
        shop.run()
    # Those that were on their way when the limit was reached still count.
    assert 1 <= len(shop.model.asked) <= 8
    used = shop.record.used_since(month_start(datetime.now(UTC)))
    assert used.tokens >= 100


def test_it_is_on_the_record_who_had_what_read(shop):
    shop.run()
    (ask,) = shop.record.recent("dev", 5)
    assert (ask.person, ask.role, ask.kind, ask.state) == ("ann", "analyst", "function", "done")
    assert ask.given == {"text": "ai_classify for 2 different texts", "sql": CLASSIFY}
    assert (ask.read, ask.wrote) == (180, 20)
    (sent,) = ask.sent
    assert sorted(turn["text"] for turn in sent["turns"]) == ["came late", "cup in pieces"]


def test_it_can_be_stopped_and_goes_on_from_there(shop):
    shop.lake.execute("INSERT INTO reviews SELECT i, 'cup ' || i FROM range(10, 40) AS r(i)")
    with pytest.raises(Stopped):
        shop.run(should_cancel=lambda: True, on_progress=lambda words: None)
    (ask,) = shop.record.recent("dev", 5)
    assert ask.state == "stopped"


def test_it_says_how_far_it_is(shop):
    told: list[str] = []
    shop.run(on_progress=told.append)
    assert told[-1] == "The model has read 2 of 2 texts"


def test_a_look_at_the_plan_asks_nothing_and_says_how_many_are_new(shop):
    def look(sql: str) -> str | None:
        done = asyncio.run(without_asking(sql, dialect="duckdb", fetch=shop.fetch, root=shop.root))
        shop.lake.execute(done.sql)
        return done.warning

    assert look(CLASSIFY) == "To run this, phlo asks the model about 2 new texts."
    both = "SELECT ai_complete(body) FROM reviews WHERE ai_filter(body, 'Late?')"
    assert look(both) == "To run this, phlo asks the model about at least 2 new texts."
    assert shop.model.asked == []
    shop.run()
    assert look(CLASSIFY) == "To run this, phlo asks the model about 0 new texts."


def test_answers_that_nothing_uses_are_deleted_and_texts_are_never_kept(shop, monkeypatch):
    shop.run()
    folder = shop.root / ".phlo" / "state" / "assistant"
    assert b"cup in pieces" not in (folder / "answers.sqlite").read_bytes()
    assert (folder / "answers.sqlite").stat().st_mode & 0o777 == 0o600

    later = (datetime.now(UTC) + timedelta(days=100)).date().isoformat()
    question = '["ai_classify", "Late", "Broken"]'
    kept = AnswerStore(shop.root, model="own\nsmall", question=question)
    assert len(kept.find(["came late", "cup in pieces"])) == 2
    monkeypatch.setattr("phlo.ai_functions.answers._today", lambda: later)
    assert kept.find(["came late"]) == {"came late": "Late"}
    monkeypatch.undo()
    kept.tidy(-1)
    assert kept.find(["came late", "cup in pieces"]) == {"came late": "Late"}
