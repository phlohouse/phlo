"""Claude, over Anthropic's Messages API.

https://platform.claude.com/docs/en/api/messages
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from typing import Any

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

VERSION = "2026-10-21"
_WEB_TOOLS = (
    # These versions work with every model, and run no code to read a page.
    {"type": "web_search_20250305", "name": "web_search", "max_uses": 5},
    {
        "type": "web_fetch_20250910",
        "name": "web_fetch",
        "max_uses": 8,
        "max_content_tokens": 40_000,
        "citations": {"enabled": True},
    },
)
# How often a long look at the web may pause and go on.
_MOST_PAUSES = 5
# What a thought and a call grow by, as each event brings a piece of them.
_GROWS = {"text_delta": "text", "thinking_delta": "thinking", "signature_delta": "signature"}


@dataclass
class _Said:
    """What one request brought."""

    blocks: list[dict[str, Any]] = field(default_factory=list)
    stopped: str | None = None
    read: int | None = None
    wrote: int | None = None


class Messages:
    """A server that takes ``POST /messages``."""

    title = "Claude"
    address = "https://api.anthropic.com/v1"
    needs_key = True

    def _headers(self, endpoint: ModelEndpoint) -> dict[str, str]:
        return {"x-api-key": endpoint.key or "", "anthropic-version": VERSION}

    async def models(self, endpoint: ModelEndpoint) -> list[str]:
        """The models it has, the newest first."""
        found = await wire.fetch(endpoint, "/models?limit=1000", self._headers(endpoint))
        return wire.names(found)

    async def ask(
        self, endpoint: ModelEndpoint, question: ModelQuestion, on_text: OnWords
    ) -> ModelAnswer:
        """Ask once."""
        said = await self._said(endpoint, _body(question), on_text)
        return ModelAnswer(
            turn=ModelTurn(
                "model",
                _text(said.blocks),
                tuple(
                    ToolCall(block["id"], block["name"], block["input"])
                    for block in said.blocks
                    # A call that was cut off may lack half of what it asks for.
                    if block["type"] == "tool_use" and said.stopped == "tool_use"
                ),
                kept=said.blocks,
            ),
            read=said.read,
            wrote=said.wrote,
            cut_off=said.stopped == "max_tokens",
        )

    async def read_web(
        self, endpoint: ModelEndpoint, question: ModelQuestion, on_text: OnWords
    ) -> ModelAnswer:
        """Ask once, with Anthropic's own search and reader of pages."""
        body = _body(replace(question, tools=())) | {"tools": list(_WEB_TOOLS)}
        blocks: list[dict[str, Any]] = []
        read = wrote = 0
        for _ in range(_MOST_PAUSES):
            said = await self._said(endpoint, body, on_text)
            blocks += said.blocks
            read, wrote = read + (said.read or 0), wrote + (said.wrote or 0)
            if said.stopped != "pause_turn":
                break
            # It goes on where it was when it gets its own words back.
            body = body | {
                "messages": [*body["messages"], {"role": "assistant", "content": said.blocks}]
            }
        else:
            raise ModelUnavailable("Looking it up on the web took too long.")
        last = max(
            (at for at, block in enumerate(blocks) if block["type"].endswith("_tool_result")),
            default=-1,
        )
        return ModelAnswer(
            turn=ModelTurn("model", _text(blocks[last + 1 :])),
            read=read,
            wrote=wrote,
            cut_off=said.stopped == "max_tokens",
            pages=tuple(dict.fromkeys(_pages(blocks))),
        )

    async def _said(self, endpoint: ModelEndpoint, body: dict[str, Any], on_text: OnWords) -> _Said:
        blocks: dict[int, dict[str, Any]] = {}
        partial: dict[int, str] = {}
        read = wrote = None
        stopped: str | None = None
        async for event in wire.events(endpoint, "/messages", self._headers(endpoint), body):
            kind = event.get("type")
            if kind == "message_start":
                read = _read(event["message"].get("usage") or {})
            elif kind == "content_block_start":
                blocks[event["index"]] = dict(event["content_block"])
            elif kind == "content_block_delta":
                index, delta = event["index"], event["delta"]
                if delta["type"] == "input_json_delta":
                    partial[index] = partial.get(index, "") + delta["partial_json"]
                elif delta["type"] == "citations_delta":
                    block = blocks[index]
                    block["citations"] = [*(block.get("citations") or []), delta["citation"]]
                elif part := _GROWS.get(delta["type"]):
                    blocks[index][part] = (blocks[index].get(part) or "") + delta[part]
                    if part == "text":
                        await on_text(delta[part])
            elif kind == "message_delta":
                stopped = event["delta"].get("stop_reason") or stopped
                usage = event.get("usage") or {}
                wrote = usage.get("output_tokens", wrote)
                # Pages from the web are read after it started, so they only count here.
                read = max(read or 0, _read(usage))
        if stopped is None:
            raise ModelUnavailable("The connection to the model broke off.")
        if stopped == "model_context_window_exceeded":
            raise ModelUnavailable(
                "This is more than the model can read at once. Start a new chat, or ask for less."
            )
        if stopped == "refusal":
            raise ModelUnavailable("The model does not want to answer this.")
        if stopped == "schema_enforcement_failed":
            raise ModelUnavailable("The model's answer did not have the form that was asked for.")
        for index, block in blocks.items():
            if block["type"] in {"tool_use", "server_tool_use"} and (
                index in partial or "input" not in block
            ):
                block["input"] = wire.given(partial.get(index, ""))
        said = [blocks[index] for index in sorted(blocks)]
        return _Said(said, stopped, read, wrote)


def _read(usage: dict[str, Any]) -> int:
    names = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    return sum(usage.get(name) or 0 for name in names)


def _text(blocks: list[dict[str, Any]]) -> str:
    return "".join(block["text"] for block in blocks if block["type"] == "text")


def _pages(blocks: list[dict[str, Any]]) -> Iterator[WebPage]:
    """The pages that it opened, and those that it quotes."""
    for block in blocks:
        if block["type"] == "web_fetch_tool_result":
            found = block["content"]
            if found.get("type") == "web_fetch_result":
                address = found["url"]
                yield WebPage(address, (found.get("content") or {}).get("title") or address)
        for quoted in block.get("citations") or ():
            if address := quoted.get("url"):
                yield WebPage(address, quoted.get("title") or address)


def _body(question: ModelQuestion) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": question.model,
        "max_tokens": question.longest,
        "stream": True,
        # The same tables are read again with each look-up, at a tenth of the price.
        "cache_control": {"type": "ephemeral"},
        "system": question.task,
        "messages": _messages(question),
    }
    if question.tools:
        body["tools"] = [
            {"name": tool.name, "description": tool.about, "input_schema": dict(tool.takes)}
            for tool in question.tools
        ]
        if question.no_more_calls:
            body["tool_choice"] = {"type": "none"}
    if question.shape:
        body["output_config"] = {"format": {"type": "json_schema", "schema": dict(question.shape)}}
    return body


def _messages(question: ModelQuestion) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    for turn in question.turns:
        if turn.who == "tool":
            result = {"type": "tool_result", "tool_use_id": turn.call_id, "content": turn.text}
            # Every answer to one turn goes back together.
            last = messages[-1] if messages else None
            if last and last["role"] == "user" and isinstance(last["content"], list):
                last["content"].append(result)
                continue
            messages.append({"role": "user", "content": [result]})
        elif turn.who == "person":
            messages.append({"role": "user", "content": turn.text})
        else:
            messages.append({"role": "assistant", "content": turn.kept or turn.text})
    return messages
