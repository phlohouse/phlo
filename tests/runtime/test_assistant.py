"""The model that helps in Observatory is off, and says what it lacks when it is turned on."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest

from phlo import assistant
from phlo.assistant import AssistantNotReady, installed_providers, ready_assistant
from phlo.config_schema import AssistantConfig
from phlo.project_settings import settings_of, value_of, with_values

if TYPE_CHECKING:
    from pathlib import Path

_OWN = "assistant: {enabled: true, provider: own, address: 'http://localhost:11434/v1', model: m}\n"


@pytest.fixture(autouse=True)
def _no_key(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (assistant.KEY, assistant.CHAT_KEY):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("PHLO_HOST_ADDRESS", raising=False)


def _project(root: Path, text: str) -> Path:
    (root / "phlo.yaml").write_text(f"name: shop\n{text}")
    return root


def test_a_plain_project_has_it_off(tmp_path: Path) -> None:
    with pytest.raises(AssistantNotReady, match="is off"):
        ready_assistant(_project(tmp_path, ""))


@pytest.mark.parametrize(
    ("text", "lacks"),
    [
        ("{enabled: true, model: m}", "where the model's server is"),
        ("{enabled: true, address: 'http://localhost:1/v1'}", "which model writes SQL and drafts"),
        ("{enabled: true, provider: elsewhere, model: m}", "No installed package provides"),
        ("{enabled: true, provider: openai, model: m}", "needs a key"),
    ],
)
def test_it_says_what_is_missing(tmp_path: Path, text: str, lacks: str) -> None:
    with pytest.raises(AssistantNotReady, match=lacks):
        ready_assistant(_project(tmp_path, f"assistant: {text}\n"))


def test_a_model_of_your_own_writes_and_does_not_chat(tmp_path: Path) -> None:
    ready = ready_assistant(_project(tmp_path, _OWN))
    assert (ready.writer.model, ready.writer.stays_here) == ("m", True)
    assert (ready.chat, ready.chat_lacks) == (None, None)


@pytest.mark.parametrize(
    ("address", "where"),
    [
        ("http://localhost:11434/v1", "your own server"),
        ("http://192.168.1.4:8000/v1", "your own server"),
        ("http://[::1]:8000/v1", "your own server"),
        ("http://ollama:11434/v1", "your own server"),
        ("http://gpu.lan/v1", "your own server"),
        ("https://api.models.example/v1", "api.models.example"),
        ("https://me:secret@8.8.8.8/v1", "8.8.8.8"),
    ],
)
def test_a_server_on_the_internet_is_not_your_own(tmp_path: Path, address: str, where: str) -> None:
    text = f"assistant: {{enabled: true, model: m, address: '{address}'}}\n"
    writer = ready_assistant(_project(tmp_path, text)).writer
    assert (writer.where, writer.stays_here) == (where, where == "your own server")


@pytest.mark.parametrize(
    ("chat", "lacks"),
    [
        ("chat_provider: anthropic, chat_model: c", "Save it as PHLO_ASSISTANT_CHAT_KEY"),
        ("chat_provider: anthropic", "which model answers in the chat"),
        ("chat_provider: own", "needs a hosted model"),
        ("chat_provider: elsewhere", "provides assistant.chat_provider"),
    ],
)
def test_sql_works_while_the_chat_lacks_something(tmp_path: Path, chat: str, lacks: str) -> None:
    ready = ready_assistant(_project(tmp_path, _OWN.replace("model: m", f"model: m, {chat}")))
    assert ready.writer.model == "m"
    assert ready.chat is None
    assert ready.chat_lacks
    assert lacks in ready.chat_lacks


def test_a_key_goes_only_to_its_own_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(assistant.CHAT_KEY, "for-the-chat")
    more = "model: m, chat_provider: anthropic, chat_model: c"
    ready = ready_assistant(_project(tmp_path, _OWN.replace("model: m", more)))
    assert ready.chat
    assert (ready.chat.model, ready.chat.where, ready.chat.endpoint.key) == (
        "c",
        "Claude",
        "for-the-chat",
    )
    assert ready.writer.endpoint.key is None


def test_a_hosted_model_does_everything(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(assistant.KEY, "one")
    text = "assistant: {enabled: true, provider: openai, model: m}\n"
    ready = ready_assistant(_project(tmp_path, text))
    assert ready.chat == ready.writer
    ready = ready_assistant(
        _project(
            tmp_path, text.replace("model: m", "model: m, chat_provider: openai, chat_model: c")
        )
    )
    assert ready.chat
    assert (ready.chat.model, ready.chat.endpoint.key) == ("c", "one")


@pytest.mark.parametrize(
    ("address", "seen"),
    [
        ("http://localhost:11434/v1", "http://host.docker.internal:11434/v1"),
        ("http://127.0.0.1/v1", "http://host.docker.internal/v1"),
        ("http://models.lan:8000/v1", "http://models.lan:8000/v1"),
    ],
)
def test_a_container_reaches_a_model_on_its_computer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, address: str, seen: str
) -> None:
    root = _project(tmp_path, _OWN.replace("http://localhost:11434/v1", address))
    assert ready_assistant(root).writer.endpoint.address == address
    monkeypatch.setenv("PHLO_HOST_ADDRESS", "host.docker.internal")
    assert ready_assistant(root).writer.endpoint.address == seen


def test_a_process_reaches_a_model_in_a_container_by_its_port(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    address = "http://ollama:11434/v1"
    root = _project(tmp_path, _OWN.replace("http://localhost:11434/v1", address))
    ports = {("ollama", 11434): SimpleNamespace(port=11435)}
    stack = SimpleNamespace(published_port=lambda host, port: ports.get((host, port)))
    monkeypatch.setattr("phlo.connect.context.load_context", lambda _root: stack)
    monkeypatch.setattr("phlo.config.network.inside_container", lambda: False)
    assert ready_assistant(root).writer.endpoint.address == "http://localhost:11435/v1"
    # Another container of the stack knows it by its name.
    monkeypatch.setenv("PHLO_HOST_ADDRESS", "host.docker.internal")
    assert ready_assistant(root).writer.endpoint.address == address
    # A name on the network that is no service stays what it is.
    monkeypatch.delenv("PHLO_HOST_ADDRESS")
    ports.clear()
    assert ready_assistant(root).writer.endpoint.address == address


def test_the_settings_page_and_the_command_have_the_same_cards() -> None:
    cards = {
        card.name: card
        for card in settings_of([], model_providers=installed_providers(), containers=False)
        if card.group == "assistant"
    }
    assert value_of({}, cards["assistant.enabled"]) is False
    providers = {choice.value for choice in cards["assistant.provider"].choices}
    assert {"own", "openai", "anthropic"} <= providers
    # Nobody can choose their own server for the chat.
    chats = {choice.value for choice in cards["assistant.chat_provider"].choices}
    assert chats == providers - {"own"} | {""}
    changed = with_values({}, cards, {"assistant.enabled": True, "assistant.model": "m"})
    assert changed == {"assistant": {"enabled": True, "model": "m"}}
    # Without an installed provider there is nothing to turn on.
    assert not [c for c in settings_of([], containers=False) if c.group == "assistant"]


def test_a_file_that_cannot_be_read_turns_it_off(tmp_path: Path) -> None:
    for text in ("assistant: {enabled: yes please}\n", "assistant: [\n"):
        with pytest.raises(AssistantNotReady, match="cannot be read"):
            ready_assistant(_project(tmp_path, text))


def test_a_provider_from_another_package_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = SimpleNamespace(title="Ours", address="https://models.example/v1", needs_key=False)
    monkeypatch.setattr(
        assistant, "installed_providers", lambda: [SimpleNamespace(name="ours", provider=provider)]
    )
    ready = ready_assistant(
        _project(tmp_path, "assistant: {enabled: true, provider: ours, model: m}\n")
    )
    assert (ready.writer.endpoint.address, ready.writer.where) == (
        "https://models.example/v1",
        "Ours",
    )


@pytest.mark.parametrize("address", ["localhost:11434", "http://", "http://my server/v1"])
def test_an_address_that_is_none_is_refused_in_words(address: str) -> None:
    with pytest.raises(ValueError, match="starts with http:// or https://"):
        AssistantConfig(address=address)
    assert AssistantConfig(address="http://localhost:11434/v1").address
