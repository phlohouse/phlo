"""Claude, over Anthropic's Messages API.

https://platform.claude.com/docs/en/api/messages
"""

from __future__ import annotations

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

from phlo_api.model_providers import wire

VERSION = "2026-10-21"
# What a thought and a call grow by, as each event brings a piece of them.
_GROWS = {"text_delta": "text", "thinking_delta": "thinking", "signature_delta": "signature"}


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
        blocks: dict[int, dict[str, Any]] = {}
        partial: dict[int, str] = {}
        read = wrote = None
        stopped: str | None = None
        async for event in wire.events(
            endpoint, "/messages", self._headers(endpoint), _body(question)
        ):
            kind = event.get("type")
            if kind == "message_start":
                usage = event["message"].get("usage") or {}
                read = sum(
                    usage.get(name) or 0
                    for name in (
                        "input_tokens",
                        "cache_creation_input_tokens",
                        "cache_read_input_tokens",
                    )
                )
            elif kind == "content_block_start":
                blocks[event["index"]] = dict(event["content_block"])
            elif kind == "content_block_delta":
                index, delta = event["index"], event["delta"]
                if delta["type"] == "input_json_delta":
                    partial[index] = partial.get(index, "") + delta["partial_json"]
                elif part := _GROWS.get(delta["type"]):
                    blocks[index][part] = (blocks[index].get(part) or "") + delta[part]
                    if part == "text":
                        await on_text(delta[part])
            elif kind == "message_delta":
                stopped = event["delta"].get("stop_reason") or stopped
                wrote = (event.get("usage") or {}).get("output_tokens", wrote)
        if stopped == "refusal":
            raise ModelUnavailable("The model does not want to answer this.")
        if stopped == "schema_enforcement_failed":
            raise ModelUnavailable("The model's answer did not have the form that was asked for.")
        for index, block in blocks.items():
            if block["type"] == "tool_use":
                block["input"] = wire.given(partial.get(index, ""))
        said = [blocks[index] for index in sorted(blocks)]
        return ModelAnswer(
            turn=ModelTurn(
                "model",
                "".join(block["text"] for block in said if block["type"] == "text"),
                tuple(
                    ToolCall(block["id"], block["name"], block["input"])
                    for block in said
                    # A call that was cut off may lack half of what it asks for.
                    if block["type"] == "tool_use" and stopped == "tool_use"
                ),
                kept=said,
            ),
            read=read,
            wrote=wrote,
            cut_off=stopped == "max_tokens",
        )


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
