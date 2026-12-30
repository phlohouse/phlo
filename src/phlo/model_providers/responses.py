"""OpenAI, over its Responses API.

Its newest models look nothing up over the older chat completions.

https://developers.openai.com/api/docs/guides/migrate-to-responses
"""

from __future__ import annotations

import json
import re
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from phlo.capabilities.model_providers import (
    ModelAnswer,
    ModelEndpoint,
    ModelQuestion,
    ModelTurn,
    ModelUnavailable,
    OnWords,
    ToolCall,
    WebPage,
)
from phlo.model_providers import wire

if TYPE_CHECKING:
    from collections.abc import Iterator

# What OpenAI calls its models for pictures, sound, search and texts that are not a chat.
_OTHER_WORK = re.compile(
    r"audio|babbage|codex|davinci|embedding|image|instruct|moderation|realtime|research"
    r"|search|sora|transcribe|tts|whisper|dall-e|computer-use"
)
# Its thoughts count as part of the answer, and OpenAI says to leave this much for them.
_THOUGHTS = 25_000
# Searches and pages together, for one question about the web.
_MOST_LOOKS = 12
# The questions are small. A thought is sealed, and goes back with what it looked up.
_THINKS = {"reasoning": {"effort": "low"}, "include": ["reasoning.encrypted_content"]}


class Responses:
    """A server that takes ``POST /responses``."""

    title = "OpenAI"
    address = "https://api.openai.com/v1"
    needs_key = True

    def _headers(self, endpoint: ModelEndpoint) -> dict[str, str]:
        return {"Authorization": f"Bearer {endpoint.key}"} if endpoint.key else {}

    async def models(self, endpoint: ModelEndpoint) -> list[str]:
        """The models it has that answer questions, the newest first."""
        found = await wire.fetch(endpoint, "/models", self._headers(endpoint))
        names = [name for name in wire.names(found) if not _OTHER_WORK.search(name)]
        made = {one["id"]: one.get("created") or 0 for one in found["data"]} if names else {}
        return sorted(sorted(names), key=lambda name: made[name], reverse=True)

    async def ask(
        self, endpoint: ModelEndpoint, question: ModelQuestion, on_text: OnWords
    ) -> ModelAnswer:
        """Ask once."""
        return await self._asked(endpoint, _body(question), on_text)

    async def read_web(
        self, endpoint: ModelEndpoint, question: ModelQuestion, on_text: OnWords
    ) -> ModelAnswer:
        """Ask once, with OpenAI's own search and reader of pages."""
        body = _body(replace(question, tools=()))
        body |= {"tools": [{"type": "web_search"}], "max_tool_calls": _MOST_LOOKS}
        answer = await self._asked(endpoint, body, on_text)
        said = [item for item in answer.turn.kept if item["type"] == "message"]
        return replace(
            answer,
            # What it says on the way to its answer is not part of it.
            turn=ModelTurn("model", _text(said[-1]) if said else ""),
            pages=tuple(dict.fromkeys(_pages(answer.turn.kept))),
        )

    async def _asked(
        self, endpoint: ModelEndpoint, body: dict[str, Any], on_text: OnWords
    ) -> ModelAnswer:
        try:
            return await self._answer(endpoint, body | _THINKS, on_text)
        except wire.RefusedByServerError as exc:
            # A model that does not think first refuses to be told how long.
            if exc.status != 400 or not re.search(r"reasoning|encrypted", str(exc), re.IGNORECASE):
                raise
            return await self._answer(endpoint, body, on_text)

    async def _answer(
        self, endpoint: ModelEndpoint, body: dict[str, Any], on_text: OnWords
    ) -> ModelAnswer:
        text: list[str] = []
        items: list[dict[str, Any]] = []
        ended: dict[str, Any] = {}
        async for event in wire.events(endpoint, "/responses", self._headers(endpoint), body):
            kind = event.get("type")
            if kind == "response.output_text.delta":
                text.append(event["delta"])
                await on_text(event["delta"])
            elif kind == "response.refusal.delta":
                raise ModelUnavailable("The model does not want to answer this.")
            elif kind == "response.output_item.done":
                items.append(event["item"])
            elif kind == "error":
                raise wire.stopped(event, endpoint)
            elif kind == "response.failed":
                raise wire.stopped(event["response"], endpoint)
            elif kind in ("response.completed", "response.incomplete"):
                ended = event["response"]
        if not ended:
            raise ModelUnavailable("The connection to the model broke off.")
        why = (ended.get("incomplete_details") or {}).get("reason")
        if why == "content_filter":
            raise ModelUnavailable("The model's server stopped this answer.")
        usage = ended.get("usage") or {}
        return ModelAnswer(
            turn=ModelTurn(
                "model",
                "".join(text),
                tuple(
                    ToolCall(item["call_id"], item["name"], wire.given(item["arguments"]))
                    for item in items
                    # A call that was cut off may lack half of what it asks for.
                    if item["type"] == "function_call" and not why
                ),
                kept=items,
            ),
            read=usage.get("input_tokens"),
            wrote=usage.get("output_tokens"),
            cut_off=why == "max_output_tokens",
        )


def _text(message: dict[str, Any]) -> str:
    return "".join(part.get("text") or "" for part in message.get("content") or ())


def _pages(items: list[dict[str, Any]]) -> Iterator[WebPage]:
    """The pages that it quotes, and then those that it opened."""
    quoted = [
        WebPage(note["url"], note.get("title") or note["url"])
        for item in items
        if item["type"] == "message"
        for part in item.get("content") or ()
        for note in part.get("annotations") or ()
        if note["type"] == "url_citation"
    ]
    yield from quoted
    seen = {page.address for page in quoted}
    for item in items:
        action = item.get("action") or {}
        if item["type"] == "web_search_call" and action.get("type") == "open_page":
            address = action.get("url")
            if address and address not in seen:
                yield WebPage(address, address)


def _body(question: ModelQuestion) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": question.model,
        "instructions": question.task,
        "input": [item for turn in question.turns for item in _items(turn)],
        "max_output_tokens": question.longest + _THOUGHTS,
        # phlo keeps what was asked, so OpenAI does not have to.
        "store": False,
        "stream": True,
    }
    if question.tools:
        body["tools"] = [
            {
                "type": "function",
                "name": tool.name,
                "description": tool.about,
                "parameters": dict(tool.takes),
                "strict": False,
            }
            for tool in question.tools
        ]
        if question.no_more_calls:
            body["tool_choice"] = "none"
    if question.shape:
        body["text"] = {
            "format": {
                "type": "json_schema",
                "name": "answer",
                "schema": dict(question.shape),
                "strict": True,
            }
        }
    return body


def _items(turn: ModelTurn) -> list[dict[str, Any]]:
    if turn.who == "tool":
        return [{"type": "function_call_output", "call_id": turn.call_id, "output": turn.text}]
    if turn.who == "person":
        return [{"role": "user", "content": turn.text}]
    if turn.kept:
        return [
            item
            for item in turn.kept
            # A thought that is not sealed is only a name for something OpenAI did not store.
            if item["type"] != "reasoning" or item.get("encrypted_content")
        ]
    said: list[dict[str, Any]] = [{"role": "assistant", "content": turn.text}] if turn.text else []
    return said + [
        {
            "type": "function_call",
            "call_id": call.id,
            "name": call.name,
            "arguments": json.dumps(dict(call.given)),
        }
        for call in turn.calls
    ]
