"""``ai_classify``, ``ai_filter``, ``ai_extract`` and ``ai_complete`` in SQL.

They ask the model of ``assistant:`` in ``phlo.yaml`` about the texts of a query,
once for each different text, on every engine. :func:`with_answers` turns a query
that uses them into one that the engine can run.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import sqlglot

from phlo.ai_functions.answers import AnswerStore
from phlo.ai_functions.asking import Asker, OnProgress, Stopped, TextQuestions
from phlo.ai_functions.calls import Asked, calls_in, mentions_a_function
from phlo.ai_functions.rewrite import MOST_TEXTS, Fetch, put_in_answers
from phlo.assistant import Assistant, AssistantNotReady, ready_assistant
from phlo.capabilities.model_providers import ModelUnavailable
from phlo.capabilities.read_only_query import (
    ReadOnlyQueryBudget,
    ReadOnlyQueryEngine,
    ReadOnlyQueryInvalid,
    ReadOnlyQueryLimitExceeded,
    ReadOnlyQueryRejected,
)

_BUDGET = ReadOnlyQueryBudget(
    rows=MOST_TEXTS,
    response_bytes=32 * 1024 * 1024,
    page_bytes=32 * 1024 * 1024,
    seconds=120,
    admission_wait=10,
)


@dataclass(frozen=True)
class WithAnswers:
    """SQL that the engine can run, and what the person should know about its answers."""

    sql: str
    warning: str | None = None


async def with_answers(
    sql: str,
    *,
    dialect: str,
    fetch: Fetch,
    root: Path,
    asker: Asker,
    should_cancel: Callable[[], bool] | None = None,
    on_progress: OnProgress | None = None,
) -> WithAnswers:
    """``sql`` with an answer for every call of an ``ai_`` function; other SQL stays as it is.

    ``fetch`` runs a query with the rights of the person who asks, so a hidden column stays
    hidden. Raises ``ReadOnlyQueryInvalid`` when it may not or cannot be asked,
    ``ReadOnlyQueryRejected`` when the model does not answer, and :class:`Stopped`.
    """
    if not mentions_a_function(sql):
        return WithAnswers(sql)
    questions: TextQuestions | None = None

    async def answer(asked: Asked, texts: list[str]) -> dict[str, str | None]:
        nonlocal questions
        if questions is None:
            assistant = await asyncio.to_thread(_assistant, root, asked)
            questions = TextQuestions(root, assistant, asker, sql, should_cancel, on_progress)
        return await questions.answer(asked, texts)

    try:
        done = await put_in_answers(sql, dialect=dialect, fetch=fetch, answer=answer)
    except ModelUnavailable as exc:
        raise ReadOnlyQueryRejected(f"The model did not answer. {exc}") from exc
    if questions is None or not questions.unanswered:
        return WithAnswers(done)
    count = questions.unanswered
    return WithAnswers(
        done,
        f"{count:,} {'text has' if count == 1 else 'texts have'} no answer, and NULL instead. "
        f"{questions.why} Run it again to ask about {'it' if count == 1 else 'them'} again.",
    )


async def without_asking(sql: str, *, dialect: str, fetch: Fetch, root: Path) -> WithAnswers:
    """``sql`` with the answers that are kept already, and how many texts are new."""
    if not mentions_a_function(sql):
        return WithAnswers(sql)
    new = 0

    async def answer(asked: Asked, texts: list[str]) -> dict[str, str | None]:
        nonlocal new
        writer = (await asyncio.to_thread(_assistant, root, asked)).writer
        kept = AnswerStore(root, model=f"{writer.name}\n{writer.model}", question=asked.key)
        found = await asyncio.to_thread(kept.find, texts)
        new += len(texts) - len(found)
        return found

    done = await put_in_answers(sql, dialect=dialect, fetch=fetch, answer=answer)
    many = "1 new text" if new == 1 else f"{new:,} new texts"
    # Which rows a second call sees can depend on the answers to the first.
    calls = calls_in(sqlglot.parse_one(sql, read=dialect))
    several = len({(call.asked, call.text) for call in calls}) > 1
    least = "at least " if new and several else ""
    return WithAnswers(done, f"To run this, phlo asks the model about {least}{many}.")


def fetch_with(
    engine: ReadOnlyQueryEngine, scope: str, should_cancel: Callable[[], bool] | None = None
) -> Fetch:
    """Read texts on an engine's read-only path, where the rules on who sees what apply."""

    async def fetch(sql: str, limit: int) -> dict[str, object]:
        try:
            return await engine.run(
                sql, scope=scope, limit=limit, budget=_BUDGET, should_cancel=should_cancel
            )
        except ReadOnlyQueryLimitExceeded as exc:
            raise ReadOnlyQueryInvalid(
                "The texts for the ai_ function are too big together, or took too long to read. "
                "Do a part of the rows at a time."
            ) from exc

    return fetch


def _assistant(root: Path, asked: Asked) -> Assistant:
    try:
        return ready_assistant(root)
    except AssistantNotReady as exc:
        raise ReadOnlyQueryInvalid(f"{asked.function} needs a model. {exc}") from exc


__all__ = [
    "Asker",
    "Fetch",
    "Stopped",
    "WithAnswers",
    "fetch_with",
    "mentions_a_function",
    "with_answers",
    "without_asking",
]
