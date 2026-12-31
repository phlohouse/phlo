"""Servers that speak OpenAI's chat completions, such as Ollama, vLLM and LM Studio.

https://platform.openai.com/docs/api-reference/chat
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from phlo.capabilities.model_providers import (
    ModelAnswer,
    ModelEndpoint,
    ModelQuestion,
    ModelTurn,
    ModelUnavailable,
    OnWords,
    ToolCall,
)
from phlo.model_providers import wire


@dataclass(frozen=True)
class ChatCompletions:
    """A server that takes ``POST /chat/completions``."""

    title: str
    # The project says where it is.
    address: str | None = None
    needs_key: bool = False

    def _headers(self, endpoint: ModelEndpoint) -> dict[str, str]:
        return {"Authorization": f"Bearer {endpoint.key}"} if endpoint.key else {}

    async def models(self, endpoint: ModelEndpoint) -> list[str]:
        """The models it has."""
        return sorted(wire.names(await wire.fetch(endpoint, "/models", self._headers(endpoint))))

    async def ask(
        self, endpoint: ModelEndpoint, question: ModelQuestion, on_text: OnWords
    ) -> ModelAnswer:
        """Ask once."""
        body, extra = _body(question), self._extra(question)
        try:
            return await self._answer(endpoint, body | extra, on_text)
        except wire.RefusedByServerError as exc:
            # Servers differ in which of these they know, and all can do without them.
            if self.address or exc.status not in (400, 422) or not extra:
                raise
            return await self._answer(endpoint, body, on_text)

    def _extra(self, question: ModelQuestion) -> dict[str, Any]:
        """What makes the answer better or sooner, where the server knows it."""
        extra: dict[str, Any] = {"stream_options": {"include_usage": True}}
        if self.address:
            extra["max_completion_tokens"] = question.longest
        else:
            # A small model that first thinks aloud takes minutes for one line of SQL, and
            # one that picks its words freely picks columns freely too.
            extra |= {
                "max_tokens": question.longest,
                "reasoning_effort": "none",
                "temperature": 0.2,
            }
        if question.shape:
            extra["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "answer", "schema": dict(question.shape), "strict": True},
            }
        return extra

    async def _answer(
        self, endpoint: ModelEndpoint, body: dict[str, Any], on_text: OnWords
    ) -> ModelAnswer:
        text: list[str] = []
        calls: dict[int, dict[str, str]] = {}
        usage: dict[str, Any] = {}
        stopped: str | None = None
        async for event in wire.events(
            endpoint, "/chat/completions", self._headers(endpoint), body
        ):
            usage = event.get("usage") or usage
            for choice in event.get("choices") or []:
                stopped = choice.get("finish_reason") or stopped
                delta = choice.get("delta") or {}
                if delta.get("refusal"):
                    raise ModelUnavailable("The model does not want to answer this.")
                if delta.get("content"):
                    text.append(delta["content"])
                    await on_text(delta["content"])
                for position, piece in enumerate(delta.get("tool_calls") or []):
                    index = piece.get("index")
                    call = calls.setdefault(
                        position if index is None else index, {"id": "", "name": "", "given": ""}
                    )
                    said = piece.get("function") or {}
                    call["id"] = piece.get("id") or call["id"]
                    call["name"] = said.get("name") or call["name"]
                    call["given"] += said.get("arguments") or ""
        if stopped == "content_filter":
            raise ModelUnavailable("The model's server stopped this answer.")
        return ModelAnswer(
            turn=ModelTurn(
                "model",
                "".join(text),
                tuple(
                    ToolCall(call["id"] or f"call_{index}", call["name"], wire.given(call["given"]))
                    for index, call in sorted(calls.items())
                    # A call that was cut off may lack half of what it asks for.
                    if call["name"] and stopped != "length"
                ),
            ),
            read=usage.get("prompt_tokens"),
            wrote=usage.get("completion_tokens"),
            cut_off=stopped == "length",
        )


def _body(question: ModelQuestion) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": question.model,
        "stream": True,
        "messages": [
            {"role": "system", "content": question.task},
            *(_message(turn) for turn in question.turns),
        ],
    }
    # Not every server knows a way to forbid calls, so the tools are left out instead.
    if question.tools and not question.no_more_calls:
        body["tools"] = [
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.about,
                    "parameters": dict(tool.takes),
                },
            }
            for tool in question.tools
        ]
    return body


def _message(turn: ModelTurn) -> dict[str, Any]:
    if turn.who == "tool":
        return {"role": "tool", "tool_call_id": turn.call_id, "content": turn.text}
    if turn.who == "person":
        return {"role": "user", "content": turn.text}
    message: dict[str, Any] = {"role": "assistant", "content": turn.text}
    if turn.calls:
        message["tool_calls"] = [
            {
                "id": call.id,
                "type": "function",
                "function": {"name": call.name, "arguments": json.dumps(dict(call.given))},
            }
            for call in turn.calls
        ]
    return message
