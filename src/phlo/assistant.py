"""The language model that helps in Observatory, from ``assistant:`` in ``phlo.yaml``.

It is off until a project turns it on. ``phlo assistant use`` sets all of this up, on this
computer or with a company::

    assistant:
      enabled: true
      provider: own
      address: http://localhost:11434/v1
      model: qwen3.5:9b

``provider`` is an installed ``model_provider`` capability. It writes SQL and
drafts. The chat takes a hosted provider: ``chat_provider``, or ``provider`` when
that is a hosted one. A key, where one is needed, is the project secret
``PHLO_ASSISTANT_KEY``, or ``PHLO_ASSISTANT_CHAT_KEY`` for a ``chat_provider`` of
its own, and never in ``phlo.yaml``.
"""

from __future__ import annotations

import ipaddress
import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

import yaml

from phlo.capabilities.model_providers import ModelEndpoint, ModelProvider, is_hosted
from phlo.config.project_file import read_project_document
from phlo.config.secret_references import SecretReferenceError, project_secret_lookup
from phlo.config_schema import AssistantConfig

if TYPE_CHECKING:
    from pathlib import Path

    from phlo.capabilities.specs import ModelProviderSpec

KEY = "PHLO_ASSISTANT_KEY"
CHAT_KEY = "PHLO_ASSISTANT_CHAT_KEY"


class AssistantNotReady(RuntimeError):
    """It is off, or lacks something. The message says what to do, and is safe to show."""


# Names that only a private network gives out.
_NEAR_NAMES = (".localhost", ".local", ".internal", ".lan", ".home.arpa")


def _host(address: str) -> str:
    try:
        return urlsplit(address).hostname or address
    except ValueError:
        return address


def _is_near(host: str) -> bool:
    """Whether ``host`` can only be this computer or one on its own network.

    A company can offer the same kind of server on the internet, and the name of the
    provider does not say so. A name on the internet has a dot in it.
    """
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return "." not in host or host.lower().rstrip(".").endswith(_NEAR_NAMES)
    return address.is_private or address.is_loopback or address.is_link_local


@dataclass(frozen=True)
class Answerer:
    """One model of one provider, ready to be asked."""

    # As the settings call the provider.
    name: str
    provider: ModelProvider
    endpoint: ModelEndpoint
    model: str

    @property
    def stays_here(self) -> bool:
        """Whether questions go to a server on this computer or its own network."""
        return not is_hosted(self.provider) and _is_near(_host(self.endpoint.address))

    @property
    def where(self) -> str:
        """Who gets to see the questions."""
        if self.stays_here:
            return "your own server"
        return self.provider.title if is_hosted(self.provider) else _host(self.endpoint.address)


@dataclass(frozen=True)
class Assistant:
    """The models of a project, ready to be asked."""

    settings: AssistantConfig
    # Writes SQL and drafts.
    writer: Answerer
    # Answers in the chat. None when the project has nobody for that, or it lacks something.
    chat: Answerer | None = None
    # What the chat lacks, when the project did choose who answers there.
    chat_lacks: str | None = None


def installed_providers() -> list[ModelProviderSpec]:
    """The model providers of every installed package."""
    from phlo.capabilities.registry import get_capability_registry

    registry = get_capability_registry()
    if not registry.list("model_provider"):
        from phlo.application.discovery import discover_capabilities

        discover_capabilities()
    return list(registry.list("model_provider"))


def assistant_settings(root: Path) -> AssistantConfig:
    """``assistant:`` as ``phlo.yaml`` has it now.

    The project's model is kept for as long as a process lives. Whoever turns this off, or stops
    showing it rows, must not have to wait for that.
    """
    try:
        return AssistantConfig.model_validate(read_project_document(root).get("assistant") or {})
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise AssistantNotReady("The project's settings cannot be read.") from exc


def _from_here(root: Path, address: str) -> str:
    """The address as this process reaches it.

    A container is not on its computer's localhost, and only containers know a service of the
    stack by its name.
    """
    from phlo.config.network import inside_container
    from phlo.config.process import get_process_settings

    computer = get_process_settings().phlo_host_address
    try:
        url = urlsplit(address)
        host, port = url.hostname, url.port
    except ValueError:
        return address
    if host in {"localhost", "127.0.0.1", "::1"}:
        if not computer:
            return address
        host = computer
    elif host and "." not in host and port and not computer and not inside_container():
        from phlo.connect.context import load_context

        published = load_context(root).published_port(host, port)
        if published is None:
            return address
        host, port = "localhost", published.port
    else:
        return address
    who, at, _ = url.netloc.rpartition("@")
    return url._replace(netloc=f"{who}{at}{host}{f':{port}' if port else ''}").geturl()


def ready_assistant(root: Path) -> Assistant:
    """The project's models. Raises :class:`AssistantNotReady` with what is missing."""
    settings = assistant_settings(root)
    if not settings.enabled:
        raise AssistantNotReady("Ask phlo is off. An admin can turn it on in Settings.")
    return configured_assistant(root, settings)


def configured_assistant(root: Path, settings: AssistantConfig) -> Assistant:
    """The models that these settings describe, on or off."""
    writer = answerer_of(root, settings)
    if not chat_is_chosen(settings):
        return Assistant(settings, writer)
    try:
        return Assistant(settings, writer, answerer_of(root, settings, chat=True))
    except AssistantNotReady as exc:
        return Assistant(settings, writer, chat_lacks=str(exc))


def chat_is_chosen(settings: AssistantConfig) -> bool:
    """Whether these settings have somebody for the chat, ready or not."""
    if settings.chat_provider:
        return True
    provider = _provider(settings.provider)
    return provider is not None and is_hosted(provider)


def _provider(name: str) -> ModelProvider | None:
    return next((spec.provider for spec in installed_providers() if spec.name == name), None)


def answerer_of(
    root: Path, settings: AssistantConfig, *, chat: bool = False, model_needed: bool = True
) -> Answerer:
    """Who writes SQL and drafts, or answers in the chat. Raises :class:`AssistantNotReady`."""
    name = (settings.chat_provider if chat else "") or settings.provider
    setting = "assistant.chat_provider" if chat and settings.chat_provider else "assistant.provider"
    provider = _provider(name)
    if provider is None:
        known = ", ".join(sorted(spec.name for spec in installed_providers())) or "none"
        raise AssistantNotReady(
            f"No installed package provides {setting} {name!r} (installed: {known})."
        )
    if chat and not is_hosted(provider):
        raise AssistantNotReady(
            "The chat needs a hosted model, such as one from OpenAI or Anthropic."
        )
    address = provider.address or _from_here(root, settings.address)
    if not address:
        raise AssistantNotReady("Settings do not say yet where the model's server is.")
    same = name == settings.provider
    model = (settings.chat_model if chat else "") or (settings.model if same else "")
    if model_needed and not model:
        who = "answers in the chat" if chat else "writes SQL and drafts"
        raise AssistantNotReady(f"Settings do not say yet which model {who}.")
    # A key only ever goes to the provider that it was saved for.
    secret = KEY if same else CHAT_KEY
    try:
        key = project_secret_lookup(root)(secret)
    except SecretReferenceError as exc:
        raise AssistantNotReady("The key for the model could not be read.") from exc
    if provider.needs_key and not key:
        raise AssistantNotReady(
            f"{provider.title} needs a key. Save it as {secret} in Passwords and keys."
        )
    return Answerer(name, provider, ModelEndpoint(address=address, key=key), model)


def read_object(text: str) -> dict[str, Any] | None:
    """The JSON object in an answer, also when a small model wrote something around it."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        return None
    try:
        # Not strict, because small models put real line breaks in their strings.
        found = json.loads(text[start : end + 1], strict=False)
    except ValueError:
        return None
    return found if isinstance(found, dict) else None
