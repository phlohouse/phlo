"""Runs a question behind the page: starts it, writes down how it went, and lets it be stopped."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime
from typing import Any, Literal

from phlo.asks import Ask, AskStore
from phlo.assistant import Assistant, AssistantConfig
from phlo.capabilities.model_providers import ModelTurn, ModelUnavailable
from phlo.config.project import project_timezone

from phlo_api.assistant import restarts
from phlo_api.assistant.abilities import Abilities
from phlo_api.assistant.asking import (
    CODE,
    ERROR_TEXT,
    FILE_DATA,
    LOG_LINES,
    OUTPUT,
    ROWS,
    WEB,
    Asking,
    Stopped,
)
from phlo_api.assistant.chat import answer
from phlo_api.assistant.descriptions import describe_metrics, describe_table
from phlo_api.assistant.failures import explain_failure
from phlo_api.assistant.lookups import LookupRefused, Lookups
from phlo_api.assistant.metric_ideas import suggest_metrics
from phlo_api.assistant.model_ideas import suggest_models
from phlo_api.assistant.outcomes import KINDS, offered
from phlo_api.assistant.problem_help import (
    add_to_report,
    look_into,
    write_issue,
    write_solution,
)
from phlo_api.assistant.sql import fix_sql, write_sql

logger = logging.getLogger(__name__)

AskKind = Literal[
    "descriptions",
    "semantic_descriptions",
    "sql",
    "fix",
    "models",
    "metrics",
    "explain",
    "look_into",
    "write_issue",
    "write_solution",
    "add_to_report",
    "chat",
    "test",
]
# How much of a chat the model hears again. A small one forgets the rest anyway.
_REMEMBERED = 6
_LONGEST_REMEMBERED = 4000
_KNOWN = frozenset({"done", "cut_off"})


async def _test(asking: Asking) -> dict[str, Any]:
    """One short question, to see that the model answers."""
    await asking.ask(
        "You are being tried out. Answer with one word.",
        [ModelTurn("person", "Are you there?")],
        chat=asking.given.get("chat") is True,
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
    "look_into": look_into,
    "write_issue": write_issue,
    "write_solution": write_solution,
    "add_to_report": add_to_report,
    "chat": answer,
    "test": _test,
}
# Well within the time after which a question without a sign of life counts as cut off.
_SIGN_OF_LIFE = 10.0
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
    may: Abilities,
) -> None:
    """Work on a question that is written down already."""
    turns, again = _remembered(earlier, assistant.settings, given)
    asking = Asking(
        id=ask,
        assistant=assistant,
        lookups=lookups,
        store=store,
        given=given,
        person=person,
        today=datetime.now(project_timezone()).strftime("%A %d %B %Y"),
        earlier=turns,
        may=may,
    )
    # What an earlier answer says goes out again with it.
    asking.show(*again)
    task = asyncio.create_task(_work(kind, asking), name=f"assistant-{ask}")
    _at_work[ask] = task
    task.add_done_callback(lambda _: _at_work.pop(ask, None))


async def cut_all_off() -> None:
    """End the answers that this process works on, because the API stops.

    Left alone they would not be ended at all: the server is gone before asyncio gets to
    cancel them, and a page would wait for a sign of life that no longer comes.
    """
    tasks = list(_at_work.values())
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


async def _stays_alive(store: AskStore, ask: str) -> None:
    """Show that a question is worked on, also while one look-up takes long."""
    while True:
        await asyncio.sleep(_SIGN_OF_LIFE)
        await asyncio.to_thread(store.tell, ask)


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

    alive = asyncio.create_task(_stays_alive(store, ask), name=f"assistant-alive-{ask}")
    try:
        await end("done", result=await _JOBS[kind](asking))
    except Stopped:
        await end("stopped")
    except (ModelUnavailable, LookupRefused) as exc:
        await end("failed", why=str(exc))
    except asyncio.CancelledError:
        # The API itself is stopping.
        store.cut_off(ask, said=asking.said.strip(), shown=asking.shown)
        raise
    # reason: nobody waits for this task, so the page has to be told whatever went wrong.
    except Exception:
        logger.exception("assistant_ask_failed", extra={"ask": ask, "kind": kind})
        await end(
            "failed", why="Something went wrong in phlo while asking. The API’s log says what."
        )
    finally:
        alive.cancel()
        # It can also have ended by itself, when the questions could not be written.
        await asyncio.gather(alive, return_exceptions=True)


def _remembered(
    earlier: list[Ask], settings: AssistantConfig, given: Mapping[str, Any]
) -> tuple[list[ModelTurn], list[str]]:
    """The last turns of a chat, and which rows, errors and logs their answers may repeat."""
    allowed = {
        ROWS: settings.show_rows,
        ERROR_TEXT: settings.show_errors,
        LOG_LINES: settings.show_logs,
        OUTPUT: settings.show_logs,
        CODE: settings.show_files,
        FILE_DATA: settings.show_rows,
        # It is no secret, and the chat stays careful with what it read there.
        WEB: True,
    }
    turns: list[ModelTurn] = []
    again: list[str] = []
    # What a restart cut off is part of the answer that went on from it.
    parts = {one[restarts.GIVEN]["ask"] for one in _all(earlier, given) if restarts.GIVEN in one}
    whole = [item for item in earlier if item.state in _KNOWN and item.id not in parts]
    for ask in whole[-_REMEMBERED:]:
        queries = (ask.result or {}).get("queries") or []
        seen = [what for what in ask.shown if what in allowed]
        if all(allowed[what] for what in seen):
            again += seen
            said = "\n\n".join(
                [
                    ask.said,
                    *(f"```sql\n{item['sql']}\n```" for item in queries),
                    *(
                        offered(offer)
                        for offer in restarts.all_offers(ask)
                        if offer["kind"] in KINDS
                    ),
                ]
            )
        else:
            said = "(This answer is left out. You may no longer see what it was about.)"
        turns += [
            ModelTurn("person", str(ask.given.get("text", ""))[:_LONGEST_REMEMBERED]),
            ModelTurn("model", said[:_LONGEST_REMEMBERED]),
        ]
    return turns, again


def _all(earlier: list[Ask], given: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [*(ask.given for ask in earlier), given]


__all__ = ["AskKind", "start"]
