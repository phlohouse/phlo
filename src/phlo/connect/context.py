"""The project as a tool outside the stack sees it: which services run, on which ports.

Built from the generated ``.phlo/docker-compose.yml`` (a service is in the stack
when it is in that file, and its published ports are read from it), ``phlo.yaml``
and the project's non-secret environment. Secrets are not read here: a recipe
names the secret, and only ``phlo connect --show-secrets`` reads it.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from phlo.config.query_auth import project_query_auth_enabled
from phlo.config.tls import project_tls_enabled
from phlo.yaml_reader import load_yaml

DEFAULT_HOST = "localhost"
COMPOSE_FILE = Path(".phlo") / "docker-compose.yml"
CA_FILE = Path(".phlo") / "certs" / "ca.crt"

# ${NAME}, ${NAME:-default} and ${NAME-default}, as Compose reads them.
_VARIABLE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?:(:?-)([^}]*))?\}")
_WILDCARD_BINDS = {"", "0.0.0.0", "::", "[::]"}


def expand(text: str, env: Mapping[str, str]) -> str:
    """Fill Compose-style ``${NAME:-default}`` references from ``env``."""

    def fill(match: re.Match[str]) -> str:
        name, operator, default = match.group(1), match.group(2), match.group(3) or ""
        value = env.get(name)
        if value is None or (operator == ":-" and value == ""):
            return default if operator else ""
        return value

    return _VARIABLE.sub(fill, text)


@dataclass(frozen=True, slots=True)
class PublishedPort:
    """A container port the stack publishes on the host."""

    port: int
    bind: str

    @property
    def loopback_only(self) -> bool:
        return self.bind in {"127.0.0.1", "localhost", "::1", "[::1]"}


@dataclass(frozen=True, slots=True)
class ConnectContext:
    """Everything an endpoint provider may look at."""

    project_root: Path
    config: Mapping[str, Any] = field(default_factory=dict)
    env: Mapping[str, str] = field(default_factory=dict)
    services: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    # Where the project is for the person reading the recipe. None when that is
    # not known (the API runs in a container): paths are then shown relative to
    # the project folder.
    display_root: Path | None = None

    @property
    def host(self) -> str:
        """The host name tools use: ``connect.host`` in phlo.yaml, else localhost."""
        block = self.config.get("connect")
        if isinstance(block, Mapping) and isinstance(block.get("host"), str) and block["host"]:
            return str(block["host"])
        return DEFAULT_HOST

    @property
    def tls(self) -> bool:
        return project_tls_enabled(self.config)

    @property
    def query_auth(self) -> bool:
        return project_query_auth_enabled(self.config)

    @property
    def reader(self) -> bool:
        """Whether phlo.yaml asks for the read-only identity (``connect.reader``)."""
        return reader_requested(self.config)

    @property
    def ca_file(self) -> str | None:
        """The stack CA a client trusts when TLS is on."""
        return self.display_path(self.project_root / CA_FILE) if self.tls else None

    def display_path(self, path: Path | str) -> str:
        """``path`` as the person reading the recipe finds it."""
        candidate = Path(path)
        try:
            relative = candidate.relative_to(self.project_root)
        except ValueError:
            return str(candidate)
        if self.display_root is None:
            return str(relative)
        return str(self.display_root / relative)

    def has_service(self, name: str) -> bool:
        return name in self.services

    def published_port(self, service: str, container_port: int) -> PublishedPort | None:
        """Where ``service`` publishes ``container_port`` on the host, if it does."""
        definition = self.services.get(service) or {}
        for entry in definition.get("ports") or []:
            published = _published(entry, container_port, self.env)
            if published is not None:
                return published
        return None


def reader_requested(config: Mapping[str, Any] | None) -> bool:
    """Whether a loaded phlo.yaml sets ``connect: {reader: true}``."""
    block = (config or {}).get("connect")
    return isinstance(block, Mapping) and block.get("reader") is True


def _published(entry: object, container_port: int, env: Mapping[str, str]) -> PublishedPort | None:
    if isinstance(entry, Mapping):
        long_syntax = cast(Mapping[str, object], entry)
        target = str(long_syntax.get("target", ""))
        if target != str(container_port) or long_syntax.get("published") in (None, ""):
            return None
        port = expand(str(long_syntax["published"]), env)
        bind = expand(str(long_syntax.get("host_ip") or ""), env)
    else:
        text = expand(str(entry), env).split("/", 1)[0]
        # "bind:published:target" or "published:target"
        parts = text.rsplit(":", 2)
        if len(parts) == 3:
            bind, port, target = parts
        elif len(parts) == 2:
            bind, (port, target) = "", parts
        else:
            return None
        if target != str(container_port):
            return None
    try:
        number = int(port)
    except ValueError:
        return None
    return PublishedPort(port=number, bind=bind.strip("[]") if bind not in _WILDCARD_BINDS else "")


def load_context(
    project_root: Path,
    *,
    env: Mapping[str, str] | None = None,
    show_paths_relative: bool = False,
) -> ConnectContext:
    """Read the project at ``project_root`` without touching its secrets.

    ``show_paths_relative`` is for a caller whose paths the reader does not
    share, such as the API in its container.
    """
    from phlo.config.env import parse_project_config_env
    from phlo.config.project import load_project_config
    from phlo.config.project_secrets import parse_dotenv

    root = Path(project_root).resolve()
    config = load_project_config(root) if (root / "phlo.yaml").is_file() else {}
    values: dict[str, str] = parse_project_config_env(root / "phlo.yaml")
    phlo_dir = root / ".phlo"
    # The non-secret layers, in precedence order; .phlo/secrets/.env is left out.
    for path in (phlo_dir / ".env", phlo_dir / "overrides" / ".env"):
        if path.is_file():
            values.update(parse_dotenv(path.read_text(encoding="utf-8")))
    if env:
        values.update(env)
    services: dict[str, Mapping[str, Any]] = {}
    compose = root / COMPOSE_FILE
    if compose.is_file():
        document = load_yaml(compose.read_text(encoding="utf-8")) or {}
        declared = document.get("services") if isinstance(document, Mapping) else None
        if isinstance(declared, Mapping):
            services = {
                str(name): body for name, body in declared.items() if isinstance(body, Mapping)
            }
    return ConnectContext(
        project_root=root,
        config=config,
        env=values,
        services=services,
        display_root=None if show_paths_relative else root,
    )
