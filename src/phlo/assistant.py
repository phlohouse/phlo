"""The language model that helps in Observatory, from ``assistant:`` in ``phlo.yaml``.

It is off until a project turns it on::

    assistant:
      enabled: true
      provider: own
      address: http://localhost:11434/v1
      model: qwen3.5:4b

``provider`` is an installed ``model_provider`` capability. A key, where one is
needed, is the project secret ``PHLO_ASSISTANT_KEY`` and never in ``phlo.yaml``.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import yaml

from phlo.capabilities.model_providers import ModelEndpoint, ModelProvider
from phlo.capabilities.specs import ModelProviderSpec
from phlo.config.project_file import read_project_document
from phlo.config.secret_references import SecretReferenceError, project_secret_lookup
from phlo.config_schema import AssistantConfig

KEY = "PHLO_ASSISTANT_KEY"


class AssistantNotReady(RuntimeError):
    """It is off, or lacks something. The message says what to do, and is safe to show."""


@dataclass(frozen=True)
class Assistant:
    """The model of a project, ready to be asked."""

    settings: AssistantConfig
    provider: ModelProvider
    endpoint: ModelEndpoint

    @property
    def model(self) -> str:
        """The model that answers in words."""
        return self.settings.model

    @property
    def sql_model(self) -> str:
        """The model that writes SQL."""
        return self.settings.sql_model or self.settings.model

    @property
    def stays_here(self) -> bool:
        """Whether questions go to a server of the project's own."""
        return self.provider.address is None

    @property
    def where(self) -> str:
        """Who gets to see the questions."""
        return "your own server" if self.stays_here else self.provider.title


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


def _from_here(address: str) -> str:
    """The address as this process reaches it: a container is not on its computer's localhost."""
    from phlo.config.process import get_process_settings

    computer = get_process_settings().phlo_host_address
    try:
        url = urlsplit(address)
        if not computer or url.hostname not in {"localhost", "127.0.0.1", "::1"}:
            return address
        port = f":{url.port}" if url.port else ""
    except ValueError:
        return address
    who, at, _ = url.netloc.rpartition("@")
    return url._replace(netloc=f"{who}{at}{computer}{port}").geturl()


def ready_assistant(root: Path) -> Assistant:
    """The project's model. Raises :class:`AssistantNotReady` with what is missing."""
    settings = assistant_settings(root)
    if not settings.enabled:
        raise AssistantNotReady("Ask phlo is off. An admin can turn it on in Settings.")
    return configured_assistant(root, settings)


def configured_assistant(
    root: Path, settings: AssistantConfig, *, model_needed: bool = True
) -> Assistant:
    """The model that these settings describe, on or off."""
    providers = {spec.name: spec.provider for spec in installed_providers()}
    provider = providers.get(settings.provider)
    if provider is None:
        known = ", ".join(sorted(providers)) or "none"
        raise AssistantNotReady(
            f"No installed package provides assistant.provider {settings.provider!r} "
            f"(installed: {known})."
        )
    address = provider.address or _from_here(settings.address)
    if not address:
        raise AssistantNotReady("Settings do not say yet where the model's server is.")
    if model_needed and not settings.model:
        raise AssistantNotReady("Settings do not say yet which model answers.")
    try:
        key = project_secret_lookup(root)(KEY)
    except SecretReferenceError as exc:
        raise AssistantNotReady("The key for the model could not be read.") from exc
    if provider.needs_key and not key:
        raise AssistantNotReady(
            f"{provider.title} needs a key. Save it as {KEY} in Passwords and keys."
        )
    return Assistant(settings, provider, ModelEndpoint(address=address, key=key))
