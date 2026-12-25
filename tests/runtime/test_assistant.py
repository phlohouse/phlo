"""The model that helps in Observatory is off, and says what it lacks when it is turned on."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from phlo import assistant
from phlo.assistant import AssistantNotReady, installed_providers, ready_assistant
from phlo.project_settings import settings_of, value_of, with_values

_OWN = "assistant: {enabled: true, provider: own, address: 'http://localhost:11434/v1', model: m}\n"


@pytest.fixture(autouse=True)
def _no_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(assistant.KEY, raising=False)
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
        ("{enabled: true, address: 'http://localhost:1/v1'}", "which model answers"),
        ("{enabled: true, provider: elsewhere, model: m}", "No installed package provides"),
        ("{enabled: true, provider: openai, model: m}", "needs a key"),
    ],
)
def test_it_says_what_is_missing(tmp_path: Path, text: str, lacks: str) -> None:
    with pytest.raises(AssistantNotReady, match=lacks):
        ready_assistant(_project(tmp_path, f"assistant: {text}\n"))


def test_one_model_answers_everything_unless_sql_has_its_own(tmp_path: Path) -> None:
    ready = ready_assistant(_project(tmp_path, _OWN))
    assert (ready.model, ready.sql_model, ready.stays_here) == ("m", "m", True)
    ready = ready_assistant(_project(tmp_path, _OWN.replace("model: m", "model: m, sql_model: s")))
    assert (ready.model, ready.sql_model) == ("m", "s")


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
    assert ready_assistant(root).endpoint.address == address
    monkeypatch.setenv("PHLO_HOST_ADDRESS", "host.docker.internal")
    assert ready_assistant(root).endpoint.address == seen


def test_the_settings_page_and_the_command_have_the_same_cards() -> None:
    cards = {
        card.name: card
        for card in settings_of([], model_providers=installed_providers(), containers=False)
        if card.group == "assistant"
    }
    assert value_of({}, cards["assistant.enabled"]) is False
    providers = {choice.value for choice in cards["assistant.provider"].choices}
    assert {"own", "openai", "anthropic"} <= providers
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
    assert (ready.endpoint.address, ready.where) == ("https://models.example/v1", "Ours")
