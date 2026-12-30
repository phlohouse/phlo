"""References to project secrets inside phlo.yaml settings, written as ``${NAME}``.

Settings that carry credentials (``alerts:``, ``exports.destinations``) keep
them out of ``phlo.yaml`` by naming a project secret instead. Inside a phlo
container the project's secrets are already in the environment; on the host
they are read from the project, once, only when a reference needs them.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from pathlib import Path

REFERENCE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")

SecretLookup = Callable[[str], str | None]


class SecretReferenceError(ValueError):
    """A referenced secret is missing or the project's secrets cannot be read."""

    def __init__(self, message: str, missing: tuple[str, ...] = ()) -> None:
        super().__init__(message)
        self.missing = missing


def project_secret_lookup(project_root: Path) -> SecretLookup:
    """Read a name from the process environment, then the project's secrets and settings.

    The project's layers (secrets, generated settings, ``phlo.yaml env:``) are
    what a phlo container's environment holds, so a reference resolves the
    same on the host as inside the stack.
    """
    cache: dict[str, str] | None = None

    def lookup(name: str) -> str | None:
        nonlocal cache
        value = os.environ.get(name)
        if value:
            return value
        if cache is None:
            from phlo.config.env import load_project_env
            from phlo.config.project_secrets import ProjectSecretsError

            try:
                cache = (
                    load_project_env(project_root, include_os=False)
                    if (project_root / ".phlo").is_dir()
                    else {}
                )
            except ProjectSecretsError as exc:
                raise SecretReferenceError(f"cannot read the project's secrets: {exc}") from exc
        return cache.get(name) or None

    return lookup


def expand_references(value: Any, lookup: SecretLookup) -> Any:
    """Replace every ``${NAME}`` in ``value`` (strings, lists and mappings, recursively).

    Raises SecretReferenceError naming every missing secret, never a value.
    """
    missing: list[str] = []

    def replace(match: re.Match[str]) -> str:
        found = lookup(match.group(1))
        if found is None:
            missing.append(match.group(1))
            return ""
        return found

    def walk(item: Any) -> Any:
        if isinstance(item, str):
            return REFERENCE.sub(replace, item)
        if isinstance(item, list):
            return [walk(entry) for entry in item]
        if isinstance(item, dict):
            return {key: walk(entry) for key, entry in item.items()}
        return item

    expanded = walk(value)
    if missing:
        names = tuple(sorted(set(missing)))
        raise SecretReferenceError(f"{', '.join(names)} is not set", missing=names)
    return expanded


def redact(url: str) -> str:
    """Show only the scheme and host of a URL, which may carry a credential."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return "<invalid url>"
    host = parts.hostname or ""
    try:
        port = parts.port
    except ValueError:
        port = None
    if port:
        host = f"{host}:{port}"
    return f"{parts.scheme}://{host}" if parts.scheme else "<invalid url>"
