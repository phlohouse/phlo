"""A change of who answers keeps the other one, and a key goes only where it belongs."""

from __future__ import annotations

import pytest

from phlo.assistant import CHAT_KEY, KEY
from phlo.assistant_choice import (
    Choice,
    Who,
    chosen_now,
    with_chat,
    with_company,
    with_own_server,
)
from phlo.config_schema import AssistantConfig

COMPANIES = {"openai", "anthropic"}
HERE = Who("own", "small")
OPENAI = Who("openai", "gpt", "openai-key")
CLAUDE = Who("anthropic", "haiku", "claude-key")


def _now(settings: dict[str, object], **secrets: str) -> Choice:
    return chosen_now(AssistantConfig(**settings), secrets, COMPANIES)


def _read_back(choice: Choice) -> Choice:
    """What the project has once this was saved."""
    settings = {name: value for name, value in choice.settings().items() if value}
    secrets = {name: value for name, value in choice.secrets().items() if value}
    return _now({"enabled": True, **settings}, **secrets)


@pytest.mark.parametrize(
    "choice",
    [
        Choice(HERE, None, "http://localhost:1/v1"),
        Choice(HERE, CLAUDE, "http://localhost:1/v1"),
        Choice(HERE, Who("anthropic", HERE.model, "claude-key"), "http://localhost:1/v1"),
        Choice(OPENAI, OPENAI),
        Choice(OPENAI, Who("openai", "gpt-large", "openai-key")),
        Choice(OPENAI, CLAUDE),
    ],
)
def test_what_is_saved_is_what_was_chosen(choice: Choice) -> None:
    assert _read_back(choice) == choice


def test_a_model_here_gets_no_key_and_the_chat_stays() -> None:
    now = with_own_server(Choice(OPENAI, OPENAI), "own", "http://localhost:1/v1", "small")
    assert now == Choice(HERE, OPENAI, "http://localhost:1/v1")
    assert now.secrets() == {KEY: None, CHAT_KEY: "openai-key"}


def test_a_company_answers_in_the_chat_too_unless_another_one_does() -> None:
    assert with_company(Choice(HERE), OPENAI) == Choice(OPENAI, OPENAI)
    assert with_company(Choice(HERE, CLAUDE), OPENAI) == Choice(OPENAI, CLAUDE)
    # The one before did both, so the new one does.
    assert with_company(Choice(OPENAI, OPENAI), CLAUDE) == Choice(CLAUDE, CLAUDE)


def test_a_new_key_of_a_company_is_for_all_it_does() -> None:
    larger = Who("openai", "gpt-large", "openai-key")
    renewed = Who("openai", "gpt", "new-key")
    assert with_company(Choice(OPENAI, larger), renewed).chat == Who(
        "openai", "gpt-large", "new-key"
    )
    assert with_chat(Choice(OPENAI, OPENAI), renewed).writer.key == "new-key"


def test_no_chat_forgets_its_key() -> None:
    now = with_chat(Choice(HERE, OPENAI, "http://localhost:1/v1"), None)
    assert now.secrets() == {KEY: None, CHAT_KEY: None}
    assert now.settings()["chat_provider"] == ""


def test_a_key_saved_before_choosing_a_company_is_offered_and_not_lost() -> None:
    now = _now({}, **{CHAT_KEY: "early"})
    assert now.key_for("openai") == "early"
    here = with_own_server(now, "own", "http://localhost:1/v1", "small")
    assert here.secrets()[CHAT_KEY] == "early"
    # Another company got a key of its own.
    assert with_company(now, OPENAI).secrets() == {KEY: "openai-key", CHAT_KEY: "early"}
    used = Who("openai", "gpt", "early")
    assert with_company(now, used).secrets() == {KEY: "early", CHAT_KEY: None}
    assert with_chat(here, used).secrets()[CHAT_KEY] == "early"


def test_off_nobody_decided_that_a_company_answers_in_the_chat() -> None:
    settings = {"provider": "openai", "model": "gpt"}
    assert _now(settings).chat is None
    assert _now({"enabled": True, **settings}).chat == Who("openai", "gpt")


def test_a_key_does_not_show_in_a_text() -> None:
    assert "openai-key" not in repr(Choice(OPENAI, OPENAI, spare="openai-key"))
