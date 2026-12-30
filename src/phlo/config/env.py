"""Project environment helpers.

Resolves the project root (explicit argument, per-context override, or
cwd; traversal is rejected) and layers configuration from phlo.yaml
env: and the legacy, overrides, and secrets environment layers. Later sources win.
The ContextVar-based use_project_root keeps nested settings
construction correct under async without touching process cwd.
"""

from __future__ import annotations

import json
import os
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

from phlo.config.dotenv import parse_dotenv
from phlo.config.layout import project_env_paths
from phlo.config.process_base import ProjectRootProcessSettings
from phlo.config.project_file import project_file_stamps, settings_or_empty
from phlo.config.project_secrets import file_stamp, project_env_layers, settings_layers
from phlo.config.source_cache import fall_back_on, per_environment

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping

# Per-context project root, consulted by resolve_project_root when callers
# pass no explicit root. A ContextVar keeps nested settings construction
# correct under async without touching process-wide cwd state.
_PROJECT_ROOT: ContextVar[Path | None] = ContextVar("phlo_project_root", default=None)


_project_root_settings = per_environment(ProjectRootProcessSettings)


def _normalise_project_root(project_root: Path | str) -> Path:
    """Resolve a project root while rejecting traversal components."""
    raw_path = Path(project_root).expanduser()
    if ".." in raw_path.parts:
        raise ValueError(f"project root contains path traversal: {project_root}")
    return raw_path.resolve()


def resolve_project_root(project_root: Path | str | None = None) -> Path:
    """Resolve an explicit project root for configuration loading."""
    if project_root is not None:
        return _normalise_project_root(project_root)

    active_root = _PROJECT_ROOT.get()
    if active_root is not None:
        return active_root

    configured_root = _project_root_settings().phlo_project_path
    if configured_root:
        return _normalise_project_root(configured_root)
    return Path.cwd().resolve()


def project_env_files(project_root: Path | str | None = None) -> tuple[Path, ...]:
    """Return the generated environment files for a project root."""
    root = resolve_project_root(project_root)
    return project_env_paths(root / ".phlo")


@contextmanager
def use_project_root(project_root: Path | str | None) -> Generator[Path, None, None]:
    """Make a project root explicit while constructing nested settings."""
    with use_resolved_project_root(resolve_project_root(project_root)) as root:
        yield root


@contextmanager
def use_resolved_project_root(root: Path) -> Generator[Path, None, None]:
    """The same for a root that ``resolve_project_root`` returned, without asking the disk again."""
    token = _PROJECT_ROOT.set(root)
    try:
        yield root
    finally:
        _PROJECT_ROOT.reset(token)


def parse_project_env_file(path: Path) -> dict[str, str]:
    """Parse a simple dotenv file into key/value pairs."""
    return parse_dotenv(path.read_text(encoding="utf-8")) if path.exists() else {}


def parse_project_config_env(root: Path) -> dict[str, str]:
    """Parse top-level ``env:`` values from the project's ``phlo.yaml``."""
    return dict(_parse_config_env(root, project_file_stamps(root)))


@lru_cache(maxsize=16)
def _parse_config_env(root: Path, _stamps: tuple[object, ...]) -> dict[str, str]:
    """Parse the files as they were at that time and size; every settings object asks for it."""
    # An unreadable or malformed phlo.yaml counts as "no env block"
    # rather than a load failure.
    values = settings_or_empty(root).get("env", {})
    if not isinstance(values, dict):
        return {}

    # A name with nothing after it sets nothing.
    return {
        key: _env_text(value)
        for key, value in values.items()
        if isinstance(key, str) and value is not None
    }


def use_project_env_in_commands() -> None:
    """Let ``PHLO_*`` names in ``env:`` of phlo.yaml count for every setting of this command."""
    root = resolve_project_root()
    fall_back_on(lambda: _phlo_env(root, project_file_stamps(root), project_env_stamps(root)))


def project_env_stamps(root: Path) -> tuple[object, ...]:
    """What tells whether one of the project's environment files changed."""
    return tuple(file_stamp(path) for path in project_env_paths(root / ".phlo"))


@lru_cache(maxsize=4)
def _phlo_env(
    root: Path, files: tuple[object, ...], _stamps: tuple[object, ...]
) -> Mapping[str, str]:
    named = {
        name: value
        for name, value in _parse_config_env(root, files).items()
        # Where the project is has been settled by now.
        if name.startswith("PHLO_") and name != "PHLO_PROJECT_PATH"
    }
    if not named:
        return {}
    for values in settings_layers(root / ".phlo", secrets=False):
        named.update({name: values[name] for name in named.keys() & values.keys()})
    return named


def _env_text(value: object) -> str:
    """A value of ``env:`` as a variable: YAML's own words for true and false, JSON for lists."""
    if isinstance(value, bool | list | dict):
        return json.dumps(value, default=str)
    return str(value)


def load_project_env(
    project_root: Path | str | None = None, *, include_os: bool = True
) -> dict[str, str]:
    """Load ``phlo.yaml env:`` and the project environment layers.

    Later sources override earlier sources, with OS env taking final precedence
    when requested.
    """
    root = resolve_project_root(project_root)
    env: dict[str, str] = parse_project_config_env(root)
    # The secrets layer may be encrypted; project_env_layers decrypts it.
    for _, values in project_env_layers(root / ".phlo"):
        env.update(values)
    if include_os:
        env.update(os.environ)
    return env


def project_env_value(
    name: str, default: str | None = None, project_root: Path | str | None = None
) -> str | None:
    """Read a value from project env files or OS environment."""
    return load_project_env(project_root).get(name, default)
