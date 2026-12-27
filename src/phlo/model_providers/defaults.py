"""Registers the model providers that come with phlo."""

from __future__ import annotations

from phlo.capabilities.registry import register_capability
from phlo.capabilities.specs import ModelProviderSpec
from phlo.model_providers.chat_completions import ChatCompletions
from phlo.model_providers.messages import Messages
from phlo.model_providers.responses import Responses


def register_default_model_providers() -> None:
    """Offer them beside the ones that other packages add."""
    for spec in (
        ModelProviderSpec(name="own", provider=ChatCompletions("Your own server")),
        ModelProviderSpec(
            name="openai",
            provider=Responses(),
            key_page="https://platform.openai.com/api-keys",
            suggests="gpt-6-luna",
        ),
        ModelProviderSpec(
            name="anthropic",
            provider=Messages(),
            key_page="https://platform.claude.com/settings/keys",
            suggests="claude-haiku-5-5",
        ),
    ):
        register_capability("model_provider", spec)
