"""The model providers against stand-ins that speak each server's protocol."""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from phlo.capabilities.model_providers import (
    ModelAnswer,
    ModelEndpoint,
    ModelProvider,
    ModelQuestion,
    ModelTool,
    ModelTurn,
    ModelUnavailable,
    ToolCall,
    WebPage,
    WebReader,
)
from phlo.model_providers.chat_completions import ChatCompletions
from phlo.model_providers.messages import Messages
from phlo.model_providers.responses import Responses

KEY = "a-key-for-tests"
OWN = ChatCompletions("Your own server")
COMPANY = ChatCompletions("A company", address="https://api.example.com/v1", needs_key=True)
OPENAI = Responses()
CLAUDE = Messages()
TOOL = ModelTool("look", "Looks.", {"type": "object", "properties": {}, "required": []})


@dataclass
class StandIn:
    """A server that answers with what a test gives it, and remembers what it was asked."""

    address: str = ""
    asked: list[tuple[str, dict[str, str], dict[str, Any]]] = field(default_factory=list)
    # Status and body for each request, in order. The last one is used again.
    answers: list[tuple[int, Any]] = field(default_factory=list)

    def next(self) -> tuple[int, Any]:
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]


@pytest.fixture
def server() -> Iterator[StandIn]:
    held = StandIn()

    class Handler(BaseHTTPRequestHandler):
        def _answer(self) -> None:
            length = int(self.headers.get("content-length", 0))
            body = json.loads(self.rfile.read(length) or b"{}")
            headers = {name.lower(): value for name, value in self.headers.items()}
            held.asked.append((self.path, headers, body))
            status, said = held.next()
            events = isinstance(said, list)
            data = (
                "".join(f"data: {json.dumps(event)}\n\n" for event in said)
                if events
                else json.dumps(said)
            ).encode()
            self.send_response(status)
            self.send_header("content-type", "text/event-stream" if events else "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = _answer

        def log_message(self, format: str, *args: Any) -> None:
            pass

    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=http.serve_forever, args=(0.01,), daemon=True).start()
    held.address = f"http://127.0.0.1:{http.server_port}/v1"
    yield held
    http.shutdown()
    http.server_close()


def _ask(
    provider: ModelProvider, server: StandIn, question: ModelQuestion | None = None
) -> tuple[ModelAnswer, list[str]]:
    pieces: list[str] = []

    async def on_text(piece: str) -> None:
        pieces.append(piece)

    question = question or ModelQuestion("m", "Be short.", [ModelTurn("person", "Hello?")])
    endpoint = ModelEndpoint(server.address, KEY)
    return asyncio.run(provider.ask(endpoint, question, on_text)), pieces


def _choice(delta: dict[str, Any], finish: str | None = None) -> dict[str, Any]:
    return {"choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}


def _claude(blocks: list[tuple[dict[str, Any], list[dict[str, Any]]]], stop: str) -> list[Any]:
    events: list[Any] = [
        {
            "type": "message_start",
            "message": {"usage": {"input_tokens": 7, "cache_read_input_tokens": 100}},
        }
    ]
    for index, (block, deltas) in enumerate(blocks):
        events.append({"type": "content_block_start", "index": index, "content_block": block})
        events += [
            {"type": "content_block_delta", "index": index, "delta": delta} for delta in deltas
        ]
        events.append({"type": "content_block_stop", "index": index})
    events.append(
        {"type": "message_delta", "delta": {"stop_reason": stop}, "usage": {"output_tokens": 5}}
    )
    return [*events, {"type": "message_stop"}]


def _claude_says(*pieces: str, stop: str = "end_turn") -> list[Any]:
    return _claude(
        [({"type": "text", "text": ""}, [{"type": "text_delta", "text": item} for item in pieces])],
        stop,
    )


def test_chat_completions_arrive_piece_by_piece(server: StandIn) -> None:
    server.answers = [
        (
            200,
            [
                _choice({"role": "assistant", "content": ""}),
                _choice({"content": "Hell"}),
                _choice({"content": "o"}, "stop"),
                {"choices": [], "usage": {"prompt_tokens": 9, "completion_tokens": 2}},
            ],
        )
    ]
    answer, pieces = _ask(COMPANY, server)
    assert (answer.turn.text, pieces) == ("Hello", ["Hell", "o"])
    assert (answer.read, answer.wrote, answer.cut_off) == (9, 2, False)
    path, headers, body = server.asked[0]
    assert (path, headers["authorization"]) == ("/v1/chat/completions", f"Bearer {KEY}")
    assert body["messages"] == [
        {"role": "system", "content": "Be short."},
        {"role": "user", "content": "Hello?"},
    ]
    assert body["max_completion_tokens"] == 8000
    assert "max_tokens" not in body


def test_claude_arrives_piece_by_piece(server: StandIn) -> None:
    server.answers = [(200, _claude_says("Hell", "o"))]
    shape = {"type": "object", "properties": {}, "required": []}
    question = ModelQuestion("m", "Be short.", [ModelTurn("person", "Hello?")], shape=shape)
    answer, pieces = _ask(CLAUDE, server, question)
    assert (answer.turn.text, pieces) == ("Hello", ["Hell", "o"])
    # What came from its cache was read too.
    assert (answer.read, answer.wrote, answer.cut_off) == (107, 5, False)
    path, headers, body = server.asked[0]
    assert (path, headers["x-api-key"]) == ("/v1/messages", KEY)
    assert headers["anthropic-version"]
    assert body["system"] == "Be short."
    assert body["messages"] == [{"role": "user", "content": "Hello?"}]
    assert body["output_config"] == {"format": {"type": "json_schema", "schema": shape}}
    # The newest models refuse every request that sets one of these.
    assert not {"temperature", "top_p", "top_k", "thinking"} & set(body)


def test_a_look_up_goes_back_over_chat_completions(server: StandIn) -> None:
    server.answers = [
        (
            200,
            [
                _choice(
                    {
                        "tool_calls": [
                            {"index": 0, "id": "c1", "function": {"name": "look", "arguments": ""}}
                        ]
                    }
                ),
                _choice({"tool_calls": [{"index": 0, "function": {"arguments": '{"at": '}}]}),
                _choice({"tool_calls": [{"index": 0, "function": {"arguments": '"x"}'}}]}),
                _choice({}, "tool_calls"),
            ],
        )
    ]
    asked = ModelTurn("person", "Look")
    first, _ = _ask(COMPANY, server, ModelQuestion("m", "t", [asked], tools=[TOOL]))
    assert first.turn.calls == (ToolCall("c1", "look", {"at": "x"}),)
    assert server.asked[0][2]["tools"][0]["function"]["name"] == "look"

    turns = [asked, first.turn, ModelTurn("tool", "It is x.", call_id="c1")]
    _ask(COMPANY, server, ModelQuestion("m", "t", turns, tools=[TOOL], no_more_calls=True))
    body = server.asked[1][2]
    assert "tools" not in body
    assert body["messages"][2]["tool_calls"][0] == {
        "id": "c1",
        "type": "function",
        "function": {"name": "look", "arguments": '{"at": "x"}'},
    }
    assert body["messages"][3] == {"role": "tool", "tool_call_id": "c1", "content": "It is x."}


def _openai(*items: dict[str, Any], why: str | None = None) -> list[Any]:
    """OpenAI's events for an answer that is made of these items."""
    events: list[Any] = [{"type": "response.created", "response": {}}]
    for item in items:
        for part in item.get("content") or ():
            events += [
                {"type": "response.output_text.delta", "delta": piece} for piece in part["text"]
            ]
        events.append({"type": "response.output_item.done", "item": item})
    ended: dict[str, Any] = {"usage": {"input_tokens": 9, "output_tokens": 2}}
    if why:
        ended["incomplete_details"] = {"reason": why}
    kind = "incomplete" if why else "completed"
    return [*events, {"type": f"response.{kind}", "response": ended}]


def _openai_says(text: str) -> dict[str, Any]:
    return {
        "type": "message",
        "role": "assistant",
        "content": [{"type": "output_text", "text": text}],
    }


_OPENAI_LOOKS = {
    "type": "function_call",
    "id": "fc_1",
    "call_id": "c1",
    "name": "look",
    "arguments": '{"at": "x"}',
}


def test_openai_arrives_piece_by_piece(server: StandIn) -> None:
    server.answers = [(200, _openai(_openai_says("Hi")))]
    shape = {"type": "object", "properties": {}, "required": []}
    question = ModelQuestion("m", "Be short.", [ModelTurn("person", "Hello?")], shape=shape)
    answer, pieces = _ask(OPENAI, server, question)
    assert (answer.turn.text, pieces) == ("Hi", ["H", "i"])
    assert (answer.read, answer.wrote, answer.cut_off) == (9, 2, False)
    path, headers, body = server.asked[0]
    assert (path, headers["authorization"]) == ("/v1/responses", f"Bearer {KEY}")
    assert (body["instructions"], body["store"]) == ("Be short.", False)
    assert body["input"] == [{"role": "user", "content": "Hello?"}]
    assert body["text"]["format"]["schema"] == shape
    # Its thoughts count too.
    assert body["max_output_tokens"] > question.longest


def test_a_look_up_goes_back_to_openai_with_its_thoughts(server: StandIn) -> None:
    sealed = {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "sealed"}
    unsealed = {"type": "reasoning", "id": "rs_2", "summary": []}
    server.answers = [(200, _openai(sealed, unsealed, _OPENAI_LOOKS))]
    asked = ModelTurn("person", "Look")
    first, _ = _ask(OPENAI, server, ModelQuestion("m", "t", [asked], tools=[TOOL]))
    assert first.turn.calls == (ToolCall("c1", "look", {"at": "x"}),)
    assert server.asked[0][2]["tools"][0]["name"] == "look"
    assert "tool_choice" not in server.asked[0][2]

    turns = [asked, first.turn, ModelTurn("tool", "It is x.", call_id="c1")]
    _ask(OPENAI, server, ModelQuestion("m", "t", turns, tools=[TOOL], no_more_calls=True))
    body = server.asked[1][2]
    assert body["tool_choice"] == "none"
    assert body["input"][1:] == [
        sealed,
        _OPENAI_LOOKS,
        {"type": "function_call_output", "call_id": "c1", "output": "It is x."},
    ]


def test_openai_reads_what_was_said_before(server: StandIn) -> None:
    """A chat that goes on later has the words, and not what OpenAI sent with them."""
    server.answers = [(200, _openai(_openai_says("Hi")))]
    turns = [
        ModelTurn("person", "One"),
        ModelTurn("model", "Two", (ToolCall("c1", "look", {"at": "x"}),)),
        ModelTurn("tool", "x", call_id="c1"),
        ModelTurn("person", "Three"),
    ]
    _ask(OPENAI, server, ModelQuestion("m", "t", turns))
    assert server.asked[0][2]["input"][1:3] == [
        {"role": "assistant", "content": "Two"},
        {"type": "function_call", "call_id": "c1", "name": "look", "arguments": '{"at": "x"}'},
    ]


def test_an_openai_model_that_does_not_think_first(server: StandIn) -> None:
    refused = {"error": {"message": "Unsupported parameter: 'reasoning.effort'"}}
    server.answers = [(400, refused), (200, _openai(_openai_says("Yes")))]
    assert _ask(OPENAI, server)[0].turn.text == "Yes"
    first, second = (body for _, _, body in server.asked)
    assert set(first) - set(second) == {"reasoning", "include"}


def test_the_models_of_openai_that_answer_questions(server: StandIn) -> None:
    listed = [
        {"id": "gpt-5.6", "created": 1},
        {"id": "text-embedding-4", "created": 4},
        {"id": "gpt-6-luna", "created": 3},
        {"id": "gpt-6-astra", "created": 3},
    ]
    server.answers = [(200, {"data": listed})]
    found = asyncio.run(OPENAI.models(ModelEndpoint(server.address, KEY)))
    assert found == ["gpt-6-astra", "gpt-6-luna", "gpt-5.6"]


def test_a_look_up_goes_back_to_claude_with_its_thoughts(server: StandIn) -> None:
    thought = {"type": "thinking", "thinking": "", "signature": ""}
    server.answers = [
        (
            200,
            _claude(
                [
                    (thought, [{"type": "signature_delta", "signature": "signed"}]),
                    *(
                        (
                            {"type": "tool_use", "id": f"c{number}", "name": "look", "input": {}},
                            [
                                {"type": "input_json_delta", "partial_json": '{"at": '},
                                {"type": "input_json_delta", "partial_json": '"x"}'},
                            ],
                        )
                        for number in (1, 2)
                    ),
                ],
                "tool_use",
            ),
        )
    ]
    asked = ModelTurn("person", "Look")
    first, _ = _ask(CLAUDE, server, ModelQuestion("m", "t", [asked], tools=[TOOL]))
    assert [call.given for call in first.turn.calls] == [{"at": "x"}, {"at": "x"}]
    assert "tool_choice" not in server.asked[0][2]

    turns = [
        asked,
        first.turn,
        ModelTurn("tool", "One.", call_id="c1"),
        ModelTurn("tool", "Two.", call_id="c2"),
    ]
    _ask(CLAUDE, server, ModelQuestion("m", "t", turns, tools=[TOOL], no_more_calls=True))
    body = server.asked[1][2]
    # It refuses calls in the conversation without the tools they are of.
    assert (body["tools"][0]["name"], body["tool_choice"]) == ("look", {"type": "none"})
    assert body["messages"][1]["content"][0] == {
        "type": "thinking",
        "thinking": "",
        "signature": "signed",
    }
    assert body["messages"][2] == {
        "role": "user",
        "content": [
            {"type": "tool_result", "tool_use_id": "c1", "content": "One."},
            {"type": "tool_result", "tool_use_id": "c2", "content": "Two."},
        ],
    }


def _read_web(provider: WebReader, server: StandIn) -> ModelAnswer:
    async def on_text(_: str) -> None:
        return None

    question = ModelQuestion("m", "Look it up.", [ModelTurn("person", "How?")], tools=[TOOL])
    return asyncio.run(provider.read_web(ModelEndpoint(server.address, KEY), question, on_text))


def test_claude_reads_the_web_and_goes_on_after_a_pause(server: StandIn) -> None:
    search = {"type": "server_tool_use", "id": "s1", "name": "web_search"}
    found = {
        "type": "web_search_tool_result",
        "tool_use_id": "s1",
        "content": [{"type": "web_search_result", "url": "https://a.example", "title": "A"}],
    }
    first = _claude(
        [
            ({"type": "text", "text": ""}, [{"type": "text_delta", "text": "I look. "}]),
            (search, [{"type": "input_json_delta", "partial_json": '{"query": "api"}'}]),
            (found, []),
        ],
        "pause_turn",
    )
    opened = {
        "type": "web_fetch_tool_result",
        "tool_use_id": "s2",
        "content": {
            "type": "web_fetch_result",
            "url": "https://a.example/api",
            "content": {"type": "document", "title": "The API"},
        },
    }
    failed = {
        "type": "web_fetch_tool_result",
        "tool_use_id": "s3",
        "content": {"type": "web_fetch_tool_result_error", "error_code": "url_not_accessible"},
    }
    quote = {"type": "web_search_result_location", "url": "https://a.example", "title": "A"}
    second = _claude(
        [
            (opened, []),
            (failed, []),
            (
                {"type": "text", "text": ""},
                [
                    {"type": "text_delta", "text": "With a count."},
                    {"type": "citations_delta", "citation": quote},
                ],
            ),
        ],
        "end_turn",
    )
    # What it read on the way is only counted at the end.
    second[-2]["usage"]["input_tokens"] = 900
    server.answers = [(200, first), (200, second)]
    answer = _read_web(CLAUDE, server)
    assert answer.turn.text == "With a count."
    assert answer.pages == (
        WebPage("https://a.example/api", "The API"),
        WebPage("https://a.example", "A"),
    )
    assert (answer.read, answer.wrote) == (107 + 900, 10)
    asked, again = (body for _, _, body in server.asked)
    # Whoever reads strangers' pages has nothing but the web.
    assert [tool["name"] for tool in asked["tools"]] == ["web_search", "web_fetch"]
    assert again["messages"][1]["role"] == "assistant"
    assert again["messages"][1]["content"][1:] == [search | {"input": {"query": "api"}}, found]


def test_claude_does_not_read_the_web_for_ever(server: StandIn) -> None:
    server.answers = [(200, _claude_says("Still", stop="pause_turn"))]
    with pytest.raises(ModelUnavailable, match="took too long"):
        _read_web(CLAUDE, server)


def test_openai_reads_the_web(server: StandIn) -> None:
    says = _openai_says("With a count.")
    says["content"][0]["annotations"] = [
        {"type": "url_citation", "url": "https://a.example/api", "title": "The API"}
    ]

    def looks(**action: Any) -> dict[str, Any]:
        return {"type": "web_search_call", "status": "completed", "action": action}

    server.answers = [
        (
            200,
            _openai(
                looks(type="search", queries=["api"]),
                _openai_says("I look."),
                looks(type="open_page", url="https://a.example/api"),
                looks(type="open_page", url="https://b.example"),
                says,
            ),
        )
    ]
    answer = _read_web(OPENAI, server)
    assert answer.turn.text == "With a count."
    assert answer.pages == (
        WebPage("https://a.example/api", "The API"),
        WebPage("https://b.example", "https://b.example"),
    )
    assert server.asked[0][2]["tools"] == [{"type": "web_search"}]


def test_a_server_of_your_own_has_no_web() -> None:
    assert isinstance(OPENAI, WebReader) and isinstance(CLAUDE, WebReader)
    assert not isinstance(OWN, WebReader)


def test_a_call_that_was_cut_off_is_not_made(server: StandIn) -> None:
    call = {"type": "tool_use", "id": "c1", "name": "look", "input": {}}
    server.answers = [
        (200, _claude([(call, [{"type": "input_json_delta", "partial_json": "{"}])], "max_tokens"))
    ]
    answer, _ = _ask(CLAUDE, server)
    assert (answer.turn.calls, answer.cut_off) == ((), True)


def test_a_call_of_openai_that_was_cut_off_is_not_made(server: StandIn) -> None:
    server.answers = [(200, _openai(_OPENAI_LOOKS | {"arguments": '{"a'}, why="max_output_tokens"))]
    answer, _ = _ask(OPENAI, server)
    assert (answer.turn.calls, answer.cut_off) == ((), True)


def test_a_call_over_chat_completions_that_was_cut_off_is_not_made(server: StandIn) -> None:
    call = {"index": 0, "id": "c1", "function": {"name": "look", "arguments": '{"a'}}
    server.answers = [(200, [_choice({"tool_calls": [call]}), _choice({}, "length")])]
    answer, _ = _ask(COMPANY, server)
    assert (answer.turn.calls, answer.cut_off) == ((), True)


@pytest.mark.parametrize(
    ("status", "said"),
    [
        (400, "You have reached your specified API usage limits. You will regain access soon."),
        (400, "Your credit balance is too low to access the Anthropic API."),
        (429, "You exceeded your current quota, please check your plan and billing details."),
    ],
)
def test_an_account_that_may_not_spend_more_is_not_the_question(
    server: StandIn, status: int, said: str
) -> None:
    server.answers = [(status, {"error": {"message": said}})]
    with pytest.raises(ModelUnavailable, match="The account that pays for the model") as refused:
        _ask(CLAUDE, server)
    assert said in str(refused.value)


def test_an_own_server_can_do_without_what_it_does_not_know(server: StandIn) -> None:
    server.answers = [(400, {"error": "unknown field"}), (200, [_choice({"content": "Yes"})])]
    answer, _ = _ask(OWN, server)
    # It does not count either, which is not the same as nothing.
    assert (answer.turn.text, answer.read) == ("Yes", None)
    first, second = (body for _, _, body in server.asked)
    assert first["reasoning_effort"] == "none"
    assert set(second) == {"model", "stream", "messages"}


@pytest.mark.parametrize("provider", [OWN, OPENAI, CLAUDE], ids=["own", "openai", "claude"])
@pytest.mark.parametrize(
    ("status", "words"),
    [
        (401, "did not accept the key"),
        (404, "does not have that model"),
        (429, "too many questions"),
        (529, "a problem of its own"),
    ],
)
def test_a_refusal_says_why_without_the_key(
    server: StandIn, provider: ModelProvider, status: int, words: str
) -> None:
    server.answers = [(status, {"error": {"message": f"No, {KEY} is wrong"}})]
    with pytest.raises(ModelUnavailable, match=words) as refused:
        _ask(provider, server)
    assert KEY not in str(refused.value)
    assert "(the key)" in str(refused.value)


@pytest.mark.parametrize(
    ("provider", "events", "words"),
    [
        (COMPANY, [_choice({"refusal": "No"})], "does not want"),
        (COMPANY, [_choice({}, "content_filter")], "stopped this answer"),
        (OPENAI, [{"type": "response.refusal.delta", "delta": "No"}], "does not want"),
        (OPENAI, _openai(why="content_filter"), "stopped this answer"),
        (OPENAI, [{"type": "error", "code": "x", "message": "Overloaded"}], "Overloaded"),
        (OPENAI, [{"type": "response.failed", "response": {"error": {"message": "Bad"}}}], "Bad"),
        (OPENAI, [{"type": "response.created"}], "broke off"),
        (CLAUDE, _claude_says(stop="refusal"), "does not want"),
        (CLAUDE, _claude_says(stop="schema_enforcement_failed"), "did not have the form"),
        (
            CLAUDE,
            _claude_says(stop="model_context_window_exceeded"),
            "more than the model can read",
        ),
        (CLAUDE, _claude_says("Half")[:-2], "broke off"),
        (CLAUDE, [{"type": "error", "error": {"message": "Overloaded"}}], "Overloaded"),
    ],
)
def test_an_answer_that_is_none(
    server: StandIn, provider: ModelProvider, events: list[Any], words: str
) -> None:
    server.answers = [(200, events)]
    with pytest.raises(ModelUnavailable, match=words):
        _ask(provider, server)


def test_a_key_never_follows_to_another_address(server: StandIn) -> None:
    server.answers = [(302, {})]
    with pytest.raises(ModelUnavailable, match="did not take the question"):
        _ask(OWN, server)
    assert len(server.asked) == 1


@pytest.mark.parametrize("provider", [OWN, CLAUDE], ids=["own", "claude"])
def test_the_models_it_has(server: StandIn, provider: ModelProvider) -> None:
    server.answers = [(200, {"data": [{"id": "a"}, {"id": "b"}, {"name": "no id"}]})]
    assert asyncio.run(provider.models(ModelEndpoint(server.address, KEY))) == ["a", "b"]
    assert server.asked[0][0].startswith("/v1/models")


def test_nothing_there() -> None:
    with pytest.raises(ModelUnavailable, match="Nothing answers at http://127.0.0.1:9/v1"):
        asyncio.run(OWN.models(ModelEndpoint("http://127.0.0.1:9/v1")))
