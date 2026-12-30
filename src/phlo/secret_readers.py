"""Which services read which of the project's secrets."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from phlo.infrastructure.container_backend import project_compose_paths
from phlo.plugins.compose.secret_env import PROJECT_SECRETS_NAME
from phlo.yaml_reader import load_yaml

if TYPE_CHECKING:
    from pathlib import Path

    from phlo.plugins.discovery._service_definition import ServiceDefinition


@dataclass(frozen=True)
class SecretReaders:
    """The project's services, and what each says about the secrets it reads."""

    # What a service's settings say, with the content of every file they hand it.
    said: Mapping[str, str]
    # These run the project's own code, so they get every secret.
    get_all: frozenset[str]
    # A service may turn one of its secrets into something else, such as a list of users.
    declared: Mapping[str, frozenset[str]]

    def of(self, name: str) -> list[str]:
        """The services that name this secret; for a secret of one's own, those that run the code."""
        named = re.compile(rf"\b{re.escape(name)}\b")
        found = {service for service, text in self.said.items() if named.search(text)}
        found |= {service for service in self.said if name in self.declared.get(service, ())}
        return sorted(found or self.get_all)

    def of_any(self, names: Iterable[str]) -> set[str]:
        """Every service that a new value of one of these secrets has to reach."""
        return {service for name in names for service in self.of(name)} | self.get_all


def _declared(services: Iterable[ServiceDefinition]) -> dict[str, frozenset[str]]:
    return {
        service.name: frozenset(
            name
            for name, config in (service.env_vars or {}).items()
            if isinstance(config, Mapping) and config.get("secret")
        )
        for service in services
    }


def readers_of_processes(services: Sequence[ServiceDefinition]) -> SecretReaders:
    """The readers when services are processes here. Each gets all secrets, whatever it uses."""
    names = frozenset(service.name for service in services)
    return SecretReaders(said=dict.fromkeys(names, ""), get_all=names, declared=_declared(services))


def readers_of_containers(root: Path, services: Iterable[ServiceDefinition]) -> SecretReaders:
    """The readers as the project's Compose files have them, without jobs that only prepare."""
    stack: dict[str, dict[str, list[Any]]] = {"services": {}, "configs": {}, "secrets": {}}
    for path in project_compose_paths(root / ".phlo"):
        loaded = load_yaml(path.read_text(encoding="utf-8")) if path.is_file() else None
        for part, held in stack.items():
            for name, item in ((loaded or {}).get(part) or {}).items():
                held.setdefault(name, []).append(item)
    said: dict[str, str] = {}
    get_all = set()
    for name, parts in stack["services"].items():
        if any((part or {}).get("restart") == "no" for part in parts):
            continue
        given = {
            kind: [source for part in parts for source in _sources((part or {}).get(kind))]
            for kind in ("configs", "secrets")
        }
        if PROJECT_SECRETS_NAME in given["secrets"]:
            get_all.add(name)
        files = [stack[kind].get(source) for kind, sources in given.items() for source in sources]
        said[name] = json.dumps([parts, files], default=str)
    return SecretReaders(said=said, get_all=frozenset(get_all), declared=_declared(services))


def _sources(given: Any) -> list[str]:
    """The names in a service's ``configs`` or ``secrets``, in either of Compose's spellings."""
    items = given if isinstance(given, list) else []
    return [str(item.get("source") if isinstance(item, Mapping) else item) for item in items]
