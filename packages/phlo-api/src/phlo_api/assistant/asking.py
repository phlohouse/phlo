"""One question to the project's model: what it is shown, what it says, and what that cost."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import suppress
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

from phlo.asks import AskStore, month_start
from phlo.assistant import Assistant, AssistantConfig, read_object
from phlo.capabilities.model_providers import (
    ModelAnswer,
    ModelQuestion,
    ModelTool,
    ModelTurn,
    ModelUnavailable,
    WebReader,
)
from phlo.config.project import project_timezone

from phlo_api.assistant.abilities import Abilities
from phlo_api.assistant.lookups import Lookups

# How often the page can see something new, and how soon a question stops.
_TOLD_EVERY = 0.4
# What only goes out when a setting allows it.
ROWS = "a few rows"
ERROR_TEXT = "the error text"
LOG_LINES = "the lines of the log around it"
OUTPUT = "what a command printed"
CODE = "the project's code"
FILE_DATA = "what is in the project's data files"
WEB = "pages on the web"


def may_be_repeated(shown: Iterable[str], settings: AssistantConfig) -> list[str] | None:
    """What an earlier answer saw that settings are about, or None when one is off by now."""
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
    seen = [what for what in shown if what in allowed]
    return seen if all(allowed[what] for what in seen) else None


_LETTERS_IN_A_TOKEN = 4
# A hosted model may write whole files into one offer, and its thoughts count too. Every
# model that the chat can use writes this much at once, and nobody pays for what it leaves.
_LONGEST_HOSTED = 64_000
_MOST_TRIES = 3
_IN_PIECES = (
    "(Your last message broke off, because it got longer than one message may be. None of its "
    "tools were used. Do it again in smaller pieces: use one tool, and write one file with it, or "
    "a part of one. The next piece goes in your next message. Keep what you say short.)"
)
_FENCE = re.compile(r"```[a-zA-Z]*\n?(.*?)(?:```|\Z)", re.DOTALL)
_BARE = re.compile(r"^\s*(?:select|with)\b", re.IGNORECASE | re.MULTILINE)


class Stopped(Exception):
    """The person who asked does not want the answer any more."""


class _EnoughError(Exception):
    """What was written so far is the whole answer."""


@dataclass
class Asking:
    """The work on one question, by one of the jobs."""

    id: str
    assistant: Assistant
    lookups: Lookups
    store: AskStore
    given: Mapping[str, Any]
    person: str
    today: str
    # What earlier questions of the same chat were, oldest first.
    earlier: Sequence[ModelTurn] = ()
    may: Abilities = Abilities()
    # Whether all that is offered waits for a button, also what the project lets agents do at once.
    waits: bool = False
    said: str = ""
    read: int = 0
    wrote: int = 0
    _sent: list[Any] = field(default_factory=list)
    _shown: list[str] = field(default_factory=list)

    def show(self, *what: str) -> None:
        """Note what kinds of things the model gets to see."""
        self._shown.extend(item for item in what if item not in self._shown)

    @property
    def shown(self) -> list[str]:
        """What the model has seen, in words."""
        return list(self._shown)

    @property
    def approved_ahead(self) -> bool:
        """Whether the person has all actions done without looking at each first."""
        return self.given.get("approve_all") is True and not self.waits

    async def doing(self, what: str) -> None:
        """Say what is happening now."""
        await self._tell(doing=what)

    async def so_far(self, result: Mapping[str, Any]) -> None:
        """Show a part of the answer that is ready."""
        await self._tell(result=dict(result))

    async def ask(
        self,
        task: str,
        turns: Sequence[ModelTurn],
        *,
        chat: bool = False,
        web: bool = False,
        shape: Mapping[str, Any] | None = None,
        tools: Sequence[ModelTool] = (),
        no_more_calls: bool = False,
        aloud: bool = False,
        longest: int = 8000,
        until: Callable[[str], bool] | None = None,
    ) -> ModelAnswer:
        """Ask the model once: the one that writes SQL and drafts, or the one of the ``chat``.

        ``web`` lets it search the web instead of asking phlo. ``aloud`` shows the words on the page as they come, in place of earlier ones.
        ``until`` says when enough was written, because small models can go on and on after their answer."""
        await self._check_limit()
        who = self.assistant.chat if chat else self.assistant.writer
        if who is None:
            raise ModelUnavailable("Nobody answers in the chat now.")
        question = ModelQuestion(
            model=who.model,
            task=task,
            turns=turns,
            tools=tools,
            no_more_calls=no_more_calls,
            shape=shape,
            longest=longest,
        )
        self._sent.append(_record(question))
        await self._tell(sent=self._sent, shown=self._shown)
        written: list[str] = []
        fresh = False

        async def on_text(piece: str) -> None:
            nonlocal fresh
            written.append(piece)
            if aloud and piece.strip() and not fresh:
                # What was said before stays in sight until there is something new.
                self.said, fresh = "", True
            if fresh:
                self.said += piece
            if until is not None and until("".join(written)):
                raise _EnoughError

        if not web:
            work = who.provider.ask(who.endpoint, question, on_text)
        elif isinstance(who.provider, WebReader):
            work = who.provider.read_web(who.endpoint, question, on_text)
        else:
            raise ModelUnavailable("This provider cannot search the web.")
        asking = asyncio.create_task(work)
        try:
            while not (await asyncio.wait({asking}, timeout=_TOLD_EVERY))[0]:
                await self._tell()
        finally:
            if not asking.done():
                asking.cancel()
                with suppress(asyncio.CancelledError, ModelUnavailable, _EnoughError):
                    await asking
        try:
            answer = asking.result()
        except _EnoughError:
            answer = ModelAnswer(ModelTurn("model", "".join(written)))
        # A server that does not count still has to stay within the limit.
        self.read += answer.read if answer.read is not None else _letters(question)
        self.wrote += (
            answer.wrote
            if answer.wrote is not None
            else sum(map(len, written)) // _LETTERS_IN_A_TOKEN
        )
        await self._tell(read=self.read, wrote=self.wrote)
        return answer

    async def ask_in_pieces(
        self,
        task: str,
        turns: list[ModelTurn],
        *,
        tools: Sequence[ModelTool],
        no_more_calls: bool = False,
        aloud: bool = False,
    ) -> ModelAnswer:
        """Ask the model of the chat, and again when its answer is too long for one message.

        ``turns`` gets what was said about that, because the model has to hear it each time.
        An answer that is still ``cut_off`` has only its words, and no calls."""
        tries, before = 0, self.said
        while True:
            answer = await self.ask(
                task,
                turns,
                chat=True,
                tools=tools,
                no_more_calls=no_more_calls,
                aloud=aloud,
                longest=_LONGEST_HOSTED,
            )
            if not answer.cut_off:
                return answer
            # Half a call or half a thought cannot go back to the model.
            words = ModelTurn("model", answer.turn.text)
            tries += 1
            if tries == _MOST_TRIES:
                return replace(answer, turn=words)
            # The next try says all of it again, or says nothing and only uses a tool.
            self.said = before
            turns += [*([words] if words.text.strip() else []), ModelTurn("person", _IN_PIECES)]
            await self.doing("That was too long for one message. Trying smaller pieces")

    async def ask_for(
        self,
        task: str,
        text: str,
        shape: Mapping[str, Any],
        *,
        longest: int = 8000,
    ) -> dict[str, Any]:
        """Ask for an answer with fields. Asks again once when it cannot be read."""
        turns = [ModelTurn("person", text)]
        wanted = (
            f"{task}\n\nAnswer with one JSON object and nothing else. "
            f"It has this JSON Schema:\n{json.dumps(shape)}"
        )
        for _ in range(2):
            answer = await self.ask(wanted, turns, shape=shape, longest=longest)
            found = read_object(answer.turn.text)
            if found is not None and set(shape["required"]) <= set(found):
                return found
            turns = [
                *turns,
                ModelTurn("model", answer.turn.text or "(nothing)"),
                ModelTurn(
                    "person",
                    "That was not one JSON object with the fields "
                    f"{', '.join(shape['required'])}. Write only that object, and keep it short.",
                ),
            ]
        raise ModelUnavailable(
            "The model did not answer in a way that can be used. A larger one may do better."
        )

    async def _check_limit(self) -> None:
        limit = self.assistant.settings.monthly_limit
        if not limit:
            return
        now = datetime.now(UTC)
        used = await asyncio.to_thread(self.store.used_since, month_start(now))
        if used.tokens >= limit:
            raise ModelUnavailable(
                "This month's limit is used up. It starts again on the 1st, "
                "and an admin can raise it in Settings."
            )

    async def _tell(self, **now: Any) -> None:
        if not await asyncio.to_thread(self.store.tell, self.id, said=self.said, **now):
            raise Stopped


def _record(question: ModelQuestion) -> dict[str, Any]:
    """The question as it goes out."""
    return {
        "model": question.model,
        "task": question.task,
        "turns": [
            {
                "who": turn.who,
                "text": turn.text,
                **({"calls": [asdict(call) for call in turn.calls]} if turn.calls else {}),
            }
            for turn in question.turns
        ],
        "tools": [tool.name for tool in question.tools],
    }


def _letters(question: ModelQuestion) -> int:
    letters = len(question.task) + sum(len(turn.text) for turn in question.turns)
    return letters // _LETTERS_IN_A_TOKEN


def read_sql(text: str) -> tuple[str, str]:
    """The SQL in an answer, and the words around it."""
    if fenced := _FENCE.search(text):
        sql, words = fenced.group(1), f"{text[: fenced.start()]} {text[fenced.end() :]}"
    elif bare := _BARE.search(text):
        # A model that was made for SQL often writes nothing else.
        sql, words = text[bare.start() :], text[: bare.start()]
    else:
        sql, words = "", text
    return sql.strip().rstrip(";").strip(), " ".join(words.split())


def sql_is_there(text: str) -> bool:
    """Whether an answer has its sentence and its whole query, so that it can stop."""
    before, *after = text.split("```")
    return len(after) > 1 and (bool(before.strip()) or len(after) > 2)


def answer_shape(**fields: Mapping[str, Any]) -> dict[str, Any]:
    """The JSON Schema of an object that has exactly these fields."""
    return {
        "type": "object",
        "properties": {name: dict(kind) for name, kind in fields.items()},
        "required": list(fields),
        "additionalProperties": False,
    }


def many(kind: Mapping[str, Any]) -> dict[str, Any]:
    """The JSON Schema of a list."""
    return {"type": "array", "items": dict(kind)}


TEXT: Mapping[str, Any] = {"type": "string"}


__all__ = [
    "TEXT",
    "Asking",
    "Stopped",
    "answer_shape",
    "many",
    "read_sql",
    "sql_is_there",
]


def when(stamp: str | None) -> str:
    """A time of the API as people in the project write it, or nothing."""
    if stamp is None:
        return ""
    local = datetime.fromisoformat(stamp).astimezone(project_timezone())
    return local.strftime("%d %B %Y %H:%M %Z").lstrip("0")
