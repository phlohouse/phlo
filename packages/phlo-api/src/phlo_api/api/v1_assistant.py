"""Ask the project's language model, over ``/api/v1/assistant``.

It answers with words and drafts only. A page shows them, and a person saves or
runs what they want through the routes that did so before. A model can take
minutes, so a question is worked on behind the page: ask, then look how far it is.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from sqlite3 import IntegrityError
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
from phlo.capabilities.model_providers import ModelUnavailable, WebReader
from phlo.changes import records
from phlo.config_schema import AssistantConfig
from pydantic import AwareDatetime, Field, StringConstraints, model_validator

from phlo_api.actions.requests import require_person
from phlo_api.api.authentication import CURRENT_ROLE, FLO, get_request_principal
from phlo_api.api.operation_controls import (
    audit_operation,
    enforce_rate_limit,
    project_root,
    require_scope,
)
from phlo_api.api.v1 import _target
from phlo_api.assistant import restarts, work
from phlo_api.assistant.abilities import abilities_of, has_scope
from phlo_api.assistant.lookups import Lookups
from phlo_api.assistant.outcomes import KINDS, in_words, outcome_of
from phlo_api.errors import ConflictError, NotFoundError
from phlo_api.v1_contract import Environment, WireModel

router = APIRouter(tags=["v1 assistant"])

_MOST_AT_ONCE = 4
_LISTED_CHATS = 50
_LISTED_SUGGESTIONS = 20
Words = Annotated[str, StringConstraints(min_length=1, max_length=8000, strip_whitespace=True)]
Sql = Annotated[str, StringConstraints(min_length=1, max_length=100_000)]
Name = Annotated[str, StringConstraints(min_length=1, max_length=512)]
_LOOKS = frozenset({"look_into", "add_to_report"})
AskState = Literal["working", "done", "failed", "stopped", "cut_off"]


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
    shows_files: bool
    # Its chat can look things up on the web.
    searches_web: bool
    used: Used
    # The middle one of this month's answers.
    answer_seconds: float | None
    last: LastTry | None


class About(WireModel):
    """What the page beside the chat shows."""

    table: Name | None = None
    run: Name | None = None
    problem: Name | None = None
    sql: Sql | None = None
    # The addresses of all pages that are open. The person works in the first one.
    open: list[Annotated[str, Field(max_length=1000)]] = Field(default=[], max_length=50)


class AfterOffer(WireModel):
    """Something that an answer offered, and that the person had done."""

    ask: str = Field(max_length=64)
    number: int = Field(ge=0, le=99)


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
        "look_into",
        "write_issue",
        "write_solution",
        "add_to_report",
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
    problem_id: Name | None = None
    # The chat to go on with. A new one starts without it.
    chat: str | None = Field(default=None, max_length=64)
    about: About | None = None
    # An offer of the chat's last answer that was done, to go on from how it went.
    after: AfterOffer | None = None
    # The answer of this chat that a restart of phlo cut off, to go on from how far it got.
    after_restart: str | None = Field(default=None, max_length=64)
    # You approve all actions of this answer ahead, so that it does them and goes on.
    approve_all: bool = False
    # The id of the question, when you choose it. Sent again, it is still the same question.
    id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")

    @model_validator(mode="after")
    def _enough(self) -> Self:
        needed = {
            "descriptions": "asset_id",
            "metrics": "asset_id",
            "sql": "text",
            "fix": "sql",
            "explain": "run_id",
            "look_into": "problem_id",
            "write_issue": "problem_id",
            "write_solution": "problem_id",
            "add_to_report": "asset_id",
            "chat": "text",
        }.get(self.kind)
        goes_on = self.after is not None or self.after_restart is not None
        if goes_on and (self.kind != "chat" or self.chat is None or self.text):
            raise ValueError("Going on takes a chat, and no words of its own.")
        if self.after is not None and self.after_restart is not None:
            raise ValueError("Go on after an offer or after a restart, not both.")
        if self.after_restart is not None and (self.about or self.approve_all):
            raise ValueError("What the page showed and what was approved is known already.")
        if self.approve_all and self.kind != "chat":
            raise ValueError("Only the chat does things, so only there can you approve them.")
        if needed and not goes_on and getattr(self, needed) is None:
            raise ValueError(f"A question of kind {self.kind} needs {needed}.")
        if self.kind == "add_to_report" and self.text is None:
            raise ValueError("Say in text what the report says.")
        return self


class TryOut(WireModel):
    """Which model to try: the one that writes SQL and drafts, or the one of the chat."""

    chat: bool = False


class AskView(WireModel):
    id: str
    kind: str
    chat: str | None
    # What was asked, in the asker's words, or what was done when it went on after an offer.
    text: str | None
    goes_on: bool
    # They approved all actions of this answer ahead.
    approve_all: bool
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


class Settled(WireModel):
    """A suggestion that someone has decided about."""

    # As the answer names it. A description of the table itself has no name.
    item: str
    # The change that it became, or None when it is not wanted.
    change: str | None
    # That change is live.
    live: bool


class Suggestions(AskView):
    """An answer that suggested several things, with what became of each."""

    asset_id: str | None
    settled: list[Settled]


class SuggestionList(WireModel):
    items: list[Suggestions]


class Settling(WireModel):
    items: list[Annotated[str, Field(max_length=2000)]] = Field(min_length=1, max_length=5000)
    # The change that they became. Without it, they are not wanted.
    change: str | None = Field(default=None, max_length=200)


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


_FROM_GIVEN = frozenset({"text", "goes_on", "approve_all"})


def view_of(ask: Ask) -> dict[str, Any]:
    return {
        "text": restarts.WORDS if restarts.GIVEN in ask.given else ask.given.get("text"),
        "goes_on": "after" in ask.given or restarts.GIVEN in ask.given,
        "approve_all": ask.given.get("approve_all", False),
        **{key: getattr(ask, key) for key in AskView.model_fields if key not in _FROM_GIVEN},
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
    """Whether Flo is on, who answers, what it may be shown, and how much was asked."""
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
            shows_files=settings.show_files,
            searches_web=settings.search_web
            and assistant is not None
            and assistant.chat is not None
            and isinstance(assistant.chat.provider, WebReader),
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
    """Ask the model for something. Nothing is saved or run for it, unless you approve all
    actions of the chat ahead."""
    auth = require_scope(request, "lakehouse:read")
    # Two windows can both see that phlo is back, and get the same answer.
    ask = restarts.id_after(body.after_restart) if body.after_restart else body.id
    try:
        if ask and (known := await asyncio.to_thread(_store().find, ask, _person(request))):
            return view_of(known)
        return await _new_ask(request, body, env, auth, ask)
    except ConflictError:
        # The other one can have been first by a moment.
        if ask and (known := await asyncio.to_thread(_store().find, ask, _person(request))):
            return view_of(known)
        raise


async def _new_ask(
    request: Request, body: NewAsk, env: Environment, auth: dict[str, Any], ask: str | None
) -> dict[str, Any]:
    if body.approve_all:
        require_person(request)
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
    given = body.model_dump(exclude={"kind", "chat", "id"}, exclude_none=True)
    if body.after_restart is not None:
        cut = earlier[-1]
        if cut.id != body.after_restart or cut.state != "cut_off":
            raise ConflictError("This chat went on already.")
        given = restarts.question_after(cut)
        if given.get("approve_all"):
            require_person(request)
    if body.after is not None:
        given |= await _went(request, body.after, earlier, assistant.settings)
    try:
        return await _begin(request, env, body.kind, given, assistant, auth, chat, earlier, ask=ask)
    except Exception:
        if body.after is not None and "web" in given:
            # It never went out, so they can press the button again.
            await _mark_approved(body.after, False)
        raise


@router.post("/assistant/test", response_model=AskView, status_code=202)
async def v1_assistant_test(
    request: Request, body: TryOut | None = None, env: Environment = Query()
) -> dict[str, Any]:
    """Ask one short question of the model that writes SQL and drafts, or of the one that chats.

    Flo need not be turned on.
    """
    auth = require_scope(request, "admin")
    assistant = await asyncio.to_thread(_ready, on=False)
    given = (body or TryOut()).model_dump()
    return await _begin(request, env, "test", given, assistant, auth, None, [])


async def _went(
    request: Request, after: AfterOffer, earlier: list[Ask], settings: AssistantConfig
) -> dict[str, Any]:
    """How something that the chat offered went, as the question to go on from."""
    ask = next((ask for ask in earlier if ask.id == after.ask), None)
    offers = ((ask.result or {}).get("offers") or []) if ask else []
    if after.number >= len(offers):
        raise NotFoundError("This chat has no such offer.")
    if offers[after.number]["kind"] not in KINDS:
        raise ConflictError("phlo no longer does this kind of offer. Ask for it again.")
    if offers[after.number]["kind"] == "web":
        require_person(request)
        return await _look_up(after, offers[after.number])
    outcome = await outcome_of(offers[after.number], settings)
    if outcome is None:
        raise ConflictError("That is not done yet.")
    text, said, seen = outcome
    return {
        "text": text,
        "outcome": said or "It said nothing.",
        "outcome_shows": seen,
    }


async def _look_up(after: AfterOffer, offer: dict[str, Any]) -> dict[str, Any]:
    """A question about the web that someone read before it goes out. The answer starts with it."""
    if offer["dismissed"] or not await _mark_approved(after, True):
        raise ConflictError("This was decided already.")
    return {"text": in_words(offer), "web": offer["question"]}


async def _mark_approved(after: AfterOffer, now: bool) -> bool:
    change = _store().change_offer
    return await asyncio.to_thread(change, after.ask, after.number, "done", not now, now)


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
    ask: str | None = None,
) -> dict[str, Any]:
    _target(request, env)
    enforce_rate_limit(auth["subject"], "assistant.ask")
    person, store = _person(request), _store()
    # Whoever looks things up does best with the model that can: the one of the chat.
    looks = kind in _LOOKS and assistant.chat is not None
    chats = looks or kind == "chat" or given.get("chat") is True
    who = _chat_of(assistant) if chats else assistant.writer

    def write() -> str:
        store.tidy(assistant.settings.keep_days)
        if store.working(person) >= _MOST_AT_ONCE:
            raise ConflictError(
                f"{_MOST_AT_ONCE} of your questions are being answered already. "
                "Wait for one of them, or stop it."
            )
        try:
            new = store.begin(
                ask=ask,
                env=env,
                kind=kind,
                person=person,
                role=CURRENT_ROLE.get(),
                chat=chat,
                given=given,
                provider=who.name,
                model=who.model,
            )
        except IntegrityError as exc:
            raise ConflictError("This was asked already.") from exc
        audit_operation(
            operation="assistant.ask",
            target=new,
            dry_run=False,
            auth=auth,
            payload={
                "env": env,
                "kind": kind,
                "provider": who.name,
                "model": who.model,
                "approve_all": given.get("approve_all", False),
            },
            seal=False,
        )
        return new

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
        may=await abilities_of(request),
    )
    return await _found(request, ask)


async def own_ask(request: Request, ask: str) -> Ask | None:
    """A question of whoever sent ``request``.

    What Flo asked by itself, about a problem, is of everyone who may change the project.
    """
    found = await asyncio.to_thread(_store().find, ask, _person(request))
    if found is None and has_scope(request, "project:write"):
        found = await asyncio.to_thread(_store().find, ask, FLO)
    return found


async def _found(request: Request, ask: str) -> dict[str, Any]:
    found = await own_ask(request, ask)
    if found is None:
        raise NotFoundError("There is no such question.")
    return view_of(found)


@router.get("/assistant/asks/{ask_id}", response_model=AskView)
async def v1_assistant_answer(
    request: Request, ask_id: str, env: Environment = Query()
) -> dict[str, Any]:
    """How far one of your questions is, with the answer so far."""
    return await _found(request, ask_id)


@router.delete("/assistant/asks/{ask_id}", response_model=AskView)
async def v1_assistant_stop(
    request: Request, ask_id: str, env: Environment = Query()
) -> dict[str, Any]:
    """Stop answering one of your questions."""
    await _found(request, ask_id)
    await asyncio.to_thread(_store().stop, ask_id)
    return await _found(request, ask_id)


@router.get("/assistant/suggestions", response_model=SuggestionList)
async def v1_assistant_suggestions(
    request: Request,
    kind: Literal["models", "metrics", "descriptions", "semantic_descriptions"],
    env: Environment = Query(),
    asset_id: str | None = Query(default=None, max_length=512),
) -> SuggestionList:
    """What was suggested to you before, the newest first, with what became of each suggestion."""
    person = _person(request)

    def look() -> SuggestionList:
        store, root = _store(), project_root()
        return SuggestionList(
            items=[
                Suggestions(
                    **view_of(ask),
                    asset_id=ask.given.get("asset_id"),
                    settled=_settled(root, store.settled(ask.id)),
                )
                for ask in store.suggestions(person, env, kind, asset_id, _LISTED_SUGGESTIONS)
            ]
        )

    return await asyncio.to_thread(look)


def _settled(root: Path, became: dict[str, str | None]) -> list[Settled]:
    """What is decided. A change that was thrown away or undone leaves its suggestions open."""
    states: dict[str, records.State] = {}
    for change_id in {change for change in became.values() if change}:
        if change := records.find(root, change_id):
            states[change_id] = records.state_of(change, records.outcome(root, change_id))
    return [
        Settled(item=item, change=change, live=change is not None and states[change] == "live")
        for item, change in became.items()
        if change is None or states.get(change, "undone") not in {"thrown_away", "undone"}
    ]


@router.post("/assistant/asks/{ask_id}/settle", status_code=204)
async def v1_assistant_settle(
    request: Request, ask_id: str, body: Settling, env: Environment = Query()
) -> Response:
    """Say which change some suggestions became, or that you do not want them."""
    await _found(request, ask_id)
    if body.change and not await asyncio.to_thread(records.find, project_root(), body.change):
        raise NotFoundError("There is no such change.")
    await asyncio.to_thread(_store().settle, ask_id, body.items, body.change)
    return Response(status_code=204)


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
    return {"id": chat_id, "items": [view_of(ask) for ask in found]}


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
                **view_of(ask),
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
