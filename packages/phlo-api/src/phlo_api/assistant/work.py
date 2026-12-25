"""Runs a question behind the page: starts it, writes down how it went, and lets it be stopped."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime
from typing import Any, Literal

from phlo.assistant import Assistant
from phlo.capabilities.model_providers import ModelTurn, ModelUnavailable
from phlo.config.project import project_timezone

from phlo_api.assistant.asking import Asking, Stopped
from phlo_api.assistant.chat import answer
from phlo_api.assistant.descriptions import describe_metrics, describe_table
from phlo_api.assistant.failures import explain_failure
from phlo_api.assistant.lookups import LookupRefused, Lookups
from phlo_api.assistant.metric_ideas import suggest_metrics
from phlo_api.assistant.model_ideas import suggest_models
from phlo_api.assistant.sql import fix_sql, write_sql
from phlo_api.assistant.store import Ask, AskStore

logger = logging.getLogger(__name__)

AskKind = Literal[
    "descriptions",
    "semantic_descriptions",
    "sql",
    "fix",
    "models",
    "metrics",
    "explain",
    "chat",
    "test",
]
# How much of a chat the model hears again. A small one forgets the rest anyway.
_REMEMBERED = 6
_LONGEST_REMEMBERED = 4000


async def _test(asking: Asking) -> dict[str, Any]:
    """One short question, to see that the model answers."""
    models = {asking.assistant.model, asking.assistant.sql_model}
    for sql in (False, True)[: len(models)]:
        await asking.ask(
            "You are being tried out. Answer with one word.",
            [ModelTurn("person", "Are you there?")],
            sql=sql,
            longest=2000,
        )
    return {}


_JOBS: Mapping[AskKind, Callable[[Asking], Awaitable[dict[str, Any]]]] = {
    "descriptions": describe_table,
    "semantic_descriptions": describe_metrics,
    "sql": write_sql,
    "fix": fix_sql,
    "models": suggest_models,
    "metrics": suggest_metrics,
    "explain": explain_failure,
    "chat": answer,
    "test": _test,
}
# asyncio itself only holds a task weakly.
_at_work: dict[str, asyncio.Task[None]] = {}


def start(
    kind: AskKind,
    given: Mapping[str, Any],
    *,
    ask: str,
    person: str,
    assistant: Assistant,
    lookups: Lookups,
    store: AskStore,
    earlier: list[Ask],
) -> None:
    """Work on a question that is written down already."""
    asking = Asking(
        id=ask,
        assistant=assistant,
        lookups=lookups,
        store=store,
        given=given,
        person=person,
        today=datetime.now(project_timezone()).strftime("%A %d %B %Y"),
        earlier=_remembered(earlier),
    )
    task = asyncio.create_task(_work(kind, asking), name=f"assistant-{ask}")
    _at_work[ask] = task
    task.add_done_callback(lambda _: _at_work.pop(ask, None))


async def _work(kind: AskKind, asking: Asking) -> None:
    store, ask = asking.store, asking.id

    async def end(state: Literal["done", "failed", "stopped"], **last: Any) -> None:
        said = asking.said.strip()
        await asyncio.to_thread(
            store.end,
            ask,
            state,
            said=said,
            shown=asking.shown,
            read=asking.read,
            wrote=asking.wrote,
            **last,
        )

    try:
        await end("done", result=await _JOBS[kind](asking))
    except Stopped:
        await end("stopped")
    except (ModelUnavailable, LookupRefused) as exc:
        await end("failed", why=str(exc))
    except asyncio.CancelledError:
        # The API itself is stopping.
        store.end(ask, "failed", why="The API stopped while the model was answering. Ask again.")
        raise
    # reason: nobody waits for this task, so the page has to be told whatever went wrong.
    except Exception:
        logger.exception("assistant_ask_failed", extra={"ask": ask, "kind": kind})
        await end(
            "failed", why="Something went wrong in phlo while asking. The API’s log says what."
        )


def _remembered(earlier: list[Ask]) -> list[ModelTurn]:
    turns: list[ModelTurn] = []
    for ask in [item for item in earlier if item.state == "done"][-_REMEMBERED:]:
        queries = (ask.result or {}).get("queries") or []
        said = "\n\n".join([ask.said, *(f"```sql\n{item['sql']}\n```" for item in queries)])
        turns += [
            ModelTurn("person", str(ask.given.get("text", ""))[:_LONGEST_REMEMBERED]),
            ModelTurn("model", said[:_LONGEST_REMEMBERED]),
        ]
    return turns


__all__ = ["AskKind", "start"]
