"""The model providers that come with phlo: your own server, OpenAI and Claude."""

from __future__ import annotations

from phlo.capabilities.registry import register_capability
from phlo.capabilities.specs import ModelProviderSpec
from phlo.model_providers.chat_completions import ChatCompletions
from phlo.model_providers.messages import Messages


def register_default_model_providers() -> None:
    """Offer them beside the ones that other packages add."""
    for spec in (
        ModelProviderSpec(name="own", provider=ChatCompletions("Your own server")),
        ModelProviderSpec(
            name="openai",
            provider=ChatCompletions("OpenAI", "https://api.openai.com/v1", needs_key=True),
        ),
        ModelProviderSpec(name="anthropic", provider=Messages()),
    ):
        register_capability("model_provider", spec)
