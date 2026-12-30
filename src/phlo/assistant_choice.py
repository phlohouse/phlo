"""Who answers for Flo, as ``phlo assistant use`` changes it.

Two do the work: the writer, for SQL and drafts, and the one in the chat, which is always a
company's model. This works out what ``phlo.yaml`` and the project's secrets have to say
after a change, so that a key only ever goes to the provider it belongs to.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field, replace

from phlo.assistant import CHAT_KEY, KEY
from phlo.config_schema import AssistantConfig


@dataclass(frozen=True, slots=True)
class Who:
    """One model of one provider."""

    provider: str
    model: str
    key: str | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class Choice:
    """Everyone who answers."""

    writer: Who
    chat: Who | None = None
    # Where the writer is, when that is a server of one's own.
    address: str = ""
    # A key that someone saved for the chat before choosing who answers there.
    spare: str | None = field(default=None, repr=False)

    def key_for(self, provider: str) -> str | None:
        """The key that the project has for this provider."""
        found = (who.key for who in (self.writer, self.chat) if who and who.provider == provider)
        return next((key for key in found if key), self.spare)

    def settings(self) -> dict[str, str]:
        """What ``assistant:`` says about it. An empty text is the default."""
        chat, same = self.chat, self.chat and self.chat.provider == self.writer.provider
        return {
            "provider": self.writer.provider,
            "address": self.address,
            "model": self.writer.model,
            "chat_provider": chat.provider if chat and not same else "",
            # Only a model of the same provider can go without saying.
            "chat_model": chat.model
            if chat and not (same and chat.model == self.writer.model)
            else "",
        }

    def secrets(self) -> dict[str, str | None]:
        """The keys, each where the settings look for it. None removes one."""
        chat = self.chat
        other = chat.key if chat and chat.provider != self.writer.provider else self.spare
        return {KEY: self.writer.key, CHAT_KEY: other}


def chosen_now(
    settings: AssistantConfig, secrets: Mapping[str, str], companies: Collection[str]
) -> Choice:
    """What the project has now, on or off."""
    writer = Who(settings.provider, settings.model, secrets.get(KEY))
    chat = None
    if settings.chat_provider and settings.chat_provider != settings.provider:
        chat = Who(settings.chat_provider, settings.chat_model, secrets.get(CHAT_KEY))
    elif settings.provider in companies and (settings.enabled or settings.chat_provider):
        # It answers in the chat too. Off, nobody decided that for whoever comes next.
        chat = replace(writer, model=settings.chat_model or settings.model)
    spare = secrets.get(CHAT_KEY) if chat is None or chat.provider == writer.provider else None
    return Choice(writer, chat, settings.address, spare or None)


def with_own_server(now: Choice, provider: str, address: str, model: str) -> Choice:
    """SQL and drafts from a server here, which gets nobody's key. The chat stays as it is."""
    return Choice(Who(provider, model), now.chat, address, now.spare)


def with_company(now: Choice, who: Who) -> Choice:
    """SQL and drafts from a company, and the chat too unless something else was chosen there."""
    chat, writer = now.chat, now.writer
    # One that it did not get may be for another company, so it is not lost.
    spare = None if who.key == now.spare else now.spare
    if chat is None or (chat.provider == writer.provider and who.provider != writer.provider):
        return Choice(who, who, spare=spare)
    if (chat.provider, chat.model) == (writer.provider, writer.model):
        return Choice(who, who, spare=spare)
    return Choice(who, replace(chat, key=who.key) if chat.provider == who.provider else chat)


def with_chat(now: Choice, who: Who | None) -> Choice:
    """Another one in the chat, or nobody."""
    writer = now.writer
    if who and who.provider == writer.provider:
        writer = replace(writer, key=who.key)
    return Choice(writer, who, now.address)


__all__ = ["Choice", "Who", "chosen_now", "with_chat", "with_company", "with_own_server"]
