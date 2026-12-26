"""Ask the project's language model, over ``/api/v1/assistant``.

It answers with words and drafts only. A page shows them, and a person saves or
runs what they want through the routes that did so before. A model can take
minutes, so a question is worked on behind the page: ask, then look how far it is.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Annotated, Any, Literal, Self
from uuid import uuid4

from fastapi import APIRouter, Query, Request, Response
from phlo.asks import Ask, AskStore, Use, month_start
from phlo.assistant import (
    Answerer,
    Assistant,
    AssistantNotReady,
    answerer_of,
    assistant_settings,
    chat_is_chosen,
    configured_assistant,
    ready_assistant,
)
from phlo.capabilities.model_providers import ModelUnavailable
from phlo.config_schema import AssistantConfig
from pydantic import AwareDatetime, Field, StringConstraints, model_validator

from phlo_api.api.authentication import CURRENT_ROLE, get_request_principal
from phlo_api.api.operation_controls import (
    audit_operation,
    enforce_rate_limit,
    project_root,
    require_scope,
)
from phlo_api.api.v1 import _target
from phlo_api.assistant import work
from phlo_api.assistant.lookups import Lookups
from phlo_api.errors import ConflictError, NotFoundError
from phlo_api.v1_contract import Environment, WireModel

router = APIRouter(tags=["v1 assistant"])

_MOST_AT_ONCE = 4
_LISTED_CHATS = 50
Words = Annotated[str, StringConstraints(min_length=1, max_length=8000, strip_whitespace=True)]
Sql = Annotated[str, StringConstraints(min_length=1, max_length=100_000)]
Name = Annotated[str, StringConstraints(min_length=1, max_length=512)]
AskState = Literal["working", "done", "failed", "stopped"]


class Used(WireModel):
    """What was asked since the first of this month."""

    tokens: int = Field(ge=0)
    # 0 when there is no limit.
    limit: int = Field(ge=0)
    asks: int = Field(ge=0)
    people: int = Field(ge=0)


class LastTry(WireModel):
    at: AwareDatetime
    works: bool
    why: str | None


class ChatState(WireModel):
    """Who answers in the chat."""

    ready: bool
    why: str | None
    model: str | None
    where: str | None
    last: LastTry | None


class AssistantState(WireModel):
    env: Environment
    enabled: bool
    # It can be asked now. When it is turned on and cannot, why it cannot.
    ready: bool
    why: str | None
    # The model that writes SQL and drafts.
    model: str
    # None when the project has nobody for the chat.
    chat: ChatState | None
    # Who gets to see what is asked of the writer, as people call them.
    where: str | None
    stays_here: bool
    shows_rows: bool
    shows_errors: bool
    shows_logs: bool
    used: Used
    # The middle one of this month's answers.
    answer_seconds: float | None
    last: LastTry | None


class About(WireModel):
    """What the page beside the chat shows."""

    table: Name | None = None
    run: Name | None = None
    sql: Sql | None = None


class NewAsk(WireModel):
    """One question. Which fields it needs depends on its kind."""

    kind: Literal[
        "descriptions",
        "semantic_descriptions",
        "sql",
        "fix",
        "models",
        "metrics",
        "explain",
        "chat",
    ]
    # In people's own words: what to find out, to change or to make.
    text: Words | None = None
    # The SQL to change, or that did not work.
    sql: Sql | None = None
    error: str | None = Field(default=None, max_length=8000)
    asset_id: Name | None = None
    # Which columns to describe. Without it, those that have no description.
    columns: list[Name] | None = Field(default=None, max_length=2000)
    # Describe the table as a whole too.
    table: bool = False
    run_id: Name | None = None
    # The chat to go on with. A new one starts without it.
    chat: str | None = Field(default=None, max_length=64)
    about: About | None = None

    @model_validator(mode="after")
    def _enough(self) -> Self:
        needed = {
            "descriptions": "asset_id",
            "metrics": "asset_id",
            "sql": "text",
            "fix": "sql",
            "explain": "run_id",
            "chat": "text",
        }.get(self.kind)
        if needed and getattr(self, needed) is None:
            raise ValueError(f"A question of kind {self.kind} needs {needed}.")
        return self


class TryOut(WireModel):
    """Which model to try: the one that writes SQL and drafts, or the one of the chat."""

    chat: bool = False


class AskView(WireModel):
    id: str
    kind: str
    chat: str | None
    # What was asked, in the asker's words.
    text: str | None
    asked_at: AwareDatetime
    finished_at: AwareDatetime | None
    state: AskState
    # What is happening now.
    doing: str | None
    # The answer in words, as far as it is.
    said: str
    # The answer in parts, whose names depend on the kind.
    result: dict[str, Any] | None
    # Why there is no answer.
    why: str | None
    model: str
    # What kinds of things the model was shown.
    shown: list[str]


class ChatSummary(WireModel):
    id: str
    title: str
    last_at: AwareDatetime


class ChatList(WireModel):
    items: list[ChatSummary]


class ChatView(WireModel):
    id: str
    items: list[AskView]


class RecordedAsk(AskView):
    person: str
    role: str | None
    provider: str
    # Tokens read and written.
    read: int = Field(ge=0)
    wrote: int = Field(ge=0)
    # Each request to the model, as it went out.
    sent: list[Any]


class AskRecord(WireModel):
    env: Environment
    items: list[RecordedAsk]


class ModelNames(WireModel):
    items: list[str]
    # Why the server could not say which models it has.
    why: str | None


def _store() -> AskStore:
    return AskStore(project_root())


def _person(request: Request) -> str:
    principal = get_request_principal(request)
    return principal.subject if principal is not None else "development:anonymous"


def _view(ask: Ask) -> dict[str, Any]:
    return {
        "text": ask.given.get("text"),
        **{key: getattr(ask, key) for key in AskView.model_fields if key != "text"},
    }


def _ready(*, on: bool = True) -> Assistant:
    root = project_root()
    try:
        if on:
            return ready_assistant(root)
        return configured_assistant(root, assistant_settings(root))
    except AssistantNotReady as exc:
        raise ConflictError(str(exc)) from exc


@router.get("/assistant", response_model=AssistantState)
async def v1_assistant(request: Request, env: Environment = Query()) -> AssistantState:
    """Whether Ask phlo is on, who answers, what it may be shown, and how much was asked."""
    _target(request, env)

    def look() -> AssistantState:
        root, store = project_root(), _store()
        try:
            settings = assistant_settings(root)
        except AssistantNotReady:
            # Other pages say what is wrong with the file. Nothing is asked until it is right.
            settings = AssistantConfig()
        assistant, why = None, None
        try:
            assistant = configured_assistant(root, settings)
        except AssistantNotReady as exc:
            why = str(exc)
        since = month_start(datetime.now(UTC))
        used = store.used_since(since) if settings.enabled else Use(0, 0, 0)

        def last_try(who: Answerer | None) -> LastTry | None:
            last = store.last_try(who.name, who.model) if who and settings.enabled else None
            if last is None:
                return None
            return LastTry(
                at=last.finished_at or last.asked_at, works=last.state == "done", why=last.why
            )

        chat = None
        if settings.enabled and chat_is_chosen(settings):
            who = assistant.chat if assistant else None
            chat = ChatState(
                ready=who is not None,
                why=assistant.chat_lacks if assistant else why,
                model=who.model if who else None,
                where=who.where if who else None,
                last=last_try(who),
            )
        return AssistantState(
            env=env,
            enabled=settings.enabled,
            ready=settings.enabled and assistant is not None,
            why=why if settings.enabled else None,
            model=settings.model,
            chat=chat,
            where=assistant.writer.where if assistant else None,
            stays_here=assistant.writer.stays_here if assistant else True,
            shows_rows=settings.show_rows,
            shows_errors=settings.show_errors,
            shows_logs=settings.show_logs,
            used=Used(
                tokens=used.tokens,
                limit=settings.monthly_limit,
                asks=used.asks,
                people=used.people,
            ),
            answer_seconds=store.answer_seconds(since) if settings.enabled else None,
            last=last_try(assistant.writer if assistant else None),
        )

    return await asyncio.to_thread(look)


@router.post("/assistant/asks", response_model=AskView, status_code=202)
async def v1_assistant_ask(
    request: Request, body: NewAsk, env: Environment = Query()
) -> dict[str, Any]:
    """Ask the model for something. Nothing is saved or run for it."""
    auth = require_scope(request, "lakehouse:read")
    assistant = await asyncio.to_thread(_ready)
    if body.kind == "chat":
        _chat_of(assistant)
    chat = (body.chat or uuid4().hex) if body.kind == "chat" else None
    earlier: list[Ask] = []
    if body.chat:
        earlier = await asyncio.to_thread(_store().chat, body.chat, _person(request))
        if not earlier:
            raise NotFoundError("There is no such chat.")
        if earlier[-1].state == "working":
            raise ConflictError("The last question of this chat is still being answered.")
    given = body.model_dump(exclude={"kind", "chat"}, exclude_none=True)
    return await _begin(request, env, body.kind, given, assistant, auth, chat, earlier)


@router.post("/assistant/test", response_model=AskView, status_code=202)
async def v1_assistant_test(
    request: Request, body: TryOut | None = None, env: Environment = Query()
) -> dict[str, Any]:
    """Ask one short question of the model that writes SQL and drafts, or of the one that chats.

    Ask phlo need not be turned on.
    """
    auth = require_scope(request, "admin")
    assistant = await asyncio.to_thread(_ready, on=False)
    given = (body or TryOut()).model_dump()
    return await _begin(request, env, "test", given, assistant, auth, None, [])


def _chat_of(assistant: Assistant) -> Answerer:
    if assistant.chat is None:
        raise ConflictError(
            assistant.chat_lacks
            or "The chat needs a hosted model. An admin can choose one in Settings."
        )
    return assistant.chat


async def _begin(
    request: Request,
    env: Environment,
    kind: work.AskKind,
    given: dict[str, Any],
    assistant: Assistant,
    auth: dict[str, Any],
    chat: str | None,
    earlier: list[Ask],
) -> dict[str, Any]:
    _target(request, env)
    enforce_rate_limit(auth["subject"], "assistant.ask")
    person, store = _person(request), _store()
    chats = kind == "chat" or given.get("chat") is True
    who = _chat_of(assistant) if chats else assistant.writer

    def write() -> str:
        store.tidy(assistant.settings.keep_days)
        if store.working(person) >= _MOST_AT_ONCE:
            raise ConflictError(
                f"{_MOST_AT_ONCE} of your questions are being answered already. "
                "Wait for one of them, or stop it."
            )
        ask = store.begin(
            env=env,
            kind=kind,
            person=person,
            role=CURRENT_ROLE.get(),
            chat=chat,
            given=given,
            provider=who.name,
            model=who.model,
        )
        audit_operation(
            operation="assistant.ask",
            target=ask,
            dry_run=False,
            auth=auth,
            payload={
                "env": env,
                "kind": kind,
                "provider": who.name,
                "model": who.model,
            },
            seal=False,
        )
        return ask

    ask = await asyncio.to_thread(write)
    work.start(
        kind,
        given,
        ask=ask,
        person=person,
        assistant=assistant,
        lookups=Lookups.of(request, env),
        store=store,
        earlier=earlier,
    )
    return await _found(ask, person)


async def _found(ask: str, person: str) -> dict[str, Any]:
    found = await asyncio.to_thread(_store().find, ask, person)
    if found is None:
        raise NotFoundError("There is no such question.")
    return _view(found)


@router.get("/assistant/asks/{ask_id}", response_model=AskView)
async def v1_assistant_answer(
    request: Request, ask_id: str, env: Environment = Query()
) -> dict[str, Any]:
    """How far one of your questions is, with the answer so far."""
    return await _found(ask_id, _person(request))


@router.delete("/assistant/asks/{ask_id}", response_model=AskView)
async def v1_assistant_stop(
    request: Request, ask_id: str, env: Environment = Query()
) -> dict[str, Any]:
    """Stop answering one of your questions."""
    person = _person(request)
    await _found(ask_id, person)
    await asyncio.to_thread(_store().stop, ask_id)
    return await _found(ask_id, person)


@router.get("/assistant/chats", response_model=ChatList)
async def v1_assistant_chats(request: Request, env: Environment = Query()) -> ChatList:
    """Your own chats, the one you last wrote in first."""
    chats = await asyncio.to_thread(_store().chats, _person(request), env, _LISTED_CHATS)
    return ChatList(
        items=[ChatSummary(id=item.id, title=item.title, last_at=item.last_at) for item in chats]
    )


@router.get("/assistant/chats/{chat_id}", response_model=ChatView)
async def v1_assistant_chat(
    request: Request, chat_id: str, env: Environment = Query()
) -> dict[str, Any]:
    """One of your own chats."""
    found = await asyncio.to_thread(_store().chat, chat_id, _person(request))
    if not found:
        raise NotFoundError("There is no such chat.")
    return {"id": chat_id, "items": [_view(ask) for ask in found]}


@router.delete("/assistant/chats/{chat_id}", status_code=204)
async def v1_assistant_chat_delete(
    request: Request, chat_id: str, env: Environment = Query()
) -> Response:
    """Take a chat out of your list. What was asked stays in the project's record."""
    if not await asyncio.to_thread(_store().forget_chat, chat_id, _person(request)):
        raise NotFoundError("There is no such chat.")
    return Response(status_code=204)


@router.get("/assistant/record", response_model=AskRecord)
async def v1_assistant_record(
    request: Request,
    env: Environment = Query(),
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> AskRecord:
    """Who asked what, which model answered, and exactly what it was sent."""
    found = await asyncio.to_thread(_store().recent, env, limit)
    return AskRecord(
        env=env,
        items=[
            RecordedAsk(
                **_view(ask),
                **{key: getattr(ask, key) for key in ("person", "role", "provider")},
                **{key: getattr(ask, key) for key in ("read", "wrote", "sent")},
            )
            for ask in found
        ],
    )


@router.get("/assistant/models", response_model=ModelNames)
async def v1_assistant_models(
    request: Request, env: Environment = Query(), chat: bool = Query(default=False)
) -> ModelNames:
    """The models of the provider that writes SQL and drafts, or of the one that chats."""

    def look() -> Answerer:
        root = project_root()
        return answerer_of(root, assistant_settings(root), chat=chat, model_needed=False)

    try:
        who = await asyncio.to_thread(look)
        async with asyncio.timeout(15):
            return ModelNames(items=await who.provider.models(who.endpoint), why=None)
    except (AssistantNotReady, ModelUnavailable) as exc:
        return ModelNames(items=[], why=str(exc))
    except TimeoutError:
        return ModelNames(items=[], why="The server did not answer in time.")


__all__ = ["router"]
